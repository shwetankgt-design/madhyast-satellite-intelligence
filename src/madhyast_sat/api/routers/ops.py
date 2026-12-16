"""Operations: scenes, pipeline triggers, jobs, schedules, index definitions, users, audit."""

from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import audit
from ...errors import Conflict, Invalid, NotFound
from ...ingest import pulls as pull_svc
from ...ingest.collections import PROFILES, data_bands, get_profile
from ...ingest.providers import get_provider
from ...jobs.queue import enqueue
from ...models import (
    AppUser,
    AuditLog,
    DataPull,
    Farm,
    FarmIndexStat,
    FarmObservation,
    IndexDefinition,
    Job,
    Scene,
    Schedule,
)
from ...processing import expressions
from ...rules.runner import LIVE_RUN_MAX_AGE_DAYS, too_old_for_live_run
from ...security import Principal, get_session, permissions_for, require, require_screen, screens_for
from .. import schemas

router = APIRouter(tags=["operations"])


# ---------------------------------------------------------------- scenes & pipeline

@router.get("/scenes", dependencies=[Depends(require_screen("pipeline", "datapull"))])
def scenes(status: str | None = None, collection: str | None = None, limit: int = Query(50, le=500),
           offset: int = 0, session: Session = Depends(get_session), _: Principal = Depends(require("scenes:read"))):
    q = select(Scene)
    if status:
        q = q.where(Scene.status == status)
    if collection:
        q = q.where(Scene.collection == collection)
    total = session.scalar(select(func.count()).select_from(q.subquery()))
    rows = session.scalars(q.order_by(Scene.acquired_at.desc()).limit(limit).offset(offset))
    return {"total": total, "items": [
        {"id": s.id, "provider": s.provider, "collection": s.collection, "item_id": s.item_id,
         "acquired_at": s.acquired_at, "platform": s.platform, "tile_id": s.tile_id, "cloud_pct": s.cloud_pct,
         "status": s.status, "status_reason": s.status_reason, "farms_processed": s.farms_processed,
         "processed_at": s.processed_at} for s in rows]}


def _job(session: Session, kind: str, payload: dict, dedupe: str | None, p: Principal) -> dict:
    jid = enqueue(session, kind, payload, dedupe_key=dedupe, priority=10)
    audit.record(session, "job.enqueue", "job", jid or "-", actor_id=p.user_id, actor_label=p.label,
                 after={"kind": kind, "payload": payload})
    if jid is None:
        raise Conflict(f"an identical {kind} job is already queued or running")
    return {"job_id": jid, "kind": kind}


@router.post("/pipeline/ingest", status_code=202)
def ingest(body: schemas.IngestBody, session: Session = Depends(get_session),
           p: Principal = Depends(require("pipeline:run"))):
    """Kept for API clients: opens a pull (catch-up when no dates are given)."""
    pull = pull_svc.create_pull(session, collection=body.collection, region_code=body.region, start=body.start,
                                end=body.end, mode="range" if body.start and body.end else "incremental",
                                trigger="api", reason="API request", actor_id=p.user_id, actor_label=p.label)
    return {"pull_id": pull.id, "job_id": None, "kind": "data_pull"}


# ---------------------------------------------------------------- data pulls

PULL_GUARD = [Depends(require_screen("datapull", "pipeline"))]


@router.post("/pulls/preview", dependencies=PULL_GUARD)
def pull_preview(body: schemas.PullBody, session: Session = Depends(get_session),
                 _: Principal = Depends(require("pipeline:run"))):
    start, end = (pull_svc.catch_up_window(session, body.collection, body.region) if body.mode == "incremental"
                  else (body.start, body.end))
    return pull_svc.plan(session, body.collection, body.region, start, end, body.max_cloud)


@router.post("/pulls", status_code=202, dependencies=PULL_GUARD)
def pull_create(body: schemas.PullBody, session: Session = Depends(get_session),
                p: Principal = Depends(require("pipeline:run"))):
    if len(body.reason.strip()) < 5:
        raise Invalid("give a reason for this pull (at least 5 characters); it is kept in the audit trail")
    pull = pull_svc.create_pull(session, collection=body.collection, region_code=body.region, start=body.start,
                                end=body.end, mode=body.mode, trigger="manual", reason=body.reason,
                                actor_id=p.user_id, actor_label=p.label, max_cloud=body.max_cloud,
                                auto_process=body.auto_process, evaluate_after=body.evaluate_after)
    return pull_svc.serialize(pull)


@router.get("/pulls", dependencies=PULL_GUARD)
def pull_list(status: str | None = None, trigger: str | None = None, limit: int = Query(50, le=200),
              session: Session = Depends(get_session), _: Principal = Depends(require("pipeline:run"))):
    q = select(DataPull).order_by(DataPull.id.desc()).limit(limit)
    if status:
        q = q.where(DataPull.status == status)
    if trigger:
        q = q.where(DataPull.trigger == trigger)
    return [pull_svc.serialize(x) for x in session.scalars(q)]


@router.get("/pulls/freshness", dependencies=PULL_GUARD)
def pull_freshness(session: Session = Depends(get_session), _: Principal = Depends(require("pipeline:run"))):
    return {"sla": {"fresh_days": pull_svc.FRESH_DAYS, "aging_days": pull_svc.AGING_DAYS},
            "items": pull_svc.freshness(session)}


@router.get("/pulls/{pull_id}", dependencies=PULL_GUARD)
def pull_detail(pull_id: int, session: Session = Depends(get_session),
                _: Principal = Depends(require("pipeline:run"))):
    pull = pull_svc._get(session, pull_id)
    chunks = [{"job_id": j.id, "region": j.payload.get("region"), "start": j.payload.get("start"),
               "end": j.payload.get("end"), "status": j.status, "attempts": j.attempts,
               "found": (j.result or {}).get("found"), "new": (j.result or {}).get("new"),
               "provider": (j.result or {}).get("provider"), "finished_at": j.finished_at,
               "error": (j.last_error or "").split("\n")[0][:200] or None}
              for j in session.scalars(select(Job).where(Job.pull_id == pull_id, Job.kind == pull_svc.CHUNK_KIND)
                                       .order_by(Job.payload["region"].astext, Job.payload["start"].astext))]
    scenes = [{"id": sc.id, "acquired_at": sc.acquired_at, "cloud_pct": sc.cloud_pct, "tile_id": sc.tile_id,
               "status": sc.status, "status_reason": sc.status_reason, "farms_processed": sc.farms_processed}
              for sc in session.scalars(select(Scene).where(Scene.pull_id == pull_id)
                                        .order_by(Scene.acquired_at.desc()).limit(200))]
    return pull_svc.serialize(pull, {"chunks": chunks, "scenes": scenes,
                                     "progress": pull_svc.progress(session, pull_id)})


@router.get("/pulls/{pull_id}/values", dependencies=PULL_GUARD)
def pull_values(pull_id: int, session: Session = Depends(get_session),
                _: Principal = Depends(require("pipeline:run"))):
    """Raw per-farm values computed from the images this pull brought in (the CSV download)."""
    pull_svc._get(session, pull_id)
    q = (select(Farm.external_id, FarmObservation.obs_date, Scene.item_id, Scene.collection, FarmIndexStat)
         .join(FarmObservation, FarmObservation.farm_id == Farm.id)
         .join(Scene, Scene.id == FarmObservation.scene_id)
         .join(FarmIndexStat, FarmIndexStat.observation_id == FarmObservation.id)
         .where(Scene.pull_id == pull_id).order_by(Farm.external_id, FarmObservation.obs_date).limit(50000))
    skip = {"observation_id", "farm_id", "obs_date"}
    return [{"farm": ext, "date": day, "image": item, "satellite": col,
             **{c.name: getattr(st, c.name) for c in FarmIndexStat.__table__.columns if c.name not in skip}}
            for ext, day, item, col, st in session.execute(q)]


@router.get("/scenes/{scene_id}/raw", dependencies=PULL_GUARD)
def scene_raw(scene_id: int, session: Session = Depends(get_session),
              _: Principal = Depends(require("pipeline:run"))):
    """Download links for one image's band files. Rasters stay in the public archive; links expire."""
    sc = session.get(Scene, scene_id)
    if not sc:
        raise NotFound(f"scene {scene_id} not found")
    provider = get_provider(sc.provider)
    try:
        bands = {band: provider.sign(a["href"], get_profile(sc.collection).provider_collection[sc.provider])
                 for band, a in sorted(sc.assets.items())}
    except Exception as e:  # token service unreachable
        raise Conflict("the image archive did not give a download link; try again") from e
    return {"item_id": sc.item_id, "provider": sc.provider, "acquired_at": sc.acquired_at, "bands": bands}


@router.post("/pulls/{pull_id}/cancel", dependencies=PULL_GUARD)
def pull_cancel(pull_id: int, session: Session = Depends(get_session),
                p: Principal = Depends(require("pipeline:run"))):
    return pull_svc.cancel(session, pull_id, p.user_id, p.label)


@router.post("/pulls/{pull_id}/retry", dependencies=PULL_GUARD)
def pull_retry(pull_id: int, session: Session = Depends(get_session),
               p: Principal = Depends(require("pipeline:run"))):
    return pull_svc.retry_failed(session, pull_id, p.user_id, p.label)


@router.post("/pipeline/scenes/{scene_id}/process", status_code=202)
def reprocess(scene_id: int, session: Session = Depends(get_session), p: Principal = Depends(require("pipeline:run"))):
    if not session.get(Scene, scene_id):
        raise NotFound(f"scene {scene_id} not found")
    return _job(session, "process_scene", {"scene_id": scene_id}, f"process_scene:{scene_id}", p)


@router.post("/pipeline/evaluate", status_code=202)
def evaluate(body: schemas.EvaluateBody, session: Session = Depends(get_session),
             p: Principal = Depends(require("pipeline:run"))):
    if body.as_of and too_old_for_live_run(body.as_of):
        raise Invalid(f"live rule runs are limited to the last {LIVE_RUN_MAX_AGE_DAYS} days; "
                      "use the rule set simulation for history")
    as_of = (body.as_of or date.today()).isoformat()
    return _job(session, "evaluate_rules", {"as_of": as_of, "farm_ids": body.farm_ids, "programme": body.programme,
                                            "trigger": "manual"},
                None if body.farm_ids else f"evaluate_rules:{body.programme or '*'}:{as_of}", p)


@router.get("/pipeline/data-status")
def data_status(session: Session = Depends(get_session), _: Principal = Depends(require("pipeline:run"))):
    """Data pull screen: what has been fetched (per sensor and month), what is processed, and recent pulls."""
    by_col = []
    for col, tot, last_acq, first_acq, last_found in session.execute(
            select(Scene.collection, func.count(), func.max(Scene.acquired_at), func.min(Scene.acquired_at),
                   func.max(Scene.discovered_at)).group_by(Scene.collection)):
        st = dict(session.execute(select(Scene.status, func.count()).where(Scene.collection == col)
                                  .group_by(Scene.status)).all())
        by_col.append({"collection": col, "scenes": tot, "first_image": first_acq, "latest_image": last_acq,
                       "last_fetched_at": last_found, "by_status": st})
    month = func.to_char(Scene.acquired_at, "YYYY-MM")
    months = [{"month": m, "collection": c, "scenes": n, "processed": pr, "pending": n - pr - sk, "skipped": sk}
              for m, c, n, pr, sk in session.execute(
                  select(month, Scene.collection, func.count(),
                         func.count().filter(Scene.status == "processed"),
                         func.count().filter(Scene.status.in_(("skipped", "failed"))))
                  .group_by(month, Scene.collection).order_by(month.desc(), Scene.collection))]
    pulls = [pull_svc.serialize(x) for x in session.scalars(select(DataPull).order_by(DataPull.id.desc()).limit(25))]
    queue = dict(session.execute(select(Job.status, func.count()).where(
        Job.kind == "process_scene", Job.status.in_(("queued", "running", "dead"))).group_by(Job.status)).all())
    # Live job view: what each pipeline stage is doing right now, and the latest job events.
    kinds = ("pull_chunk", "process_scene", "evaluate_rules", "backfill_farm", "fetch_weather")
    hour_ago, day_ago = datetime.now(UTC) - timedelta(hours=1), datetime.now(UTC) - timedelta(days=1)
    stages = {k: {"queued": 0, "running": 0, "done_1h": 0, "failed_24h": 0} for k in kinds}
    for kind, st, n in session.execute(select(Job.kind, Job.status, func.count()).where(
            Job.kind.in_(kinds), Job.status.in_(("queued", "running"))).group_by(Job.kind, Job.status)):
        stages[kind][st] = n
    for kind, n in session.execute(select(Job.kind, func.count()).where(
            Job.kind.in_(kinds), Job.status == "succeeded", Job.finished_at >= hour_ago).group_by(Job.kind)):
        stages[kind]["done_1h"] = n
    for kind, n in session.execute(select(Job.kind, func.count()).where(
            Job.kind.in_(kinds), Job.status == "dead", Job.finished_at >= day_ago).group_by(Job.kind)):
        stages[kind]["failed_24h"] = n
    for kind, st in session.execute(select(Job.kind, Job.status).where(
            Job.kind.in_(kinds), Job.status.in_(("succeeded", "dead"))).distinct(Job.kind)
            .order_by(Job.kind, Job.finished_at.desc().nulls_last())):
        stages[kind]["last"] = st
    recent = [{"id": j.id, "kind": j.kind, "status": j.status, "created_at": j.created_at, "started_at": j.locked_at,
               "finished_at": j.finished_at, "payload": j.payload,
               "pull_id": j.pull_id,
               "result": {k: v for k, v in (j.result or {}).items() if k in ("new", "found", "farms", "usable",
                                                                             "obs_date", "runs", "skipped")},
               "error": (j.last_error or "").split("\n")[0][:160] or None}
              for j in session.scalars(select(Job).where(Job.kind.in_(kinds))
                                       .order_by(func.coalesce(Job.finished_at, Job.locked_at, Job.created_at).desc())
                                       .limit(20))]
    return {"by_collection": by_col, "by_month": months, "pulls": pulls, "stages": stages, "recent": recent,
            "server_time": datetime.now(UTC),
            "process_queue": {"queued": queue.get("queued", 0), "running": queue.get("running", 0),
                              "failed": queue.get("dead", 0)},
            "pending_scenes": session.scalar(select(func.count()).where(Scene.status == "discovered"))}


@router.post("/pipeline/process-pending", status_code=202)
def process_pending(session: Session = Depends(get_session), p: Principal = Depends(require("pipeline:run"))):
    """Queue processing for every fetched scene that has not been processed yet."""
    ids = list(session.scalars(select(Scene.id).where(Scene.status == "discovered").order_by(Scene.acquired_at)))
    queued = sum(1 for i in ids if enqueue(session, "process_scene", {"scene_id": i},
                                           dedupe_key=f"process_scene:{i}", priority=10))
    audit.record(session, "pipeline.process_pending", "scene", "*", actor_id=p.user_id, actor_label=p.label,
                 after={"pending": len(ids), "queued": queued})
    return {"pending": len(ids), "queued": queued}


@router.post("/pipeline/{kind}", status_code=202)
def other(kind: str, session: Session = Depends(get_session), p: Principal = Depends(require("pipeline:run"))):
    kinds = {"weather": "fetch_weather", "baselines": "compute_baselines", "expire": "expire_alerts",
             "notifications": "dispatch_notifications"}
    if kind not in kinds:
        raise NotFound(f"unknown pipeline step {kind}; allowed {sorted(kinds)}")
    return _job(session, kinds[kind], {}, f"manual:{kinds[kind]}", p)


@router.get("/jobs")
def jobs(status: str | None = None, kind: str | None = None, limit: int = Query(50, le=500),
         session: Session = Depends(get_session), _: Principal = Depends(require("pipeline:run"))):
    q = select(Job).order_by(Job.id.desc()).limit(limit)
    if status:
        q = q.where(Job.status == status)
    if kind:
        q = q.where(Job.kind == kind)
    return [{"id": j.id, "kind": j.kind, "status": j.status, "attempts": j.attempts, "payload": j.payload,
             "created_at": j.created_at, "finished_at": j.finished_at, "result": j.result,
             "last_error": (j.last_error or "")[:500] or None} for j in session.scalars(q)]


@router.post("/jobs/{job_id}/retry")
def retry(job_id: int, session: Session = Depends(get_session), p: Principal = Depends(require("pipeline:run"))):
    j = session.get(Job, job_id, with_for_update=True)
    if not j:
        raise NotFound(f"job {job_id} not found")
    if j.status not in ("dead", "failed"):
        raise Conflict(f"job is {j.status}")
    j.status, j.attempts, j.run_after = "queued", 0, func.now()
    audit.record(session, "job.retry", "job", j.id, actor_id=p.user_id, actor_label=p.label)
    return {"job_id": j.id, "status": "queued"}


# ---------------------------------------------------------------- schedules

@router.get("/schedules")
def schedules(session: Session = Depends(get_session), _: Principal = Depends(require("pipeline:run"))):
    return [{"name": s.name, "cron": s.cron, "job_kind": s.job_kind, "payload": s.payload, "enabled": s.enabled,
             "next_run_at": s.next_run_at, "last_run_at": s.last_run_at}
            for s in session.scalars(select(Schedule).order_by(Schedule.name))]


@router.patch("/schedules/{name}")
def patch_schedule(name: str, body: schemas.ScheduleBody, session: Session = Depends(get_session),
                   p: Principal = Depends(require("admin:schedules"))):
    s = session.get(Schedule, name)
    if not s:
        raise NotFound(f"schedule {name} not found")
    before = {"cron": s.cron, "enabled": s.enabled, "payload": s.payload}
    if body.cron is not None:
        s.cron, s.next_run_at = body.cron, None
    if body.enabled is not None:
        s.enabled = body.enabled
    if body.payload is not None:
        s.payload = body.payload
    audit.record(session, "schedule.update", "schedule", name, actor_id=p.user_id, actor_label=p.label, before=before,
                 after={"cron": s.cron, "enabled": s.enabled, "payload": s.payload})
    return {"name": s.name, "cron": s.cron, "enabled": s.enabled, "payload": s.payload}


# ---------------------------------------------------------------- index definitions

@router.get("/indices")
def indices(session: Session = Depends(get_session), _: Principal = Depends(require("rules:read"))):
    return [{"code": i.code, "name": i.name, "collection": i.collection, "expression": i.expression,
             "description": i.description, "valid_min": i.valid_min, "valid_max": i.valid_max, "enabled": i.enabled}
            for i in session.scalars(select(IndexDefinition).order_by(IndexDefinition.code))]


@router.post("/indices/validate")
def check_expression(body: schemas.ExpressionCheck, _: Principal = Depends(require("rules:read"))):
    if body.collection not in PROFILES:
        raise Invalid(f"unknown collection; known {sorted(PROFILES)}")
    errors = expressions.validate(body.expression, data_bands(get_profile(body.collection)))
    return {"valid": not errors, "errors": errors}


@router.put("/indices/{code}")
def put_index(code: str, body: schemas.IndexBody, session: Session = Depends(get_session),
              p: Principal = Depends(require("indices:write"))):
    if body.collection not in PROFILES:
        raise Invalid(f"unknown collection; known {sorted(PROFILES)}")
    errors = expressions.validate(body.expression, data_bands(get_profile(body.collection)))
    if errors:
        raise Invalid("expression is invalid", details=errors)
    i = session.get(IndexDefinition, code)
    before = None
    if i is None:
        i = IndexDefinition(code=code)
        session.add(i)
    else:
        before = {"expression": i.expression, "enabled": i.enabled, "valid_min": i.valid_min,
                  "valid_max": i.valid_max}
    for k, v in body.model_dump().items():
        setattr(i, k, v)
    i.updated_by = p.user_id
    audit.record(session, "index.upsert", "index_definition", code, actor_id=p.user_id, actor_label=p.label,
                 before=before, after=body.model_dump())
    return {"code": code, **body.model_dump(), "note": "applies to scenes processed from now on; reprocess to backfill"}


# ---------------------------------------------------------------- users & audit

@router.get("/me")
def me(session: Session = Depends(get_session), p: Principal = Depends(require("farms:read"))):
    u = session.get(AppUser, p.user_id)
    return {"id": u.id, "subject": u.subject, "name": u.name, "email": u.email, "roles": u.roles,
            "territory": u.territory, "permissions": permissions_for(u.roles),
            "screens": screens_for(u.roles)}


@router.get("/users")
def users(session: Session = Depends(get_session), _: Principal = Depends(require("admin:users"))):
    return [{"id": u.id, "subject": u.subject, "name": u.name, "email": u.email, "roles": u.roles,
             "territory": u.territory, "active": u.active, "last_seen_at": u.last_seen_at}
            for u in session.scalars(select(AppUser).order_by(AppUser.id))]


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: schemas.UserPatch, session: Session = Depends(get_session),
               p: Principal = Depends(require("admin:users"))):
    u = session.get(AppUser, user_id)
    if not u:
        raise NotFound(f"user {user_id} not found")
    if u.id == p.user_id and body.roles is not None and "admin" not in body.roles:
        raise Conflict("you cannot remove your own admin role")
    before = {"roles": u.roles, "territory": u.territory, "active": u.active}
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(u, k, v)
    audit.record(session, "user.update", "app_user", u.id, actor_id=p.user_id, actor_label=p.label, before=before,
                 after={"roles": u.roles, "territory": u.territory, "active": u.active})
    return {"id": u.id, "roles": u.roles, "territory": u.territory, "active": u.active}


@router.get("/audit")
def audit_log(entity: str | None = None, entity_id: str | None = None, limit: int = Query(100, le=1000),
              session: Session = Depends(get_session), _: Principal = Depends(require("admin:audit"))):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if entity:
        q = q.where(AuditLog.entity == entity)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    return [{"id": a.id, "at": a.at, "actor": a.actor_label, "action": a.action, "entity": a.entity,
             "entity_id": a.entity_id, "before": a.before, "after": a.after, "request_id": a.request_id}
            for a in session.scalars(q)]
