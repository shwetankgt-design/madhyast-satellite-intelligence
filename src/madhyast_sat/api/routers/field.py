"""Field app (LRP mobile flow), local sign-in for UAT, dashboard and map data for the web console."""

import hmac
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import field, scope
from ...config import get_settings
from ...models import (
    OPEN_ALERT_STATUSES,
    Alert,
    AppUser,
    Farm,
    Farmer,
    FarmIndexStat,
    FarmObservation,
    RuleRun,
    RuleSet,
    Scene,
)
from ...security import (
    Principal,
    get_session,
    issue_local_token,
    permissions_for,
    require,
    require_screen,
    screens_for,
)

router = APIRouter(tags=["field app"])


# ---------------------------------------------------------------- local sign-in (UAT only)


def _local_only(x_uat_code: str | None = Header(None)):
    s = get_settings()
    if s.auth_mode != "local" or s.env not in ("local", "test"):
        raise HTTPException(404, "not available")
    code = s.uat_access_code.get_secret_value() if s.uat_access_code else ""
    if code and not hmac.compare_digest((x_uat_code or "").encode(), code.encode()):
        raise HTTPException(403, "access code required")


@router.get("/auth/dev-users", dependencies=[Depends(_local_only)])
def dev_users(session: Session = Depends(get_session)):
    """Local/test only: users to sign in as. Production signs in through the identity provider."""
    share = get_settings().share_only
    return [{"subject": u.subject, "name": u.name, "roles": u.roles, "territory": u.territory}
            for u in session.scalars(select(AppUser).where(AppUser.active).order_by(AppUser.id))
            if not share or u.roles == ["partner"]]


class DevLogin(BaseModel):
    subject: str


@router.post("/auth/dev-login", dependencies=[Depends(_local_only)])
def dev_login(body: DevLogin, session: Session = Depends(get_session)):
    u = session.scalar(select(AppUser).where(AppUser.subject == body.subject, AppUser.active))
    if not u or (get_settings().share_only and u.roles != ["partner"]):
        raise HTTPException(404, "unknown user")
    return {"token": issue_local_token(u.subject, u.name, u.email, hours=12),
            "user": {"id": u.id, "subject": u.subject, "name": u.name, "roles": u.roles,
                     "permissions": permissions_for(u.roles), "screens": screens_for(u.roles)}}


# ---------------------------------------------------------------- field registration


class FarmerIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    gender: Literal["M", "F", "O"] | None = None
    age: int | None = Field(None, ge=14, le=110)
    phone: str | None = Field(None, pattern=r"^\+?\d{10,15}$")
    society: str | None = None
    consent: bool = False


class AdminLevel(BaseModel):
    level_name: str
    name: str


class LocationIn(BaseModel):
    region: str | None = None
    admin: list[AdminLevel] = Field(default_factory=list)


class FarmIn(BaseModel):
    crop: str = "arecanut"
    area_acres: float | None = Field(None, gt=0, le=2000)
    area_ha: float | None = Field(None, gt=0, le=1000)
    plants: int | None = Field(None, ge=0, le=500000)
    intercrops: list[str] = Field(default_factory=list)
    irrigation_sources: list[str] = Field(default_factory=list)
    soil_tested: bool = False
    insured: bool = False
    kcc: bool = False
    credit: bool = False
    pm_kisan: bool = False
    challenges: list[str] = Field(default_factory=list)
    sale_type: Literal["processed", "raw"] | None = None
    channel: str | None = None
    yield_qtl: float | None = Field(None, ge=0, le=100000)
    survey_status: Literal["draft", "submitted"] = "submitted"


class GpsIn(BaseModel):
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-90, le=90)
    accuracy_m: float | None = Field(None, ge=0)


class WalkPoint(GpsIn):
    t: float | None = None


class BoundaryIn(BaseModel):
    method: Literal["walked", "tapped"] = "walked"
    points: list[WalkPoint] = Field(min_length=1, max_length=5000)


class RegistrationIn(BaseModel):
    external_id: str | None = Field(None, max_length=40)
    farmer: FarmerIn
    location: LocationIn = Field(default_factory=LocationIn)
    farm: FarmIn = Field(default_factory=FarmIn)
    gps: GpsIn | None = None
    boundary: BoundaryIn | None = None


@router.get("/field/options")
def field_options(region: str | None = None, session: Session = Depends(get_session),
                  _: Principal = Depends(require("farms:read"))):
    return field.options(session, region)


@router.post("/field/registrations", status_code=201)
def register(body: RegistrationIn, session: Session = Depends(get_session),
             p: Principal = Depends(require("farms:write"))):
    """Create or update a farmer and farm from the field app, including a walked perimeter."""
    return field.register(session, p, body.model_dump())


@router.get("/field/registrations/{external_id}")
def get_registration(external_id: str, session: Session = Depends(get_session),
                     p: Principal = Depends(require("farms:read"))):
    """Load an existing record back into the field form (to edit or re-walk)."""
    farm = scope.check_farm(p, session.scalar(select(Farm).where(Farm.external_id == external_id)), external_id)
    farmer = session.get(Farmer, farm.farmer_id)
    from ...models import Society

    soc = session.get(Society, farmer.society_id) if farmer.society_id else None
    a = farm.attrs or {}
    return {
        "external_id": farm.external_id, "farm_id": farm.id,
        "farmer": {"name": farmer.name, "gender": farmer.gender, "age": farmer.age, "phone": farmer.phone,
                   "society": soc.name if soc else None, "consent": farmer.consent_status == "granted"},
        "location": {"region": farm.region_code,
                     "admin": [{"level_name": x["level_name"], "name": x["name"]} for x in farm.admin_path or []]},
        "farm": {"crop": farm.crop_code, "area_acres": round(farm.area_ha / 0.40468564224, 2) if farm.area_ha else None,
                 "plants": farm.plants, "intercrops": farm.intercrops,
                 "irrigation_sources": [s for s in (farm.irrigation_source or "").split(",") if s],
                 "soil_tested": a.get("soil_tested", False), "insured": a.get("insured", False),
                 "kcc": a.get("kcc", False), "credit": a.get("credit", False), "pm_kisan": a.get("pm_kisan", False),
                 "challenges": a.get("challenges", []),
                 "sale_type": {"P": "processed", "R": "raw"}.get(a.get("sale_type")),
                 "channel": a.get("channel"), "yield_qtl": a.get("yield_qtl"), "survey_status": farm.survey_status},
        "boundary_status": farm.boundary_status, "boundary_issues": farm.boundary_issues,
        "monitor_tier": farm.monitor_tier,
    }


# ---------------------------------------------------------------- console data


@router.get("/dashboard", dependencies=[Depends(require_screen("today"))])
def dashboard(programme: str | None = None, session: Session = Depends(get_session),
              _: Principal = Depends(require("farms:read"))):
    def grouped(*cols, where=()):
        return [dict(zip([c.key for c in cols] + ["n"], r, strict=True))
                for r in session.execute(select(*cols, func.count()).where(*where).group_by(*cols)
                                         .order_by(func.count().desc())).all()]
    alert_where = [Alert.status.in_(OPEN_ALERT_STATUSES)] + ([Alert.programme_code == programme] if programme else [])
    last_scene = session.scalar(select(func.max(Scene.acquired_at)).where(Scene.status == "processed"))
    runs = session.execute(select(RuleRun, RuleSet.programme_code, RuleSet.label)
                           .join(RuleSet, RuleSet.id == RuleRun.rule_set_id)
                           .order_by(RuleRun.id.desc()).limit(8)).all()
    return {
        "farms": session.scalar(select(func.count()).select_from(Farm)),
        "monitored": session.scalar(select(func.count()).where(Farm.monitoring_enabled)),
        "clear_image_20d": session.scalar(select(func.count()).where(
            Farm.last_clear_obs >= date.today() - timedelta(days=20))),
        "open_alerts": session.scalar(select(func.count()).where(*alert_where)),
        "alerts_by_rule": grouped(Alert.rule_code, Alert.title, where=alert_where),
        "alerts_by_priority": grouped(Alert.priority, where=alert_where),
        "alerts_by_status": grouped(Alert.status, where=alert_where),
        "by_tier": grouped(Farm.monitor_tier),
        "by_gps_quality": grouped(Farm.gps_quality),
        "by_boundary": grouped(Farm.boundary_status),
        "scenes": {"processed": session.scalar(select(func.count()).where(Scene.status == "processed")),
                   "total": session.scalar(select(func.count()).select_from(Scene)),
                   "last_processed_image": last_scene},
        "recent_runs": [{"id": r.id, "programme": pc, "rule_set": lbl, "as_of": r.as_of, "farms": r.farms_evaluated,
                         "new": sum(v.get("new", 0) for v in r.stats.values()), "finished_at": r.finished_at}
                        for r, pc, lbl in runs],
    }


@router.get("/map/farms", dependencies=[Depends(require_screen("today", "command", "coverage"))])
def map_farms(region: str | None = None, crop: str | None = None, monitored_only: bool = True,
              area: str | None = Query(None, description="Admin area name at any level"),
              session: Session = Depends(get_session), p: Principal = Depends(require("farms:read"))):
    """GeoJSON of farms for the console map: monitoring geometry, open alerts and the latest NDVI."""
    latest = (select(FarmIndexStat.farm_id, func.max(FarmIndexStat.obs_date).label("d"))
              .join(FarmObservation, FarmObservation.id == FarmIndexStat.observation_id)
              .where(FarmIndexStat.index_code == "NDVI", FarmObservation.usable)
              .group_by(FarmIndexStat.farm_id).subquery())
    ndvi = (select(FarmIndexStat.farm_id, func.avg(FarmIndexStat.mean).label("v"), latest.c.d)
            .join(latest, (latest.c.farm_id == FarmIndexStat.farm_id) & (latest.c.d == FarmIndexStat.obs_date))
            .where(FarmIndexStat.index_code == "NDVI").group_by(FarmIndexStat.farm_id, latest.c.d).subquery())
    alerts = (select(Alert.farm_id, func.count().label("n"), func.max(Alert.severity).label("sev"))
              .where(Alert.status.in_(OPEN_ALERT_STATUSES)).group_by(Alert.farm_id).subquery())
    q = (select(Farm.id, Farm.external_id, Farmer.name, Farm.monitor_tier, Farm.crop_code, Farm.region_code,
                Farm.boundary_status, func.ST_AsGeoJSON(func.coalesce(Farm.monitor_geom, Farm.gps), 6),
                alerts.c.n, alerts.c.sev, ndvi.c.v, ndvi.c.d)
         .join(Farmer, Farmer.id == Farm.farmer_id)
         .outerjoin(alerts, alerts.c.farm_id == Farm.id).outerjoin(ndvi, ndvi.c.farm_id == Farm.id)
         .where(func.coalesce(Farm.monitor_geom, Farm.gps).is_not(None)))
    if monitored_only:
        q = q.where(Farm.monitoring_enabled)
    if region:
        q = q.where(Farm.region_code == region)
    if crop:
        q = q.where(Farm.crop_code == crop)
    if area:
        q = q.where(Farm.admin_path.contains([{"name": area}]))
    if (clause := scope.farm_clause(p)) is not None:
        q = q.where(clause)
    import json

    feats = [{"type": "Feature", "geometry": json.loads(g),
              "properties": {"id": i, "external_id": e, "farmer": n, "tier": t, "crop": c, "region": r,
                             "boundary": b, "open_alerts": na or 0, "max_severity": sev,
                             "ndvi": round(v, 3) if v is not None else None, "ndvi_date": d}}
             for i, e, n, t, c, r, b, g, na, sev, v, d in session.execute(q)]
    return {"type": "FeatureCollection", "features": feats}


@router.get("/field-officers")
def field_officers(session: Session = Depends(get_session), _: Principal = Depends(require("alerts:write"))):
    return [{"id": u.id, "name": u.name or u.subject, "territory": u.territory}
            for u in session.scalars(select(AppUser).where(AppUser.active, AppUser.roles.any("field_officer"))
                                     .order_by(AppUser.name))]


@router.get("/farms-lookup")
def farms_lookup(q: str = Query(min_length=1), session: Session = Depends(get_session),
                 p: Principal = Depends(require("farms:read"))):
    stmt = (select(Farm.id, Farm.external_id, Farmer.name, Farm.monitor_tier)
            .join(Farmer, Farmer.id == Farm.farmer_id)
            .where((Farm.external_id.ilike(f"%{q}%")) | (Farmer.name.ilike(f"%{q}%"))))
    if (clause := scope.farm_clause(p)) is not None:
        stmt = stmt.where(clause)
    rows = session.execute(stmt.order_by(Farm.external_id).limit(20)).all()
    return [{"id": i, "external_id": e, "farmer": n, "tier": t} for i, e, n, t in rows]
