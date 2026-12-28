from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ... import registry, scope, workflow
from ...models import Farm, Farmer, FarmIndexStat, FarmObservation, WeatherDaily
from ...security import Principal, get_session, require, require_any
from .. import schemas, serializers

router = APIRouter(prefix="/farms", tags=["farms"])


@router.get("")
def list_farms(
    region: str | None = None, crop: str | None = None,
    area: str | None = Query(None, description="Admin area name at any level, e.g. a taluk or county"),
    tier: str | None = None, monitored: bool | None = None, q: str | None = None,
    limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
    session: Session = Depends(get_session), p: Principal = Depends(require("farms:read")),
):
    stmt = select(Farm).join(Farmer)
    if (clause := scope.farm_clause(p)) is not None:
        stmt = stmt.where(clause)
    if region:
        stmt = stmt.where(Farm.region_code == region)
    if crop:
        stmt = stmt.where(Farm.crop_code == crop)
    if area:
        stmt = stmt.where(Farm.admin_path.contains([{"name": area}]))
    if tier:
        stmt = stmt.where(Farm.monitor_tier == tier)
    if monitored is not None:
        stmt = stmt.where(Farm.monitoring_enabled == monitored)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Farm.external_id.ilike(like), Farmer.name.ilike(like)))
    total = session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = session.scalars(
        stmt.options(selectinload(Farm.farmer))
        .order_by(Farm.id).limit(limit).offset(offset)
    ).all()
    return {"total": total, "items": [serializers.farm_summary(f) for f in rows]}


@router.get("/readiness")
def readiness(region: str | None = None, crop: str | None = None, session: Session = Depends(get_session),
              p: Principal = Depends(require("farms:read"))):
    """How many registered farms can actually be monitored, and what blocks the rest."""
    conds = [c for c in (Farm.region_code == region if region else None,
                         Farm.crop_code == crop if crop else None, scope.farm_clause(p)) if c is not None]

    def counts(col):
        return dict(session.execute(select(col, func.count()).where(*conds).group_by(col)).all())
    return {
        "farms": session.scalar(select(func.count()).select_from(Farm).where(*conds)),
        "by_region": counts(Farm.region_code),
        "by_crop": counts(Farm.crop_code),
        "monitoring_enabled": session.scalar(select(func.count()).where(Farm.monitoring_enabled, *conds)),
        "by_tier": counts(Farm.monitor_tier),
        "by_gps_quality": counts(Farm.gps_quality),
        "by_boundary_status": counts(Farm.boundary_status),
        "with_clear_image_last_20_days": session.scalar(
            select(func.count()).where(Farm.last_clear_obs >= date.today() - timedelta(days=20), *conds)),
    }


def _farm(session: Session, farm_id: int, p: Principal) -> Farm:
    return scope.check_farm(p, session.get(Farm, farm_id), farm_id)


@router.get("/{farm_id}")
def get_farm(farm_id: int, session: Session = Depends(get_session),
             p: Principal = Depends(require_any("farms:read", "plot"))):
    return serializers.farm_detail(session, _farm(session, farm_id, p))


@router.get("/{farm_id}/timeseries")
def timeseries(
    farm_id: int, index: list[str] = Query(["NDVI"]), start: date | None = None, end: date | None = None,
    include_unusable: bool = False,
    session: Session = Depends(get_session), p: Principal = Depends(require("farms:read")),
):
    f = _farm(session, farm_id, p)
    end = end or date.today()
    start = start or end - timedelta(days=365)
    q = (select(FarmIndexStat, FarmObservation)
         .join(FarmObservation, FarmObservation.id == FarmIndexStat.observation_id)
         .where(FarmIndexStat.farm_id == f.id, FarmIndexStat.index_code.in_(index),
                FarmIndexStat.obs_date.between(start, end))
         .order_by(FarmIndexStat.obs_date))
    if not include_unusable:
        q = q.where(FarmObservation.usable)
    series: dict[str, list] = {i: [] for i in index}
    for s, o in session.execute(q):
        series[s.index_code].append({"date": s.obs_date, "mean": s.mean, "p10": s.p10, "p90": s.p90, "sd": s.sd,
                                     "valid_fraction": o.valid_fraction, "scene_id": o.scene_id})
    weather = []
    if f.weather_cell_id:
        weather = [{"date": w.day, "rain_mm": w.rain_mm, "rh_mean": w.rh_mean, "t_max": w.t_max, "t_min": w.t_min}
                   for w in session.scalars(select(WeatherDaily).where(
                       WeatherDaily.cell_id == f.weather_cell_id, WeatherDaily.day.between(start, end))
                       .order_by(WeatherDaily.day))]
    return {"farm_id": f.id, "start": start, "end": end, "series": series, "weather": weather}


@router.post("/import", status_code=201)
def import_farms(collection: dict, session: Session = Depends(get_session),
                 p: Principal = Depends(require("farms:import"))):
    """Bulk create/update farms from a GeoJSON FeatureCollection (any country, any crop).
    Polygon = walked boundary (FR-GIS-04 checked), Point = GPS pin. Region is detected from the location when
    `region` is not given. See docs/RULE_ENGINE.md for the property list."""
    r = registry.import_geojson(session, p, collection)
    return {"created": r.created, "updated": r.updated, "boundary_rejected": r.boundary_rejected,
            "by_tier": r.by_tier, "rejected": r.rejected[:200], "rejected_count": len(r.rejected)}


@router.put("/{farm_id}/boundary")
def put_boundary(farm_id: int, body: schemas.BoundaryBody, session: Session = Depends(get_session),
                 p: Principal = Depends(require("boundaries:write"))):
    _farm(session, farm_id, p)
    farm, chk = workflow.update_boundary(session, p, farm_id, body.coordinates, body.source)
    return {"status": chk.status, "issues": chk.issues, "warnings": chk.warnings, "vertices": chk.vertices,
            "area_ha": chk.area_ha, "monitor_tier": farm.monitor_tier, "region": farm.region_code}


@router.post("/{farm_id}/scouting", status_code=201)
def scouting(farm_id: int, body: schemas.ScoutingBody, session: Session = Depends(get_session),
             p: Principal = Depends(require("validations:write"))):
    _farm(session, farm_id, p)
    r = workflow.add_scouting(session, p, farm_id, body.rule_code, body.observed_at, body.notes)
    return {"id": r.id}
