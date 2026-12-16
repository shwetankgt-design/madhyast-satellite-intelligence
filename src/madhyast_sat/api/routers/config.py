"""Where and what to monitor: regions (any polygon on Earth), crops, crop calendars, programmes."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import geomaster, registry
from ...calendar import stages_on
from ...errors import Conflict, Invalid, NotFound
from ...ingest.pulls import create_pull
from ...models import Crop, CropCalendar, Farm, Programme, Region, RuleSet
from ...rules.templates import TEMPLATES
from ...security import Principal, get_session, require
from .. import schemas, serializers

router = APIRouter(tags=["configuration"])


def _region(session: Session, r: Region, with_geom: bool = False) -> dict:
    out = {"code": r.code, "name": r.name, "country": r.country, "timezone": r.timezone,
           "collections": r.collections, "max_cloud_pct": r.max_cloud_pct, "weather_provider": r.weather_provider,
           "admin_levels": r.admin_levels, "enabled": r.enabled,
           "farms": session.scalar(select(func.count()).where(Farm.region_code == r.code)),
           "monitored_farms": session.scalar(select(func.count()).where(Farm.region_code == r.code,
                                                                       Farm.monitoring_enabled))}
    if with_geom:
        out["geometry"] = serializers.geojson(session, r.geom)
    return out


@router.get("/regions")
def regions(session: Session = Depends(get_session), _: Principal = Depends(require("config:read"))):
    return [_region(session, r) for r in session.scalars(select(Region).order_by(Region.code))]


@router.get("/regions/{code}")
def get_region(code: str, session: Session = Depends(get_session), _: Principal = Depends(require("config:read"))):
    r = session.get(Region, code)
    if not r:
        raise NotFound(f"region {code} not found")
    return _region(session, r, with_geom=True)


@router.put("/regions/{code}")
def put_region(code: str, body: schemas.RegionBody, session: Session = Depends(get_session),
               p: Principal = Depends(require("config:write"))):
    new = session.get(Region, code) is None
    r = registry.upsert_region(session, p, code, body.model_dump(exclude_none=True))
    pulls, note = [], None
    if new:  # fetch recent images straight away so farms registered here get values without waiting
        end = date.today()
        for col in r.collections:
            try:
                pulls.append(create_pull(session, collection=col, region_code=r.code, start=end - timedelta(days=120),
                                         end=end, mode="range", trigger="manual", reason=f"new region {r.code}",
                                         actor_id=p.user_id, actor_label=p.label).id)
            except (Conflict, Invalid) as e:
                note = e.message
    return {**_region(session, r), "pull_ids": pulls, "pull_note": note}


@router.get("/crops")
def crops(session: Session = Depends(get_session), _: Principal = Depends(require("config:read"))):
    return [{"code": c.code, "name": c.name, "scientific_name": c.scientific_name, "crop_type": c.crop_type,
             "canopy_ndvi_min": c.canopy_ndvi_min, "description": c.description}
            for c in session.scalars(select(Crop).order_by(Crop.code))]


@router.put("/crops/{code}")
def put_crop(code: str, body: schemas.CropBody, session: Session = Depends(get_session),
             p: Principal = Depends(require("config:write"))):
    c = registry.upsert_crop(session, p, code, body.model_dump(exclude_unset=True))
    return {"code": c.code, "name": c.name, "crop_type": c.crop_type, "canopy_ndvi_min": c.canopy_ndvi_min}


@router.get("/crops/{code}/calendars")
def calendars(code: str, on: date | None = None, session: Session = Depends(get_session),
              _: Principal = Depends(require("config:read"))):
    day = on or date.today()
    return [{"crop": c.crop_code, "region": c.region_code, "stages": c.stages,
             "current_stages": stages_on(c.stages, day), "as_of": day}
            for c in session.scalars(select(CropCalendar).where(CropCalendar.crop_code == code))]


@router.put("/crops/{code}/calendars/{region}")
def put_calendar(code: str, region: str, body: schemas.CalendarBody, session: Session = Depends(get_session),
                 p: Principal = Depends(require("calendars:write"))):
    """region = a region code, or `default` for the crop's fallback calendar."""
    cal = registry.upsert_calendar(session, p, code, None if region == "default" else region,
                                   [s.model_dump() for s in body.stages])
    return {"crop": cal.crop_code, "region": cal.region_code, "stages": cal.stages}


@router.get("/programmes")
def programmes(session: Session = Depends(get_session), _: Principal = Depends(require("config:read"))):
    live = dict(session.execute(select(RuleSet.programme_code, RuleSet.label).where(RuleSet.status == "live")).all())
    return [{"code": p.code, "name": p.name, "description": p.description, "regions": p.regions, "crops": p.crops,
             "enabled": p.enabled, "live_rule_set": live.get(p.code)}
            for p in session.scalars(select(Programme).order_by(Programme.code))]


@router.post("/programmes", status_code=201)
def create_programme(body: schemas.ProgrammeBody, session: Session = Depends(get_session),
                     p: Principal = Depends(require("config:write"))):
    """Creates the programme and its first draft rule set from a template (or a clone of any rule set).
    The draft is evaluated only after review, two approvals and activation."""
    prog, draft = registry.create_programme(session, p, body.code, body.name, body.regions, body.crops,
                                            body.description, body.template, body.clone_from_rule_set)
    return {"programme": prog.code, "draft_rule_set": serializers.rule_set(draft, full=False)}


@router.patch("/programmes/{code}")
def patch_programme(code: str, body: schemas.ProgrammePatch, session: Session = Depends(get_session),
                    p: Principal = Depends(require("config:write"))):
    from ... import audit

    prog = session.get(Programme, code)
    if not prog:
        raise NotFound(f"programme {code} not found")
    before = {"regions": prog.regions, "crops": prog.crops, "enabled": prog.enabled}
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(prog, k, v)
    audit.record(session, "programme.update", "programme", code, actor_id=p.user_id, actor_label=p.label,
                 before=before, after={"regions": prog.regions, "crops": prog.crops, "enabled": prog.enabled})
    return {"code": prog.code, "regions": prog.regions, "crops": prog.crops, "enabled": prog.enabled}


@router.get("/templates")
def templates(_: Principal = Depends(require("config:read"))):
    return [{"code": k, "description": v["description"], "rules": [r["code"] for r in v["rule_set"]["rules"]]}
            for k, v in TEMPLATES.items()]


# ---------------------------------------------------------------- country & boundary master


@router.get("/geo/countries")
def geo_countries(session: Session = Depends(get_session), _: Principal = Depends(require("config:read"))):
    return geomaster.countries(session)


@router.get("/geo/areas")
def geo_areas(country: str, level: int, q: str = "", parent_id: int | None = None, limit: int = Query(30, le=100),
              session: Session = Depends(get_session), _: Principal = Depends(require("config:read"))):
    return geomaster.search(session, country.upper(), level, q, parent_id, limit)


@router.get("/geo/boundary")
def geo_boundary(ids: list[int] = Query(..., max_length=2000), session: Session = Depends(get_session),
                 _: Principal = Depends(require("config:read"))):
    return geomaster.boundary(session, ids)
