"""Territory scoping. Field officers and FPO managers see and change only farms inside their own territory
(app_user.territory: {"areas": [admin names at any level], "regions": [region codes]}). Office roles see all.
Out-of-scope records answer 404, so ids cannot be probed."""

from sqlalchemy import false, or_, select
from sqlalchemy.orm import Session

from .errors import NotFound
from .models import Alert, Farm
from .security import Principal


def farm_clause(p: Principal):
    """SQL filter on Farm for this principal, or None when unrestricted. No territory = no farms."""
    if not p.scoped:
        return None
    conds = [Farm.admin_path.contains([{"name": a}]) for a in p.areas]
    if p.regions:
        conds.append(Farm.region_code.in_(p.regions))
    return or_(*conds) if conds else false()


def farm_ids(session: Session, p: Principal) -> list[int] | None:
    """Farm ids in scope, or None when unrestricted. Never empty: [-1] stands for 'none', so callers that treat
    an empty list as 'all farms' stay safe."""
    clause = farm_clause(p)
    if clause is None:
        return None
    return list(session.scalars(select(Farm.id).where(clause))) or [-1]


def farm_in_scope(p: Principal, farm: Farm | None) -> bool:
    if not p.scoped:
        return True
    if farm is None:
        return False
    names = {a.get("name") for a in farm.admin_path or []}
    return bool(names & set(p.areas)) or (farm.region_code is not None and farm.region_code in p.regions)


def check_farm(p: Principal, farm: Farm | None, farm_id: int | str | None = None) -> Farm:
    if farm is None or not farm_in_scope(p, farm):
        raise NotFound(f"farm {farm_id if farm_id is not None else ''} not found".replace("  ", " "))
    return farm


def alert_in_scope(session: Session, p: Principal, a: Alert) -> bool:
    if not p.scoped or a.assignee_id == p.user_id:
        return True
    if a.farm_id:
        return farm_in_scope(p, session.get(Farm, a.farm_id))
    return bool(a.area_name and a.area_name in p.areas)


def check_alert(session: Session, p: Principal, a: Alert | None, alert_id: int) -> Alert:
    if a is None or not alert_in_scope(session, p, a):
        raise NotFound(f"item {alert_id} not found")
    return a
