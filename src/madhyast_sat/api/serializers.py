import json
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..media import signed_url
from ..models import Alert, Farm, RuleSet, Society


def geojson(session: Session, geom) -> dict | None:
    if geom is None:
        return None
    return json.loads(session.scalar(select(func.ST_AsGeoJSON(geom, 6))))


def farm_summary(f: Farm) -> dict:
    return {
        "id": f.id, "external_id": f.external_id, "farmer": f.farmer.name if f.farmer else None,
        "region": f.region_code, "crop": f.crop_code, "admin": f.admin_path,
        "area_ha": f.area_ha, "plants": f.plants, "intercrops": f.intercrops, "irrigated": f.irrigated,
        "monitor_tier": f.monitor_tier, "monitoring_enabled": f.monitoring_enabled, "gps_quality": f.gps_quality,
        "boundary_status": f.boundary_status, "last_clear_obs": f.last_clear_obs,
    }


def farm_detail(session: Session, f: Farm) -> dict:
    fr = f.farmer
    society = session.scalar(select(Society.name).where(Society.id == fr.society_id)) if fr and fr.society_id else None
    return {
        **farm_summary(f),
        "farmer_gender": fr.gender if fr else None, "farmer_age": fr.age if fr else None, "society": society,
        "survey_status": f.survey_status, "irrigation_source": f.irrigation_source, "attrs": f.attrs,
        "boundary_source": f.boundary_source, "boundary_vertices": f.boundary_vertices,
        "boundary_issues": f.boundary_issues, "boundary_area_ha": f.boundary_area_ha,
        "weather_cell_id": f.weather_cell_id,
        "gps": geojson(session, f.gps), "boundary": geojson(session, f.boundary),
        "monitor_geom": geojson(session, f.monitor_geom),
    }


def alert_summary(a: Alert) -> dict:
    return {
        "id": a.id, "programme": a.programme_code, "farm_id": a.farm_id,
        "farm": a.farm.external_id if a.farm else None,
        "region": a.farm.region_code if a.farm else None, "crop": a.farm.crop_code if a.farm else None,
        "admin": a.farm.admin_path if a.farm else [],
        "rule_code": a.rule_code, "category": a.category, "severity": a.severity, "priority": a.priority,
        "confidence": a.confidence, "status": a.status, "title": a.title, "obs_date": a.obs_date,
        "first_fired_at": a.first_fired_at, "last_seen_at": a.last_seen_at, "occurrences": a.occurrences,
        "assignee_id": a.assignee_id, "due_at": a.due_at, "closed_at": a.closed_at,
        "why": (a.evidence or {}).get("summary", []),
        "item_type": a.item_type, "area_name": a.area_name, "requires_approval": a.requires_approval,
        "data_age_days": a.data_age_days, "stale": a.stale, "escalation_level": a.escalation_level,
        "pop_credit": bool((a.evidence or {}).get("pop_credit")),
        "overdue": bool(a.due_at and a.status in ("approved", "in_field") and a.due_at < datetime.now(UTC)),
    }


def alert_detail(a: Alert, validations: list) -> dict:
    return {
        **alert_summary(a), "advice": a.advice, "close_reason": a.close_reason, "evidence": a.evidence,
        "events": [{"at": e.at, "actor": e.actor_label, "event": e.event, "from": e.from_status, "to": e.to_status,
                    "note": e.note} for e in a.events],
        "validations": [{"id": v.id, "outcome": v.outcome, "observed_at": v.observed_at, "notes": v.notes,
                         "validator_id": v.validator_id, "photos": [signed_url(m) for m in v.photos],
                         "distance_m": v.distance_m, "geofence_ok": v.geofence_ok} for v in validations],
    }


def rule_set(rs: RuleSet, errors: list[str] | None = None, full: bool = True) -> dict:
    out = {
        "id": rs.id, "programme": rs.programme_code, "label": rs.label, "status": rs.status,
        "description": rs.description,
        "change_note": rs.change_note, "parent_id": rs.parent_id, "created_by": rs.created_by,
        "created_at": rs.created_at, "submitted_at": rs.submitted_at, "activated_at": rs.activated_at,
        "retired_at": rs.retired_at, "rule_count": len(rs.rules),
        "approvals": [{"approver_id": a.approver_id, "decision": a.decision, "comment": a.comment, "at": a.at}
                      for a in rs.approvals],
    }
    if full:
        out["engine"] = rs.engine
        out["rules"] = [r.definition for r in rs.rules]
    if errors is not None:
        out["validation_errors"] = errors
    return out
