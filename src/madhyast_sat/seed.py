"""Seed data.

seed_config       generic: index definitions, crop library, schedules. Safe for any deployment.
seed_areca        the Madhyast arecanut programme: Shivamogga region, arecanut calendar, live rule pack.
import_survey     the Madhyast farmer-survey extract, mapped onto the generic farm model.
Any other country or crop: create regions/crops/calendars/programmes via the API and import farms as GeoJSON.

Survey data-quality handling:
- GPS points shared by many farms are survey-office locations, not farms -> gps_quality = shared_point.
- Walked boundaries in the extract are metre offsets around the GPS point; they are placed only when that point
  is trustworthy, and every boundary goes through the FR-GIS-04 check.
- Monitoring tier: polygon (valid boundary) > pin (trusted GPS + declared area) > none."""

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, registry
from .geo import ACRE_HA, check_boundary, offsets_to_lonlat
from .models import Crop, Farm, Farmer, IndexDefinition, Programme, Region, RuleSet, RuleSetRule, Schedule, Society
from .rules.defaults import (
    ARECA_PROGRAMME,
    ARECANUT_RULE_SET,
    ARECANUT_SHIVAMOGGA_CALENDAR,
    CROP_LIBRARY,
    INDEX_DEFINITIONS,
    SCHEDULES,
    SHIVAMOGGA_REGION,
)
from .rules.dsl import RuleSetDoc
from .rules.governance import to_stored

SHARED_POINT_THRESHOLD = 5


def seed_config(session: Session) -> dict:
    added = Counter()
    for d in INDEX_DEFINITIONS:
        if not session.get(IndexDefinition, d["code"]):
            session.add(IndexDefinition(**d))
            added["indices"] += 1
    for c in CROP_LIBRARY:
        if not session.get(Crop, c["code"]):
            registry.upsert_crop(session, None, c["code"], c)
            added["crops"] += 1
    for sch in SCHEDULES:
        if not session.get(Schedule, sch["name"]):
            session.add(Schedule(**sch))
            added["schedules"] += 1
    session.flush()
    return dict(added)


def seed_areca(session: Session, label: str = "v2026.2") -> dict:
    """Shivamogga region + arecanut calendar + programme with a live rule set (seeded as approved baseline)."""
    added = Counter()
    if not session.get(Region, SHIVAMOGGA_REGION["code"]):
        r = SHIVAMOGGA_REGION
        registry.upsert_region(session, None, r["code"], {**{k: v for k, v in r.items() if k != "bbox"},
                                                          "geometry": registry.geojson_region(r["bbox"])})
        added["regions"] += 1
    registry.upsert_calendar(session, None, "arecanut", SHIVAMOGGA_REGION["code"], ARECANUT_SHIVAMOGGA_CALENDAR)
    if not session.get(Programme, ARECA_PROGRAMME["code"]):
        session.add(Programme(**ARECA_PROGRAMME))
        session.flush()
        added["programmes"] += 1
    code = ARECA_PROGRAMME["code"]
    if not session.scalar(select(RuleSet.id).where(RuleSet.programme_code == code)):
        doc = RuleSetDoc.model_validate(ARECANUT_RULE_SET)
        rs = RuleSet(programme_code=code, label=label, status="live", engine=doc.engine.model_dump(),
                     description="Arecanut baseline rule set from the Satellite Intelligence design",
                     change_note="Seeded baseline; re-validate before the next monsoon",
                     activated_at=datetime.now(UTC))
        rs.rules = [RuleSetRule(code=r.code, definition=to_stored(r)) for r in doc.rules]
        session.add(rs)
        session.flush()
        audit.record(session, "rule_set.seed", "rule_set", rs.id,
                     after={"programme": code, "label": label, "rules": len(doc.rules)})
        added["rule_sets"] += 1
    return dict(added)


def import_survey(session: Session, path: Path) -> dict:
    raw = json.loads(path.read_text())
    rows = [dict(zip(raw["fields"], r, strict=True)) for r in raw["rows"]]
    polys: dict = raw.get("polys", {})
    point_counts = Counter((r["lat"], r["lon"]) for r in rows if r["lat"] is not None)
    caches: dict = {"admin": {}, "org": {}, "cell": {}}
    region = SHIVAMOGGA_REGION["code"]
    stats = Counter()

    for r in rows:
        org = None
        if r["society"]:
            org = caches["org"].get(r["society"]) or session.scalar(select(Society).where(Society.name == r["society"]))
            if org is None:
                org = Society(name=r["society"])
                session.add(org)
                session.flush()
            caches["org"][r["society"]] = org

        farmer = session.scalar(select(Farmer).where(Farmer.external_id == r["fid"]))
        if farmer is None:
            farmer = Farmer(external_id=r["fid"])
            session.add(farmer)
        farmer.name, farmer.gender, farmer.age = r["ini"], r["g"], r["age"]
        farmer.society_id = org.id if org else None
        session.flush()

        farm = session.scalar(select(Farm).where(Farm.external_id == r["fid"]))
        if farm is None:
            farm = Farm(external_id=r["fid"], farmer_id=farmer.id)
            session.add(farm)
        inter = [x.strip() for x in (r["intercrop"] or "").split(",") if x.strip()]
        farm.region_code, farm.crop_code = region, "arecanut"
        levels = [{"level_name": "district", "name": r["district"] or "Shivamogga"},
                  {"level_name": "taluk", "name": r["taluk"]}, {"level_name": "village", "name": r["village"]}]
        leaf, path_ = registry.resolve_admin(session, "IN", levels, caches["admin"])
        farm.admin_area_id, farm.admin_path = (leaf.id if leaf else None), path_
        farm.area_ha = float(r["acres"]) * ACRE_HA if r["acres"] else None
        farm.plants = r["plants"]
        farm.intercrops = inter
        farm.irrigation_source = r["irrigation"] or None
        farm.irrigated = bool(r["irrigation"])
        farm.survey_status = "submitted" if r["status"] == "S" else "draft"
        farm.attrs = {"soil_tested": bool(r["soil"]), "insured": bool(r["ins"]), "kcc": bool(r["kcc"]),
                      "challenges": [c for c in (r["chall"] or "").split(",") if c],
                      "sale_type": r["sale"], "channel": r["channel"], "yield_qtl": r["yieldQ"],
                      "credit": bool(r["credit"]), "pm_kisan": bool(r["pmkisan"])}

        lat, lon = r["lat"], r["lon"]
        if lat is None:
            farm.gps, farm.gps_quality = None, "missing"
        else:
            farm.gps = from_shape(Point(lon, lat), srid=4326)
            farm.gps_quality = "shared_point" if point_counts[(lat, lon)] > SHARED_POINT_THRESHOLD else "ok"
        stats[f"gps_{farm.gps_quality}"] += 1

        farm.boundary = farm.monitor_geom = None
        farm.boundary_issues, farm.boundary_area_ha = [], None
        farm.boundary_vertices = r["bVerts"] or 0
        if r["fid"] in polys:
            if farm.gps_quality == "ok":
                chk = check_boundary(offsets_to_lonlat(lon, lat, polys[r["fid"]]), farm.area_ha)
                farm.boundary_status, farm.boundary_issues = chk.status, chk.issues + chk.warnings
                farm.boundary_vertices, farm.boundary_area_ha = chk.vertices, chk.area_ha
                farm.boundary_source = "survey_offsets"
                if chk.polygon is not None:
                    farm.boundary = from_shape(chk.polygon, srid=4326)
            else:
                farm.boundary_status = "rejected"
                farm.boundary_issues = [f"boundary has no trustworthy GPS anchor (gps {farm.gps_quality}); re-walk"]
        elif farm.boundary_vertices:
            farm.boundary_status = "rejected"
            farm.boundary_issues = [
                f"{farm.boundary_vertices} vertices, need at least 6; re-walk the boundary"
                if farm.boundary_vertices < 6 else "boundary recorded but geometry missing from the extract; re-sync"
            ]
        else:
            farm.boundary_status = "missing"
        stats[f"boundary_{farm.boundary_status}"] += 1
        registry.finalise_monitoring(session, farm, Point(lon, lat) if lat is not None else None, caches)
        stats[f"tier_{farm.monitor_tier}"] += 1
        stats["farms"] += 1

    audit.record(session, "survey.import", "survey", raw.get("source", path.name), after=dict(stats))
    return dict(stats)
