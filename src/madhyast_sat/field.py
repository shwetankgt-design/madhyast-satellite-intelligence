"""Field registration (the LRP mobile flow): farmer + farm details + GPS + walked perimeter, in one call.
Field names follow the Madhyast farmer survey so records line up with the existing extract."""

import secrets
from datetime import UTC, datetime
from statistics import median

from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, registry, scope
from .errors import Forbidden, Invalid
from .geo import ACRE_HA, check_boundary, to_local
from .models import AdminArea, Crop, Farm, Farmer, Region, Society
from .security import Principal

MAX_POINT_ACCURACY_M = 25.0  # GPS fixes worse than this are dropped from a walk
MIN_POINT_SPACING_M = 2.0  # drop points closer than this to the previous kept point (standing still)
MAX_PIN_ACCURACY_M = 30.0  # a farm GPS pin worse than this is not trusted for monitoring

IRRIGATION = ["Borewell", "Well", "River", "Canal", "Pond", "Rainfed"]
INTERCROPS = ["Pepper", "Coffee", "Banana", "Cocoa", "Coconut", "Cardamom", "Nutmeg", "Pineapple", "Ginger",
              "Cinnamon", "Rubber", "Avocado"]
CHALLENGES = ["Pest & disease", "Labour Shortage", "Irrigation", "Input Availability",
              "Availability of Farm Machinery", "Other"]
CHANNELS = ["Local Trader", "FPC/FPO", "Cooperative Society", "APMC", "Commission Agent", "Any Other"]


def clean_walk(points: list[dict]) -> tuple[list[tuple[float, float]], dict]:
    """Drop inaccurate fixes and stationary jitter. Returns (lon, lat) list and walk statistics."""
    if not points:
        return [], {"points_raw": 0, "points_kept": 0}
    fwd, _ = to_local(points[0]["lon"], points[0]["lat"])
    kept, last = [], None
    accs = []
    for p in points:
        acc = p.get("accuracy_m")
        if acc is not None and acc > MAX_POINT_ACCURACY_M:
            continue
        xy = fwd(p["lon"], p["lat"])
        if last is not None and ((xy[0] - last[0]) ** 2 + (xy[1] - last[1]) ** 2) ** 0.5 < MIN_POINT_SPACING_M:
            continue
        kept.append((p["lon"], p["lat"]))
        last = xy
        if acc is not None:
            accs.append(acc)
    return kept, {"points_raw": len(points), "points_kept": len(kept),
                  "median_accuracy_m": round(median(accs), 1) if accs else None}


def options(session: Session, region_code: str | None) -> dict:
    """Dropdown content for the field form, from the database plus the survey's standard lists."""
    region = session.get(Region, region_code) if region_code else session.scalar(select(Region).limit(1))
    tree: dict = {}
    if region:
        areas = session.scalars(select(AdminArea).where(AdminArea.country == region.country)).all()
        by_id = {a.id: a for a in areas}
        for a in areas:
            chain, cur = [], a
            while cur:
                chain.insert(0, cur.name)
                cur = by_id.get(cur.parent_id)
            node = tree
            for name in chain:
                node = node.setdefault(name, {})
    return {
        "regions": [{"code": r.code, "name": r.name, "admin_levels": r.admin_levels}
                    for r in session.scalars(select(Region).where(Region.enabled))],
        "region": region.code if region else None,
        "admin_levels": region.admin_levels if region else [],
        "admin_tree": tree,
        "crops": [{"code": c.code, "name": c.name} for c in session.scalars(select(Crop).order_by(Crop.name))],
        "societies": list(session.scalars(select(Society.name).order_by(Society.name))),
        "irrigation_sources": IRRIGATION, "intercrops": INTERCROPS, "challenges": CHALLENGES, "channels": CHANNELS,
        "limits": {"max_point_accuracy_m": MAX_POINT_ACCURACY_M, "min_point_spacing_m": MIN_POINT_SPACING_M,
                   "max_pin_accuracy_m": MAX_PIN_ACCURACY_M},
    }


def register(session: Session, actor: Principal, body: dict) -> dict:
    fm, loc, frm = body["farmer"], body.get("location") or {}, body.get("farm") or {}
    gps, walk = body.get("gps"), body.get("boundary")
    crop = frm.get("crop") or "arecanut"
    if not session.get(Crop, crop):
        raise Invalid(f"unknown crop '{crop}'")

    pts, walk_stats = clean_walk((walk or {}).get("points") or [])
    anchor = Point(gps["lon"], gps["lat"]) if gps else (Point(pts[0]) if pts else None)
    region_code = loc.get("region") or (registry.region_for_point(session, anchor.x, anchor.y) if anchor else None)
    region = session.get(Region, region_code) if region_code else None
    if region_code and region is None:
        raise Invalid(f"unknown region '{region_code}'")

    ext = (body.get("external_id") or "").strip() or \
        f"MDY-{datetime.now(UTC):%Y%m%d}-{secrets.token_hex(3).upper()}"
    existing = session.scalar(select(Farm).where(Farm.external_id == ext))
    if existing is not None:
        scope.check_farm(actor, existing, ext)  # an LRP edits only farms in their own territory
    farmer = session.scalar(select(Farmer).where(Farmer.external_id == ext))
    created = farmer is None
    if created:
        farmer = Farmer(external_id=ext)
        session.add(farmer)
    farmer.name, farmer.gender, farmer.age = fm["name"].strip(), fm.get("gender"), fm.get("age")
    farmer.phone = fm.get("phone") or farmer.phone
    if fm.get("consent"):
        farmer.consent_status, farmer.consent_at = "granted", datetime.now(UTC)
    if fm.get("society"):
        soc = session.scalar(select(Society).where(Society.name == fm["society"]))
        if soc is None:
            soc = Society(name=fm["society"])
            session.add(soc)
            session.flush()
        farmer.society_id = soc.id
    session.flush()

    farm = session.scalar(select(Farm).where(Farm.external_id == ext))
    if farm is None:
        farm = Farm(external_id=ext, farmer_id=farmer.id)
        session.add(farm)
    farm.region_code, farm.crop_code = region_code, crop
    area_ha = frm.get("area_ha")
    if area_ha is None and frm.get("area_acres") is not None:
        area_ha = float(frm["area_acres"]) * ACRE_HA
    farm.area_ha = area_ha
    farm.plants = frm.get("plants")
    farm.intercrops = frm.get("intercrops") or []
    sources = frm.get("irrigation_sources") or []
    farm.irrigation_source = ",".join(sources) or None
    farm.irrigated = bool([s for s in sources if s != "Rainfed"])
    farm.survey_status = "submitted" if frm.get("survey_status", "submitted") == "submitted" else "draft"
    farm.attrs = {**(farm.attrs or {}), "soil_tested": bool(frm.get("soil_tested")),
                  "insured": bool(frm.get("insured")), "kcc": bool(frm.get("kcc")),
                  "challenges": frm.get("challenges") or [],
                  "sale_type": {"processed": "P", "raw": "R"}.get(frm.get("sale_type"), frm.get("sale_type")),
                  "channel": frm.get("channel"), "yield_qtl": frm.get("yield_qtl"),
                  "credit": bool(frm.get("credit")), "pm_kisan": bool(frm.get("pm_kisan")),
                  "recorded_by": actor.label, "recorded_at": datetime.now(UTC).isoformat()}
    levels = loc.get("admin") or []
    if levels and region:
        leaf, path = registry.resolve_admin(session, region.country, levels)
        farm.admin_area_id, farm.admin_path = (leaf.id if leaf else None), path
    if not scope.farm_in_scope(actor, farm):
        raise Forbidden("this location is outside your territory; ask the coordinator to register it")

    if gps:
        farm.gps = from_shape(Point(gps["lon"], gps["lat"]), srid=4326)
        acc = gps.get("accuracy_m")
        farm.gps_quality = "ok" if acc is None or acc <= MAX_PIN_ACCURACY_M else "low_accuracy"

    chk = None
    kept_previous = False
    if walk is not None:
        chk = check_boundary(pts, farm.area_ha)
        issues = chk.issues + chk.warnings
        if walk_stats["points_raw"] and walk_stats["points_kept"] < walk_stats["points_raw"]:
            issues = issues + [f"{walk_stats['points_raw'] - walk_stats['points_kept']} GPS fixes dropped "
                               f"(poor accuracy or standing still)"]
        method = walk.get("method", "walked")
        walk_record = {**walk_stats, "method": method, "status": chk.status, "issues": issues,
                       "at": datetime.now(UTC).isoformat()}
        if chk.polygon is None and farm.boundary is not None and farm.boundary_status == "valid":
            # A bad re-walk never replaces a good boundary: keep it and record the failed attempt.
            kept_previous = True
            farm.attrs = {**farm.attrs, "last_failed_walk": walk_record}
        else:
            farm.boundary_vertices, farm.boundary_issues = chk.vertices, issues
            farm.boundary_status, farm.boundary_area_ha = chk.status, chk.area_ha
            farm.boundary_source = method
            farm.boundary = from_shape(chk.polygon, srid=4326) if chk.polygon is not None else None
            farm.attrs = {**farm.attrs, "boundary_walk": walk_record}
    registry.finalise_monitoring(session, farm, anchor)
    session.flush()
    if farm.monitoring_enabled:  # fetch this farm's history from images already processed
        from .jobs.queue import enqueue

        enqueue(session, "backfill_farm", {"farm_id": farm.id}, dedupe_key=f"backfill_farm:{farm.id}", priority=5)
    audit.record(session, "field.register" if created else "field.update", "farm", farm.id,
                 actor_id=actor.user_id, actor_label=actor.label,
                 after={"external_id": ext, "tier": farm.monitor_tier, "boundary": farm.boundary_status})
    return {
        "farm_id": farm.id, "external_id": ext, "created": created, "region": region_code,
        "monitor_tier": farm.monitor_tier, "monitoring_enabled": farm.monitoring_enabled,
        "gps_quality": farm.gps_quality,
        "boundary": None if chk is None else {
            "status": chk.status, "issues": chk.issues, "warnings": chk.warnings, "vertices": chk.vertices,
            "area_ha": chk.area_ha, "area_acres": chk.area_acres, "kept_previous_boundary": kept_previous,
            **walk_stats},
    }
