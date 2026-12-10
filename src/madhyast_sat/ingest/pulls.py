"""Data pulls: plan, start, track, cancel and retry imagery requests.

A pull is one request (a person or the scheduler asking for a sensor, a region and a window). It is split into
search chunks of at most CHUNK_DAYS per region, so a year-long backfill is ~25 small retryable jobs instead of one
long job that times out and starts again from zero. Each chunk registers new scenes (scene.pull_id) and queues
their processing (job.pull_id). The pull moves queued -> searching -> processing -> completed | partial | failed,
or cancelled; its summary is rebuilt from its jobs after each one finishes, so the numbers can never drift.

Catch-up (incremental) pulls start from the ingest watermark: the date up to which the archive was searched without
a gap. They re-search LATE_ARRIVAL_DAYS before it, because archives publish some scenes a day or two late."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import audit
from ..config import get_settings
from ..errors import Conflict, Invalid, NotFound
from ..jobs.queue import enqueue
from ..models import PULL_ACTIVE, DataPull, Farm, IngestWatermark, Job, Region, Scene
from ..rules.runner import LIVE_RUN_MAX_AGE_DAYS, too_old_for_live_run
from .collections import get_profile

CHUNK_DAYS = 15
MAX_DAYS = 400
LATE_ARRIVAL_DAYS = 3
FRESH_DAYS, AGING_DAYS = 7, 14  # data freshness SLA: newest searched date at most this old
CHUNK_KIND, PROCESS_KIND = "pull_chunk", "process_scene"


# ---------------------------------------------------------------- planning

def _regions(session: Session, collection: str, region_code: str | None) -> list[Region]:
    q = select(Region).where(Region.enabled, Region.collections.any(collection)).order_by(Region.code)
    if region_code:
        q = q.where(Region.code == region_code)
    regions = list(session.scalars(q))
    if region_code and not regions:
        raise Invalid(f"region {region_code} is not enabled for {collection}")
    return regions


def windows(start: date, end: date, days: int = CHUNK_DAYS) -> list[tuple[date, date]]:
    out, cur = [], start
    while cur <= end:
        last = min(cur + timedelta(days=days - 1), end)
        out.append((cur, last))
        cur = last + timedelta(days=1)
    return out


def catch_up_window(session: Session, collection: str, region_code: str | None) -> tuple[date, date]:
    """From the oldest watermark among the regions (minus the late-arrival overlap) to today."""
    today = date.today()
    q = select(func.min(IngestWatermark.covered_through)).where(IngestWatermark.collection == collection)
    if region_code:
        q = q.where(IngestWatermark.region_code == region_code)
    mark = session.scalar(q)
    start = (mark - timedelta(days=LATE_ARRIVAL_DAYS)) if mark else today - timedelta(
        days=get_settings().ingest_lookback_days)
    return max(start, today - timedelta(days=MAX_DAYS)), today


def plan(session: Session, collection: str, region_code: str | None, start: date, end: date,
         max_cloud: float | None = None) -> dict:
    """What a pull would do, without doing it: regions searched, farms covered, chunks, images already held."""
    get_profile(collection)
    if start > end:
        raise Invalid("start must not be after end")
    if (end - start).days + 1 > MAX_DAYS:
        raise Invalid(f"a pull covers at most {MAX_DAYS} days; split it into several pulls")
    if end > date.today():
        raise Invalid("end must not be in the future")
    wins = windows(start, end)
    regions, warnings = [], []
    for r in _regions(session, collection, region_code):
        farms = session.scalar(select(func.count()).where(Farm.monitoring_enabled, Farm.region_code == r.code))
        held = session.scalar(select(func.count(func.distinct(Scene.id))).select_from(Scene).join(
            Farm, func.ST_Intersects(Farm.monitor_geom, Scene.footprint)).where(
            Scene.collection == collection, Farm.region_code == r.code,
            func.date(Scene.acquired_at).between(start, end)))
        mark = session.get(IngestWatermark, (collection, r.code))
        regions.append({"code": r.code, "name": r.name, "farms": farms or 0, "images_held": held or 0,
                        "max_cloud_pct": max_cloud if max_cloud is not None else r.max_cloud_pct,
                        "covered_through": mark.covered_through if mark else None,
                        "searched": bool(farms)})
        if not farms:
            warnings.append(f"{r.name}: no monitored farms, it will be skipped")
    searched = [r for r in regions if r["searched"]]
    if not searched:
        warnings.append("nothing to search: no region with monitored farms")
    if too_old_for_live_run(end):
        warnings.append(f"window ends more than {LIVE_RUN_MAX_AGE_DAYS} days ago: images are stored and processed, "
                        "but rules are not run on them (use rule simulation for history)")
    overlap = _overlapping_active(session, collection, region_code, start, end)
    if overlap:
        warnings.append(f"pull #{overlap.id} for an overlapping window is still {overlap.status}")
    return {"collection": collection, "region": region_code, "start": start, "end": end, "days": (end - start).days + 1,
            "regions": regions, "windows": [{"start": a, "end": b} for a, b in wins],
            "chunks": len(wins) * len(searched), "images_held": sum(r["images_held"] for r in regions),
            "rules_will_run": not too_old_for_live_run(end), "warnings": warnings,
            "blocked_by": overlap.id if overlap else None}


def _overlapping_active(session, collection, region_code, start, end) -> DataPull | None:
    q = select(DataPull).where(DataPull.collection == collection, DataPull.status.in_(PULL_ACTIVE),
                               DataPull.start_date <= end, DataPull.end_date >= start)
    if region_code:
        q = q.where(or_(DataPull.region_code.is_(None), DataPull.region_code == region_code))
    return session.scalars(q.order_by(DataPull.id).limit(1)).first()


# ---------------------------------------------------------------- start / cancel / retry

def create_pull(session: Session, *, collection: str, region_code: str | None, start: date | None, end: date | None,
                mode: str, trigger: str, reason: str, actor_id: int | None = None, actor_label: str = "system",
                max_cloud: float | None = None, auto_process: bool = True, evaluate_after: bool = True) -> DataPull:
    if mode == "incremental":
        start, end = catch_up_window(session, collection, region_code)
    elif start is None or end is None:
        raise Invalid("a date-range pull needs start and end")
    p = plan(session, collection, region_code, start, end, max_cloud)
    if p["blocked_by"]:
        raise Conflict(f"pull #{p['blocked_by']} already covers part of this window and is still running; "
                       "wait for it or cancel it")
    searched = [r for r in p["regions"] if r["searched"]]
    if not searched:
        raise Invalid("nothing to search: no region with monitored farms", details=p["warnings"])
    pull = DataPull(collection=collection, region_code=region_code, start_date=start, end_date=end, mode=mode,
                    trigger=trigger, reason=reason.strip(), requested_by=actor_id, requested_label=actor_label,
                    options={"max_cloud": max_cloud, "auto_process": auto_process, "evaluate_after": evaluate_after},
                    chunks_total=p["chunks"], status="queued",
                    summary={"regions": [r["code"] for r in searched], "skipped_regions":
                             [r["code"] for r in p["regions"] if not r["searched"]]})
    session.add(pull)
    session.flush()
    prio = 10 if trigger == "manual" else 0
    for r in searched:
        for a, b in windows(start, end):
            enqueue(session, CHUNK_KIND, {"pull_id": pull.id, "collection": collection, "region": r["code"],
                                          "start": a.isoformat(), "end": b.isoformat()},
                    dedupe_key=f"pull:{pull.id}:{r['code']}:{a}", priority=prio, pull_id=pull.id)
    audit.record(session, "pull.create", "data_pull", pull.id, actor_id=actor_id, actor_label=actor_label,
                 after={"collection": collection, "region": region_code, "start": start.isoformat(),
                        "end": end.isoformat(), "mode": mode, "trigger": trigger, "reason": reason,
                        "chunks": p["chunks"], "options": pull.options})
    return pull


def cancel(session: Session, pull_id: int, actor_id: int | None, actor_label: str) -> dict:
    pull = _get(session, pull_id, lock=True)
    if pull.status not in PULL_ACTIVE:
        raise Conflict(f"pull is already {pull.status}")
    n = session.execute(update(Job).where(Job.pull_id == pull.id, Job.status == "queued")
                        .values(status="cancelled", finished_at=datetime.now(UTC))).rowcount or 0
    pull.status, pull.finished_at = "cancelled", datetime.now(UTC)
    audit.record(session, "pull.cancel", "data_pull", pull.id, actor_id=actor_id, actor_label=actor_label,
                 after={"jobs_cancelled": n})
    return {"pull_id": pull.id, "status": pull.status, "jobs_cancelled": n,
            "note": "jobs already running finish; images they find are kept"}


def retry_failed(session: Session, pull_id: int, actor_id: int | None, actor_label: str) -> dict:
    pull = _get(session, pull_id, lock=True)
    if pull.status not in ("partial", "failed"):
        raise Conflict(f"only a partial or failed pull can be retried; this one is {pull.status}")
    n = session.execute(update(Job).where(Job.pull_id == pull.id, Job.status == "dead")
                        .values(status="queued", attempts=0, run_after=func.now(), finished_at=None)).rowcount or 0
    pull.status, pull.finished_at = "searching", None
    audit.record(session, "pull.retry", "data_pull", pull.id, actor_id=actor_id, actor_label=actor_label,
                 after={"jobs_requeued": n})
    return {"pull_id": pull.id, "status": pull.status, "jobs_requeued": n}


def _get(session: Session, pull_id: int, lock: bool = False) -> DataPull:
    pull = session.get(DataPull, pull_id, with_for_update=lock)
    if pull is None:
        raise NotFound(f"pull {pull_id} not found")
    return pull


# ---------------------------------------------------------------- running a chunk

def run_chunk(session: Session, p: dict) -> dict:
    from .catalogue import _ingest_area, search_area

    pull = _get(session, int(p["pull_id"]))
    if pull.status == "cancelled":
        return {"skipped": "pull cancelled"}
    if pull.status == "queued":
        pull.status, pull.started_at = "searching", datetime.now(UTC)
    region = session.get(Region, p["region"])
    area = search_area(session, region) if region else None
    if area is None:
        return {"region": p["region"], "skipped": "no monitored farms"}
    start, end = date.fromisoformat(p["start"]), date.fromisoformat(p["end"])
    cloud = pull.options.get("max_cloud")
    res = _ingest_area(session, get_profile(pull.collection), pull.collection, area, start, end,
                       region.max_cloud_pct if cloud is None else cloud, pull_id=pull.id,
                       auto_process=pull.options.get("auto_process", True))
    _advance_watermark(session, pull, region.code, start, end, res.get("latest_image_at"))
    return {"region": region.code, "start": p["start"], "end": p["end"], **res}


def _advance_watermark(session, pull, region_code, start, end, latest) -> None:
    """Move covered_through forward only when this window joins on to what is already covered (no gaps)."""
    mark = session.get(IngestWatermark, (pull.collection, region_code), with_for_update=True)
    latest_at = datetime.fromisoformat(latest) if latest else None
    if mark is None:
        session.execute(insert(IngestWatermark).values(
            collection=pull.collection, region_code=region_code, covered_through=end, latest_image_at=latest_at,
            last_pull_id=pull.id).on_conflict_do_nothing())
        return
    if start <= mark.covered_through + timedelta(days=1) and end > mark.covered_through:
        mark.covered_through = end
    if latest_at and (mark.latest_image_at is None or latest_at > mark.latest_image_at):
        mark.latest_image_at = latest_at
    mark.last_success_at, mark.last_pull_id = datetime.now(UTC), pull.id


# ---------------------------------------------------------------- progress

def progress(session: Session, pull_id: int) -> dict:
    """Counts of the pull's jobs by step and status, and of the scenes it found by status."""
    jobs: dict[str, dict[str, int]] = {CHUNK_KIND: {}, PROCESS_KIND: {}}
    for kind, st, n in session.execute(select(Job.kind, Job.status, func.count()).where(Job.pull_id == pull_id)
                                       .group_by(Job.kind, Job.status)):
        jobs.setdefault(kind, {})[st] = n
    scenes = dict(session.execute(select(Scene.status, func.count()).where(Scene.pull_id == pull_id)
                                  .group_by(Scene.status)).all())
    found = new = 0
    providers: set[str] = set()
    for (r,) in session.execute(select(Job.result).where(Job.pull_id == pull_id, Job.kind == CHUNK_KIND,
                                                         Job.status == "succeeded")):
        found += (r or {}).get("found", 0)
        new += (r or {}).get("new", 0)
        if (r or {}).get("provider"):
            providers.add(r["provider"])
    return {"search": jobs[CHUNK_KIND], "process": jobs[PROCESS_KIND], "scenes": scenes,
            "found": found, "new": new, "providers": sorted(providers)}


def refresh(session: Session, pull_id: int) -> None:
    """Recompute status and summary from the pull's jobs. Called by the worker after each job of the pull."""
    pull = session.get(DataPull, pull_id, with_for_update=True)
    if pull is None or pull.status in ("completed", "cancelled"):
        return
    pr = progress(session, pull_id)
    pending = lambda d: d.get("queued", 0) + d.get("running", 0)  # noqa: E731
    pull.summary = {**pull.summary, **{k: pr[k] for k in ("found", "new", "providers", "scenes")},
                    "search": pr["search"], "process": pr["process"]}
    if pending(pr["search"]):
        pull.status = "searching"
        return
    if pending(pr["process"]):
        pull.status = "processing"
        return
    dead = pr["search"].get("dead", 0) + pr["process"].get("dead", 0)
    ok = pr["search"].get("succeeded", 0)
    pull.status = "failed" if ok == 0 and dead else "partial" if dead else "completed"
    pull.finished_at = datetime.now(UTC)
    if pull.options.get("evaluate_after") and pr["new"] and pull.status != "failed" \
            and not too_old_for_live_run(pull.end_date):
        jid = enqueue(session, "evaluate_rules", {"as_of": date.today().isoformat(), "trigger": f"pull:{pull.id}"},
                      dedupe_key=f"evaluate_rules:pull:{pull.id}", pull_id=pull.id)
        pull.summary = {**pull.summary, "evaluate_job": jid}


# ---------------------------------------------------------------- freshness

def freshness(session: Session) -> list[dict]:
    """Per sensor and enabled region: searched through which date, newest image, SLA state."""
    today = date.today()
    marks = {(m.collection, m.region_code): m for m in session.scalars(select(IngestWatermark))}
    out = []
    for r in session.scalars(select(Region).where(Region.enabled).order_by(Region.code)):
        farms = session.scalar(select(func.count()).where(Farm.monitoring_enabled, Farm.region_code == r.code)) or 0
        for col in r.collections:
            m = marks.get((col, r.code))
            lag = (today - m.covered_through).days if m else None
            state = "no_farms" if not farms else "never" if m is None else \
                "fresh" if lag <= FRESH_DAYS else "aging" if lag <= AGING_DAYS else "stale"
            out.append({"collection": col, "region": r.code, "region_name": r.name, "farms": farms,
                        "covered_through": m.covered_through if m else None,
                        "latest_image_at": m.latest_image_at if m else None,
                        "last_success_at": m.last_success_at if m else None, "lag_days": lag, "state": state})
    return out


def serialize(pull: DataPull, detail: dict | None = None) -> dict:
    s = pull.summary or {}
    search, process = s.get("search", {}), s.get("process", {})
    done = lambda d: sum(v for k, v in d.items() if k not in ("queued", "running"))  # noqa: E731
    return {"id": pull.id, "collection": pull.collection, "region": pull.region_code, "start": pull.start_date,
            "end": pull.end_date, "mode": pull.mode, "trigger": pull.trigger, "reason": pull.reason,
            "options": pull.options, "status": pull.status, "requested_by": pull.requested_label,
            "created_at": pull.created_at, "started_at": pull.started_at, "finished_at": pull.finished_at,
            "chunks_total": pull.chunks_total, "chunks_done": done(search),
            "chunks_failed": search.get("dead", 0), "found": s.get("found", 0), "new": s.get("new", 0),
            "processed": (s.get("scenes") or {}).get("processed", 0), "process_done": done(process),
            "process_total": sum(process.values()), "process_failed": process.get("dead", 0),
            "providers": s.get("providers", []), "skipped_regions": s.get("skipped_regions", []),
            **({"detail": detail} if detail else {})}
