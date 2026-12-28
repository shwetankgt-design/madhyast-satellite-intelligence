"""Programme views from the Satellite Intelligence design: Today / Command centre, Coverage, Exceptions, Plot
intelligence, Imagery pipeline, Workflow board, Field cards, Calibration, Search."""

import base64
import binascii
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, or_, select
from sqlalchemy.orm import Session, selectinload

from ... import insights, outlook, plot, scope, workflow
from ...config import get_settings
from ...errors import Invalid
from ...media import signed_url
from ...models import OPEN_ALERT_STATUSES, Alert, AppUser, Farm, Farmer, Media
from ...security import Principal, get_session, require, require_any, require_screen
from .. import serializers

router = APIRouter(tags=["programme views"])


@router.get("/overview", dependencies=[Depends(require_screen("today", "command"))])
def overview(programme: str | None = None, session: Session = Depends(get_session),
             _: Principal = Depends(require("farms:read"))):
    """Today and Command centre: status mix, by taluk and society, attention, latency, follow-through, signals."""
    return insights.overview(session, programme)


@router.get("/health", dependencies=[Depends(require_screen("farmers", "today", "command", "plot"))])
def health(programme: str | None = None, status: str | None = None, taluk: str | None = None,
           tier: str | None = None, q: str | None = None, session: Session = Depends(get_session),
           p: Principal = Depends(require_any("farms:read", "plot"))):
    """Farm explorer: every monitored farm with labels, status, issue and risk."""
    recs = insights.farm_health(session, programme, scope.farm_ids(session, p))
    if status:
        recs = [r for r in recs if r["status"] == status]
    if taluk:
        recs = [r for r in recs if r["taluk"] == taluk]
    if tier:
        recs = [r for r in recs if r["tier"] == tier]
    if q:
        ql = q.lower()
        recs = [r for r in recs if ql in (r["external_id"] or "").lower() or ql in (r["farmer"] or "").lower()
                or ql in (r["village"] or "").lower()]
    return sorted(recs, key=lambda r: (-r["risk"], r["external_id"]))


@router.get("/exceptions", dependencies=[Depends(require_screen("exceptions"))])
def exceptions(programme: str | None = None, taluk: str | None = None, society: str | None = None,
               issue: str | None = None, top: int = Query(30, ge=1, le=500),
               session: Session = Depends(get_session), p: Principal = Depends(require("farms:read"))):
    ids = scope.farm_ids(session, p)
    out = insights.exceptions(session, programme, taluk, society, issue, top, ids)
    out["crop_verification"] = insights.crop_verification(insights.farm_health(session, programme, ids), session)
    return out


@router.get("/outlook", dependencies=[Depends(require_screen("outlook"))])
def production_outlook(programme: str | None = None, session: Session = Depends(get_session),
                       p: Principal = Depends(require_screen("outlook"))):
    """Buyer view: expected volume, range and buying readiness per farm. Carries no farmer names or exact locations."""
    return outlook.outlook(session, programme, scope.farm_ids(session, p))


@router.get("/coverage", dependencies=[Depends(require_screen("coverage"))])
def coverage(region: str | None = None, session: Session = Depends(get_session),
             _: Principal = Depends(require("farms:read"))):
    return insights.coverage(session, region)


@router.get("/pipeline/overview", dependencies=[Depends(require_screen("pipeline"))])
def pipeline_overview(session: Session = Depends(get_session), _: Principal = Depends(require("scenes:read"))):
    return insights.pipeline(session)


@router.get("/calibration/summary", dependencies=[Depends(require_screen("calibration"))])
def calibration_summary(programme: str, session: Session = Depends(get_session),
                        _: Principal = Depends(require("calibration:read"))):
    return insights.calibration_summary(session, programme)


@router.get("/plot-farms", dependencies=[Depends(require_screen("plot", "farmers"))])
def plot_farms(session: Session = Depends(get_session), p: Principal = Depends(require_any("farms:read", "plot"))):
    """Every registered farm for the Plot intelligence picker, with how much GIS data it has."""
    stmt = select(Farm.id, Farm.external_id, Farmer.name, Farm.boundary.is_not(None),
                  or_(Farm.gps.is_not(None), Farm.boundary_vertices > 0)).join(Farmer).order_by(Farmer.name, Farm.id)
    if (clause := scope.farm_clause(p)) is not None:
        stmt = stmt.where(clause)
    return [{"farm_id": i, "external_id": x, "farmer": n, "gis": "full" if full else "partial" if some else "none"}
            for i, x, n, full, some in session.execute(stmt)]


@router.get("/farms/{farm_id}/plot", dependencies=[Depends(require_screen("plot", "farmers"))])
def farm_plot(farm_id: int, obs_date: date | None = Query(None, alias="date"), index: str = "NDVI",
              session: Session = Depends(get_session), p: Principal = Depends(require_any("farms:read", "plot"))):
    scope.check_farm(p, session.get(Farm, farm_id), farm_id)
    return plot.plot_intelligence(session, farm_id, obs_date, index)


@router.get("/farms/{farm_id}/trend", dependencies=[Depends(require_screen("plot", "farmers"))])
def farm_trend(farm_id: int, index: str = "NDVI", start: date | None = None, end: date | None = None,
               session: Session = Depends(get_session), p: Principal = Depends(require_any("farms:read", "plot"))):
    scope.check_farm(p, session.get(Farm, farm_id), farm_id)
    end = end or date.today()
    return plot.season_trend(session, farm_id, index, start or end - timedelta(days=150), end)


@router.get("/farms/{farm_id}/farmer-view")
def farmer_view(farm_id: int, lang: Literal["kn", "en"] = "kn", session: Session = Depends(get_session),
                p: Principal = Depends(require("farms:read"))):
    scope.check_farm(p, session.get(Farm, farm_id), farm_id)
    return plot.farmer_view(session, farm_id, lang)


@router.get("/alerts/{alert_id}/task-card")
def task_card(alert_id: int, lang: Literal["kn", "en"] = "en", session: Session = Depends(get_session),
              p: Principal = Depends(require("alerts:read"))):
    a = scope.check_alert(session, p, session.get(Alert, alert_id), alert_id)
    return plot.task_card(session, a, lang)


# ---------------------------------------------------------------- workflow board


@router.get("/board")
def board(programme: str | None = None, item_type: str | None = None, priority: str | None = None,
          area: str | None = None, overdue: bool = False, include_closed_days: int = 14,
          session: Session = Depends(get_session), p: Principal = Depends(require("alerts:read"))):
    since = datetime.now(UTC) - timedelta(days=include_closed_days)
    q = select(Alert).where(or_(Alert.status.in_(OPEN_ALERT_STATUSES), Alert.closed_at >= since))
    if programme:
        q = q.where(Alert.programme_code == programme)
    if item_type:
        q = q.where(Alert.item_type == item_type)
    if priority:
        q = q.where(Alert.priority == priority)
    if area:
        q = q.outerjoin(Farm, Farm.id == Alert.farm_id).where(
            or_(Farm.admin_path.contains([{"name": area}]), Alert.area_name == area))
    if overdue:
        q = q.where(Alert.status.in_(("approved", "in_field")), Alert.due_at < datetime.now(UTC))
    if set(p.roles) <= {"field_officer"}:
        q = q.where(Alert.assignee_id == p.user_id)
    elif (clause := scope.farm_clause(p)) is not None:  # FPO manager: their territory only
        q = q.where(or_(Alert.farm_id.in_(select(Farm.id).where(clause)), Alert.area_name.in_(p.areas or ["-"])))
    items = session.scalars(q.options(selectinload(Alert.farm)).order_by(Alert.severity.desc(), Alert.due_at)).all()
    names = dict(session.execute(select(AppUser.id, AppUser.name)).all())
    cols = {s: [] for s in ("new", "in_review", "approved", "in_field", "verified", "closed")}
    for a in items:
        col = a.status if a.status in cols else "closed"
        cols[col].append({**serializers.alert_summary(a), "assignee": names.get(a.assignee_id),
                          "allowed_actions": workflow.allowed_actions(p, a)})
    return {"columns": cols, "counts": {k: len(v) for k, v in cols.items()},
            "kpis": {"open": sum(len(cols[k]) for k in ("new", "in_review", "approved", "in_field", "verified")),
                     "awaiting_approval": sum(1 for x in cols["new"] + cols["in_review"] if x["requires_approval"]),
                     "overdue": sum(1 for k in ("approved", "in_field") for x in cols[k] if x["overdue"]),
                     "escalated": sum(1 for k in cols for x in cols[k] if x["escalation_level"]),
                     "verified_14d": len(cols["verified"]) + sum(1 for x in cols["closed"]
                                                                 if x["status"] == "closed")}}


class WorkItemBody(BaseModel):
    item_type: Literal["enrol", "dq"]
    title: str = Field(min_length=3, max_length=200)
    advice: str = ""
    priority: Literal["low", "medium", "high"] = "medium"
    farm_ids: list[int] | None = Field(None, max_length=2000)
    area_names: list[str] | None = Field(None, max_length=100, description="Villages (one item each)")
    reason: str = ""
    due_days: int | None = Field(None, ge=1, le=90)


@router.post("/work-items", status_code=201)
def create_work_items(body: WorkItemBody, session: Session = Depends(get_session),
                      p: Principal = Depends(require("alerts:write"))):
    """Boundary-walk requests (coverage screen) and data fixes (data readiness queue)."""
    created = []
    if body.farm_ids:
        created += workflow.create_work_item(session, p, body.item_type, body.title, body.advice, body.priority,
                                             farm_ids=body.farm_ids, reason=body.reason, due_days=body.due_days)
    for area in body.area_names or []:
        created += workflow.create_work_item(session, p, body.item_type, body.title, body.advice, body.priority,
                                             area_name=area, reason=body.reason, due_days=body.due_days)
    return {"created": len(created), "ids": [a.id for a in created]}


# ---------------------------------------------------------------- photo evidence


class PhotoBody(BaseModel):
    data_url: str = Field(description="data:image/jpeg;base64,...")
    lon: float | None = None
    lat: float | None = None


def _is_image(ctype: str, raw: bytes) -> bool:
    if ctype == "image/jpeg":
        return raw[:3] == b"\xff\xd8\xff"
    if ctype == "image/png":
        return raw[:8] == b"\x89PNG\r\n\x1a\n"
    return raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"


@router.post("/media", status_code=201)
def upload_photo(body: PhotoBody, session: Session = Depends(get_session),
                 p: Principal = Depends(require("validations:write"))):
    s = get_settings()
    head, _, b64 = body.data_url.partition(",")
    ctype = head.removeprefix("data:").removesuffix(";base64")
    if ctype not in ("image/jpeg", "image/png", "image/webp"):
        raise Invalid("photo must be JPEG, PNG or WebP")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise Invalid("photo data is not valid base64") from e
    if len(raw) > s.max_photo_bytes:
        raise Invalid(f"photo is larger than {s.max_photo_bytes // 1_000_000} MB")
    if not _is_image(ctype, raw):  # the declared type must match the bytes; never store arbitrary content
        raise Invalid("photo content does not match its type")
    mid = uuid.uuid4().hex
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[ctype]
    folder = Path(s.media_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{mid}.{ext}"
    path.write_bytes(raw)
    session.add(Media(id=mid, content_type=ctype, size_bytes=len(raw), path=str(path), uploaded_by=p.user_id,
                      lon=body.lon, lat=body.lat))
    return {"id": mid, "url": signed_url(mid)}


# ---------------------------------------------------------------- search


@router.get("/search")
def search(q: str = Query(min_length=2), session: Session = Depends(get_session),
           p: Principal = Depends(require("farms:read"))):
    like = f"%{q}%"
    clause = scope.farm_clause(p)
    fq = (select(Farm.id, Farm.external_id, Farmer.name, Farm.admin_path).join(Farmer, Farmer.id == Farm.farmer_id)
          .where(or_(Farm.external_id.ilike(like), Farmer.name.ilike(like))))
    farms = session.execute((fq if clause is None else fq.where(clause)).limit(8)).all()
    villages = session.execute(select(Farm.admin_path).where(cast(Farm.admin_path, Text).ilike(like)).limit(200)).all()
    vnames = sorted({a["name"] for (path,) in villages for a in path if q.lower() in a["name"].lower()})[:6]
    aq = select(Alert.id, Alert.title, Alert.status).where(Alert.title.ilike(like))
    if p.scoped:
        aq = aq.where(or_(Alert.assignee_id == p.user_id,
                          Alert.farm_id.in_(select(Farm.id).where(clause))))
    alerts = session.execute(aq.order_by(Alert.id.desc()).limit(5)).all()
    return {"farms": [{"id": i, "external_id": e, "farmer": n, "place": " › ".join(a["name"] for a in p or [])}
                      for i, e, n, p in farms],
            "areas": vnames, "items": [{"id": i, "title": t, "status": s} for i, t, s in alerts]}
