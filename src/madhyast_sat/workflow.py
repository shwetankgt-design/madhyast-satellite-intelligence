"""Workflow board (X-13) and field data.

Stages: New -> In review -> Approved -> In field -> Verified -> Closed; Rejected from any open stage.
- FR-AI-01: approving needs alerts:approve (agronomist); high-priority, low-confidence and stale items wait here.
- Dispatch assigns an LRP and sends the task card. Field officers act only on items assigned to them.
- FR-SAT-13: a verified crop action earns package-of-practices (PoP) compliance credit.
- FR-FLD-04: overdue items escalate to the FPO manager, then the agronomy lead.
Also: boundary-walk and data-fix items, LRP field checks with geo-fence, scouting reports, boundary updates."""

from datetime import UTC, datetime, timedelta

from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import audit, registry, scope
from .errors import Conflict, Forbidden, Invalid, NotFound
from .geo import check_boundary
from .models import (
    OPEN_ALERT_STATUSES,
    Alert,
    AlertEvent,
    AppUser,
    Farm,
    FieldValidation,
    Media,
    Programme,
    RuleSet,
    ScoutingReport,
)
from .rules.lifecycle import dispatch, escalation_recipients, notify_dispatch, notify_escalation, pick_officer
from .security import Principal

GEOFENCE_M = 100.0
SLA_DAYS = {"high": 2, "medium": 5, "low": 10}

# action -> (allowed from-statuses, to-status, note required, permission)
TRANSITIONS = {
    "review": ({"new"}, "in_review", False, "alerts:write"),
    "approve": ({"new", "in_review"}, "approved", False, "alerts:approve"),
    "dispatch": ({"approved"}, "in_field", False, "alerts:write"),
    "assign": ({"in_field"}, "in_field", False, "alerts:write"),
    "close": ({"approved", "in_field", "verified"}, "closed", False, "alerts:write"),
    "reject": (set(OPEN_ALERT_STATUSES), "rejected", True, "alerts:write"),
}
FIELD_ONLY = {"field_officer", "viewer"}


def _alert(session: Session, alert_id: int, lock: bool = True) -> Alert:
    a = session.get(Alert, alert_id, with_for_update=lock)
    if a is None:
        raise NotFound(f"item {alert_id} not found")
    return a


def _is_office(actor: Principal) -> bool:
    return actor.can("alerts:write") and not set(actor.roles) <= FIELD_ONLY


def _check_field_scope(actor: Principal, a: Alert) -> None:
    """Field officers act only on items assigned to them; office roles act on any item."""
    if not _is_office(actor) and a.assignee_id != actor.user_id:
        raise Forbidden("this item is not assigned to you")


def allowed_actions(actor: Principal, a: Alert) -> list[str]:
    if not _is_office(actor):
        return []
    return [k for k, (frm, _, _, perm) in TRANSITIONS.items() if a.status in frm and actor.can(perm)]


def transition(session: Session, actor: Principal, alert_id: int, action: str, note: str = "",
               assignee_id: int | None = None) -> Alert:
    if action not in TRANSITIONS:
        raise Invalid(f"unknown action {action}; allowed: {sorted(TRANSITIONS)}")
    allowed, to, note_required, perm = TRANSITIONS[action]
    a = _alert(session, alert_id)
    if not _is_office(actor):
        raise Forbidden("field officers update items through field checks in the field app")
    scope.check_alert(session, actor, a, alert_id)  # FPO managers act only inside their territory
    if not actor.can(perm):
        raise Forbidden(f"{action} needs permission {perm}")
    if a.status not in allowed:
        raise Conflict(f"cannot {action} an item that is {a.status.replace('_', ' ')}")
    if action == "close" and a.status != "verified" and not note.strip():
        raise Invalid("closing without a field verification needs a note")
    if note_required and not note.strip():
        raise Invalid(f"{action} needs a note")
    frm = a.status
    farm = session.get(Farm, a.farm_id) if a.farm_id else None
    if action in ("dispatch", "assign"):
        if assignee_id:
            user = session.get(AppUser, assignee_id)
            if not user or "field_officer" not in user.roles or not user.active:
                raise Invalid("assignee must be an active field officer")
        else:
            ref = farm or _village_ref_farm(session, a)
            user = pick_officer(session, ref.region_code if ref else None, place_names(ref, a.area_name))
            if user is None:
                raise Invalid("no field officer covers this area; choose one")
        if action == "dispatch":
            dispatch(session, a, farm, user, actor.label, actor.user_id)
        else:
            a.assignee_id = user.id
            a.events.append(AlertEvent(actor_id=actor.user_id, actor_label=actor.label, event="reassigned",
                                       from_status=frm, to_status=frm, note=note or f"to {user.name or user.subject}"))
            notify_dispatch(session, a, farm, user)
    else:
        a.status = to
        if to in ("closed", "rejected"):
            a.closed_at, a.close_reason = datetime.now(UTC), note or ("verified in the field" if frm == "verified"
                                                                      else action)
        a.events.append(AlertEvent(actor_id=actor.user_id, actor_label=actor.label, event=action, from_status=frm,
                                   to_status=to, note=note))
    audit.record(session, f"alert.{action}", "alert", a.id, actor_id=actor.user_id, actor_label=actor.label,
                 before={"status": frm}, after={"status": a.status, "note": note, "assignee_id": a.assignee_id})
    return a


def add_validation(session: Session, actor: Principal, alert_id: int, outcome: str, observed_at: datetime,
                   notes: str, lon: float | None, lat: float | None, photos: list[str]) -> FieldValidation:
    """LRP field check. Confirmed/partial -> Verified (+PoP credit for crop actions); not found -> Rejected."""
    a = _alert(session, alert_id)
    _check_field_scope(actor, a)
    if observed_at > datetime.now(UTC) + timedelta(minutes=5):
        raise Invalid("observed_at is in the future")
    if a.status not in OPEN_ALERT_STATUSES or a.status == "verified":
        raise Conflict(f"item is {a.status.replace('_', ' ')}; nothing to verify")
    for mid in photos:
        m = session.get(Media, mid)
        # Evidence must be the validator's own, unused upload: no reusing another visit's or another user's photo.
        if not m or m.uploaded_by != actor.user_id or (m.alert_id is not None and m.alert_id != a.id):
            raise Invalid(f"unknown photo {mid}")
    dist = None
    if lon is not None and lat is not None and a.farm_id:
        dist = session.scalar(select(func.ST_Distance(
            func.Geography(func.coalesce(Farm.monitor_geom, Farm.gps)),
            func.Geography(func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326)))).where(Farm.id == a.farm_id))
    v = FieldValidation(alert_id=a.id, validator_id=actor.user_id, outcome=outcome, observed_at=observed_at,
                        notes=notes, photos=photos, distance_m=round(dist, 1) if dist is not None else None,
                        geofence_ok=None if dist is None else dist <= GEOFENCE_M,
                        location=from_shape(Point(lon, lat), srid=4326) if lon is not None and lat is not None
                        else None)
    session.add(v)
    for mid in photos:
        session.get(Media, mid).alert_id = a.id
    fence = "" if dist is None else (
        f" · {dist:.0f} m from farm" + ("" if dist <= GEOFENCE_M else " (outside geo-fence)"))
    a.events.append(AlertEvent(actor_id=actor.user_id, actor_label=actor.label, event="field_check",
                               note=f"{outcome.replace('_', ' ')}{fence}. {notes}".strip(),
                               data={"outcome": outcome, "photos": photos, "distance_m": v.distance_m}))
    frm = a.status
    if outcome == "not_found":
        a.status, a.closed_at, a.close_reason = "rejected", datetime.now(UTC), "false positive (field check)"
        a.events.append(AlertEvent(actor_id=actor.user_id, actor_label=actor.label, event="reject", from_status=frm,
                                   to_status="rejected", note=a.close_reason))
    else:
        a.status = "verified"
        a.events.append(AlertEvent(actor_id=actor.user_id, actor_label=actor.label, event="verified",
                                   from_status=frm, to_status="verified",
                                   note="visit logged with geo-tagged evidence" if photos or dist is not None
                                   else "visit logged"))
        if a.item_type == "crop" and v.geofence_ok:
            a.evidence = {**(a.evidence or {}), "pop_credit": True}
            a.events.append(AlertEvent(actor_label="Rule engine", event="pop_credit",
                                       note="package-of-practices compliance credit awarded (FR-SAT-13)"))
        elif a.item_type == "crop":
            # FR-SAT-13 credit needs proof of presence: a location captured within the geo-fence.
            a.events.append(AlertEvent(actor_label="Rule engine", event="pop_credit_withheld",
                                       note="no PoP credit: location missing or outside the geo-fence"))
    session.flush()
    audit.record(session, "alert.validate", "alert", a.id, actor_id=actor.user_id, actor_label=actor.label,
                 after={"outcome": outcome, "validation_id": v.id, "distance_m": v.distance_m})
    return v


def create_work_item(session: Session, actor: Principal, item_type: str, title: str, advice: str,
                     priority: str, farm_ids: list[int] | None = None, area_name: str | None = None,
                     reason: str = "", due_days: int | None = None) -> list[Alert]:
    """Boundary-walk requests and data fixes from the coverage screen. One item per farm, or one per village."""
    if not _is_office(actor):
        raise Forbidden("work items are created by the office team")
    if item_type not in ("enrol", "dq"):
        raise Invalid("item_type must be enrol (boundary walk) or dq (data fix)")
    if not farm_ids and not area_name:
        raise Invalid("give farm_ids or an area_name")
    code = "WALK-01" if item_type == "enrol" else "DQ-FIX"
    now = datetime.now(UTC)
    farms = list(session.scalars(select(Farm).where(Farm.id.in_(farm_ids)))) if farm_ids else []
    targets = [(f, None) for f in farms] or [(None, area_name)]
    village_farms = []
    if area_name and not farms:
        village_farms = list(session.scalars(select(Farm).where(Farm.admin_path.contains([{"name": area_name}]))))
    created = []
    for farm, area in targets:
        ref_farm = farm or (village_farms[0] if village_farms else None)
        prog = _programme_for(session, ref_farm)
        rs = session.scalar(select(RuleSet).where(RuleSet.programme_code == prog, RuleSet.status == "live"))
        if rs is None:
            raise Conflict(f"programme {prog} has no live rule set")
        dup = select(Alert.id).where(Alert.rule_code == code, Alert.status.in_(OPEN_ALERT_STATUSES))
        dup = dup.where(Alert.farm_id == farm.id) if farm else dup.where(Alert.area_name == area)
        if session.scalar(dup):
            continue
        a = Alert(farm_id=farm.id if farm else None, area_name=area, item_type=item_type, programme_code=prog,
                  rule_code=code, rule_set_id=rs.id, category="data_quality", severity=1 if priority == "low" else 2,
                  priority=priority, confidence="high", status="approved", requires_approval=False, title=title,
                  advice=advice, first_fired_at=now, last_seen_at=now,
                  due_at=now + timedelta(days=due_days or SLA_DAYS[priority]),
                  evidence={"manual": True, "summary": [reason] if reason else [], "channels": ["lrp_app"],
                            "farms": [f.id for f in village_farms][:500]})
        a.events.append(AlertEvent(actor_id=actor.user_id, actor_label=actor.label, event="created", to_status="new",
                                   note=reason or title))
        a.events.append(AlertEvent(actor_id=actor.user_id, actor_label=actor.label, event="approved",
                                   from_status="new", to_status="approved", note="requested by " + actor.label))
        session.add(a)
        session.flush()
        officer = pick_officer(session, ref_farm.region_code if ref_farm else None, place_names(ref_farm, area))
        if officer:
            dispatch(session, a, farm, officer, actor.label, actor.user_id)
        created.append(a)
    audit.record(session, "work_item.create", "alert", ",".join(str(a.id) for a in created) or "-",
                 actor_id=actor.user_id, actor_label=actor.label,
                 after={"type": item_type, "count": len(created), "area": area_name})
    return created


def place_names(farm: Farm | None, area: str | None = None) -> list[str]:
    """Admin names broad -> specific for territory matching; for a village item, the path down to that village."""
    path = [x["name"] for x in (farm.admin_path if farm else [])]
    if area:
        return path[: path.index(area) + 1] if area in path else path[:-1] + [area] if path else [area]
    return path


def _village_ref_farm(session: Session, a: Alert) -> Farm | None:
    ids = (a.evidence or {}).get("farms") or []
    if ids:
        return session.get(Farm, ids[0])
    return session.scalar(select(Farm).where(Farm.admin_path.contains([{"name": a.area_name}])).limit(1)) \
        if a.area_name else None


def _programme_for(session: Session, farm: Farm | None) -> str:
    progs = list(session.scalars(select(Programme).where(Programme.enabled).order_by(Programme.code)))
    for p in progs:
        if farm is None or ((not p.regions or farm.region_code in p.regions)
                            and (not p.crops or farm.crop_code in p.crops)):
            return p.code
    raise Conflict("no programme covers this farm")


def escalate_overdue(session: Session) -> dict:
    """FR-FLD-04: overdue approved / in-field items go to the FPO manager, then (2 days later) the agronomy lead."""
    now = datetime.now(UTC)
    n1 = n2 = sent = 0
    for a in session.scalars(select(Alert).where(Alert.status.in_(("approved", "in_field")), Alert.due_at < now)):
        if a.escalation_level == 0:
            level, role, who, note = 1, "fpo_manager", "FPO manager", f"overdue since {a.due_at:%d %b}"
        elif a.escalation_level == 1 and a.due_at < now - timedelta(days=2):
            level, role, who, note = 2, "agronomist", "agronomy lead", "still overdue after 2 days"
        else:
            continue
        farm = session.get(Farm, a.farm_id) if a.farm_id else _village_ref_farm(session, a)
        users = escalation_recipients(session, role, farm.region_code if farm else None, place_names(farm, a.area_name))
        notify_escalation(session, a, farm if a.farm_id else None, users, level)
        sent += len(users)
        names = ", ".join(u.name or u.subject for u in users) or f"nobody: no {who} covers this area"
        a.escalation_level = level
        n1, n2 = n1 + (level == 1), n2 + (level == 2)
        a.events.append(AlertEvent(actor_label="SLA monitor", event="escalated",
                                   note=f"{note}; escalated to {who} (notified: {names})",
                                   data={"level": level, "notified": [u.id for u in users]}))
    return {"to_fpo_manager": n1, "to_agronomy_lead": n2, "notifications": sent}


def add_scouting(session: Session, actor: Principal, farm_id: int, rule_code: str, observed_at: datetime,
                 notes: str) -> ScoutingReport:
    if not session.get(Farm, farm_id):
        raise NotFound(f"farm {farm_id} not found")
    r = ScoutingReport(farm_id=farm_id, rule_code=rule_code, reporter_id=actor.user_id, observed_at=observed_at,
                       notes=notes)
    session.add(r)
    session.flush()
    audit.record(session, "scouting.create", "farm", farm_id, actor_id=actor.user_id, actor_label=actor.label,
                 after={"rule_code": rule_code, "id": r.id})
    return r


def update_boundary(session: Session, actor: Principal, farm_id: int, coords: list[tuple[float, float]],
                    source: str = "walked"):
    farm = session.get(Farm, farm_id, with_for_update=True)
    if farm is None:
        raise NotFound(f"farm {farm_id} not found")
    chk = check_boundary(coords, farm.area_ha)
    before = {"status": farm.boundary_status, "tier": farm.monitor_tier}
    before_vertices, before_issues = farm.boundary_vertices, farm.boundary_issues
    farm.boundary_vertices, farm.boundary_issues = chk.vertices, chk.issues + chk.warnings
    if chk.polygon is not None:
        farm.boundary = from_shape(chk.polygon, srid=4326)
        farm.boundary_status, farm.boundary_source, farm.boundary_area_ha = "valid", source, chk.area_ha
        c = chk.polygon.representative_point()
        if farm.region_code is None:
            farm.region_code = registry.region_for_point(session, c.x, c.y)
        registry.finalise_monitoring(session, farm, c)
        from .jobs.queue import enqueue

        enqueue(session, "backfill_farm", {"farm_id": farm.id}, dedupe_key=f"backfill_farm:{farm.id}", priority=5)
    elif farm.boundary is not None and before["status"] == "valid":
        # A bad re-walk never replaces a good boundary: keep it (and its status), record the failed attempt.
        farm.boundary_vertices, farm.boundary_issues = before_vertices, before_issues
        farm.attrs = {**(farm.attrs or {}), "last_failed_walk": {"source": source, "issues": chk.issues,
                                                                 "at": datetime.now(UTC).isoformat()}}
    else:
        farm.boundary_status = "rejected"
    audit.record(session, "farm.boundary", "farm", farm.id, actor_id=actor.user_id, actor_label=actor.label,
                 before=before, after={"status": farm.boundary_status, "issues": farm.boundary_issues,
                                       "area_ha": chk.area_ha})
    return farm, chk
