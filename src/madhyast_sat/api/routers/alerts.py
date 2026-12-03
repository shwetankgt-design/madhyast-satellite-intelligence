from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ... import analytics, scope, workflow
from ...models import OPEN_ALERT_STATUSES, Alert, Farm, FieldValidation
from ...security import Principal, get_session, require
from .. import schemas, serializers

router = APIRouter(tags=["alerts"])


@router.get("/alerts")
def list_alerts(
    status: list[str] | None = Query(None), open_only: bool = False, rule_code: str | None = None,
    programme: str | None = None, region: str | None = None, crop: str | None = None,
    area: str | None = Query(None, description="Admin area name at any level"), priority: str | None = None,
    assignee_id: int | None = None, mine: bool = False,
    farm_id: int | None = None, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
    session: Session = Depends(get_session), p: Principal = Depends(require("alerts:read")),
):
    q = select(Alert).join(Farm, Farm.id == Alert.farm_id)
    if status:
        q = q.where(Alert.status.in_(status))
    if open_only:
        q = q.where(Alert.status.in_(OPEN_ALERT_STATUSES))
    if rule_code:
        q = q.where(Alert.rule_code == rule_code)
    if programme:
        q = q.where(Alert.programme_code == programme)
    if region:
        q = q.where(Farm.region_code == region)
    if crop:
        q = q.where(Farm.crop_code == crop)
    if area:
        q = q.where(Farm.admin_path.contains([{"name": area}]))
    if priority:
        q = q.where(Alert.priority == priority)
    if farm_id:
        q = q.where(Alert.farm_id == farm_id)
    if mine or set(p.roles) <= {"field_officer"}:
        q = q.where(Alert.assignee_id == p.user_id)
    elif (clause := scope.farm_clause(p)) is not None:
        q = q.where(clause)
    elif assignee_id:
        q = q.where(Alert.assignee_id == assignee_id)
    total = session.scalar(select(func.count()).select_from(q.subquery()))
    rows = session.scalars(
        q.options(selectinload(Alert.farm))
        .order_by(Alert.severity.desc(), Alert.last_seen_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"total": total, "items": [serializers.alert_summary(a) for a in rows]}


@router.get("/alerts/{alert_id}")
def get_alert(alert_id: int, session: Session = Depends(get_session),
              p: Principal = Depends(require("alerts:read"))):
    a = scope.check_alert(session, p, session.get(Alert, alert_id), alert_id)
    vals = session.scalars(select(FieldValidation).where(FieldValidation.alert_id == a.id)).all()
    return {**serializers.alert_detail(a, vals), "allowed_actions": workflow.allowed_actions(p, a)}


@router.post("/alerts/{alert_id}/actions/{action}")
def act(alert_id: int, action: str, body: schemas.AlertAction, session: Session = Depends(get_session),
        p: Principal = Depends(require("alerts:write"))):
    a = workflow.transition(session, p, alert_id, action, body.note, body.assignee_id)
    return serializers.alert_summary(a)


@router.post("/alerts/{alert_id}/validations", status_code=201)
def validate(alert_id: int, body: schemas.ValidationBody, session: Session = Depends(get_session),
             p: Principal = Depends(require("validations:write"))):
    v = workflow.add_validation(session, p, alert_id, body.outcome, body.observed_at, body.notes, body.lon, body.lat,
                                body.photos)
    return {"id": v.id, "outcome": v.outcome}


@router.get("/calibration")
def calibration(start: date, end: date, session: Session = Depends(get_session),
                _: Principal = Depends(require("calibration:read"))):
    return analytics.calibration(session, start, end)
