"""Configuration and farm registry: regions, crops, crop calendars, programmes, admin areas, and generic farm
import from GeoJSON. Nothing here knows about a particular country or crop."""

import json
import re
from dataclasses import dataclass, field
from zoneinfo import available_timezones

from geoalchemy2.shape import from_shape
from shapely.geometry import MultiPolygon, Point, Polygon, shape
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import audit
from .calendar import validate_stages
from .config import get_settings
from .errors import Conflict, Invalid, NotFound
from .geo import ACRE_HA, check_boundary, pin_footprint, weather_cell
from .ingest.collections import PROFILES
from .models import (
    AdminArea,
    Crop,
    CropCalendar,
    Farm,
    Farmer,
    Programme,
    Region,
    Society,
    WeatherCell,
)
from .security import Principal

CODE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
MAX_REGION_KM2 = 4_000_000  # about the size of India: a guard against a mistyped world-sized polygon
MAX_REGION_SPAN_DEG = 30


def _actor(p: Principal | None) -> dict:
    return {"actor_id": p.user_id if p else None, "actor_label": p.label if p else "system"}


def _check_code(code: str) -> None:
    if not CODE.match(code):
        raise Invalid("code must be 2-40 chars: lowercase letters, digits, '-' or '_'")


# ---------------------------------------------------------------- regions


def upsert_region(session: Session, actor: Principal | None, code: str, data: dict) -> Region:
    _check_code(code)
    geom = shape(data["geometry"]) if "geometry" in data else None
    if geom is not None:
        if isinstance(geom, Polygon):
            geom = MultiPolygon([geom])
        if not isinstance(geom, MultiPolygon) or not geom.is_valid or geom.is_empty:
            raise Invalid("geometry must be a valid Polygon or MultiPolygon in lon/lat (EPSG:4326)")
        x0, y0, x1, y1 = geom.bounds
        if x1 - x0 > MAX_REGION_SPAN_DEG or y1 - y0 > MAX_REGION_SPAN_DEG:
            raise Invalid(f"region spans {x1 - x0:.0f} x {y1 - y0:.0f} degrees; split it "
                          f"(limit {MAX_REGION_SPAN_DEG} degrees; regions crossing the date line must be split too)")
        km2 = session.scalar(select(func.ST_Area(func.ST_GeogFromText(geom.wkt)))) / 1e6
        if km2 > MAX_REGION_KM2:
            raise Invalid(f"region is {km2:,.0f} km2; split it (limit {MAX_REGION_KM2:,} km2)")
    tz = data.get("timezone")
    if tz and tz not in available_timezones():
        raise Invalid(f"unknown timezone {tz}")
    bad = set(data.get("collections") or []) - set(PROFILES)
    if bad:
        raise Invalid(f"unknown collections {sorted(bad)}; available {sorted(PROFILES)}")
    country = data.get("country")
    if country and not re.fullmatch(r"[A-Z]{2}", country):
        raise Invalid("country must be an ISO 3166-1 alpha-2 code, e.g. IN, BR, KE")

    r = session.get(Region, code)
    before = None
    if r is None:
        if geom is None or not country or not data.get("name"):
            raise Invalid("a new region needs name, country and geometry")
        r = Region(code=code)
        session.add(r)
    else:
        before = {"name": r.name, "enabled": r.enabled, "collections": r.collections}
    for k in ("name", "country", "timezone", "collections", "max_cloud_pct", "weather_provider", "admin_levels",
              "enabled"):
        if k in data and data[k] is not None:
            setattr(r, k, data[k])
    if geom is not None:
        r.geom = from_shape(geom, srid=4326)
    session.flush()
    audit.record(session, "region.upsert", "region", code, before=before,
                 after={k: v for k, v in data.items() if k != "geometry"}, **_actor(actor))
    return r


def region_for_point(session: Session, lon: float, lat: float) -> str | None:
    return session.scalar(
        select(Region.code).where(Region.enabled, func.ST_Contains(Region.geom, func.ST_SetSRID(
            func.ST_MakePoint(lon, lat), 4326))).order_by(func.ST_Area(Region.geom)).limit(1))


# ---------------------------------------------------------------- crops & calendars


def upsert_crop(session: Session, actor: Principal | None, code: str, data: dict) -> Crop:
    _check_code(code)
    if data.get("crop_type") and data["crop_type"] not in ("annual", "perennial", "biennial"):
        raise Invalid("crop_type must be annual, perennial or biennial")
    c = session.get(Crop, code)
    if c is None:
        if not data.get("name"):
            raise Invalid("a new crop needs a name")
        c = Crop(code=code)
        session.add(c)
    for k in ("name", "scientific_name", "crop_type", "canopy_ndvi_min", "description"):
        if k in data:
            setattr(c, k, data[k])
    session.flush()
    audit.record(session, "crop.upsert", "crop", code, after=data, **_actor(actor))
    return c


def upsert_calendar(session: Session, actor: Principal | None, crop_code: str, region_code: str | None,
                    stages: list[dict]) -> CropCalendar:
    if not session.get(Crop, crop_code):
        raise NotFound(f"crop {crop_code} not found")
    if region_code and not session.get(Region, region_code):
        raise NotFound(f"region {region_code} not found")
    errors = validate_stages(stages)
    if errors:
        raise Invalid("crop calendar is invalid", details=errors)
    cal = session.scalar(select(CropCalendar).where(CropCalendar.crop_code == crop_code,
                                                    CropCalendar.region_code.is_(None) if region_code is None
                                                    else CropCalendar.region_code == region_code))
    before = cal.stages if cal else None
    if cal is None:
        cal = CropCalendar(crop_code=crop_code, region_code=region_code)
        session.add(cal)
    cal.stages = stages
    session.flush()
    audit.record(session, "crop_calendar.upsert", "crop_calendar", f"{crop_code}:{region_code or '*'}",
                 before={"stages": before} if before else None, after={"stages": stages}, **_actor(actor))
    return cal


# ---------------------------------------------------------------- programmes


def create_programme(session: Session, actor: Principal, code: str, name: str, regions: list[str],
                     crops: list[str], description: str = "", template: str | None = "generic",
                     clone_from_set: int | None = None):
    """New programme plus its first draft rule set (from a template or a clone). The draft still needs review
    and two approvals before anything is evaluated."""
    from .rules import governance

    _check_code(code)
    if session.get(Programme, code):
        raise Conflict(f"programme {code} already exists")
    unknown = [r for r in regions if not session.get(Region, r)] + [c for c in crops if not session.get(Crop, c)]
    if unknown:
        raise Invalid(f"unknown regions or crops: {unknown}")
    p = Programme(code=code, name=name, description=description, regions=regions, crops=crops)
    session.add(p)
    session.flush()
    audit.record(session, "programme.create", "programme", code,
                 after={"regions": regions, "crops": crops, "template": template}, **_actor(actor))
    draft = governance.create_draft(session, actor, code, "v1", clone_from_set,
                                    f"Initial rule set for {name}", None if clone_from_set else template)
    return p, draft


# ---------------------------------------------------------------- admin areas


def resolve_admin(session: Session, country: str, levels: list[dict], cache: dict | None = None):
    """levels: [{"level_name": "district", "name": "Shivamogga"}, ...] top-down. Creates missing areas.
    Returns (leaf AdminArea or None, admin_path list)."""
    parent, path = None, []
    for i, lv in enumerate(levels, start=1):
        name, level_name = (lv.get("name") or "").strip(), (lv.get("level_name") or f"admin{i}").strip()
        if not name:
            break
        key = (country, i, name, parent.id if parent else None)
        area = cache.get(key) if cache is not None else None
        if area is None:
            area = session.scalar(select(AdminArea).where(
                AdminArea.country == country, AdminArea.level == i, AdminArea.name == name,
                AdminArea.parent_id.is_(None) if parent is None else AdminArea.parent_id == parent.id))
            if area is None:
                area = AdminArea(country=country, level=i, level_name=level_name, name=name,
                                 parent_id=parent.id if parent else None)
                session.add(area)
                session.flush()
            if cache is not None:
                cache[key] = area
        path.append({"level": i, "level_name": area.level_name, "name": area.name})
        parent = area
    return parent, path


# ---------------------------------------------------------------- farms


@dataclass
class FarmImportResult:
    created: int = 0
    updated: int = 0
    rejected: list[dict] = field(default_factory=list)
    boundary_rejected: int = 0
    by_tier: dict = field(default_factory=dict)


def upsert_farm_feature(session: Session, feature: dict, caches: dict, result: FarmImportResult) -> Farm | None:
    """One GeoJSON Feature -> farm. Polygon = walked boundary (FR-GIS-04 checked); Point = GPS pin.
    properties: external_id*, farmer_name, crop*, region (auto-detected if missing), country, admin [levels],
    area_ha | area_acres, plants, intercrops, irrigated, irrigation_source, organisation, attrs {custom}."""
    props = feature.get("properties") or {}
    ext = str(props.get("external_id") or "").strip()
    if not ext:
        result.rejected.append({"feature": props, "error": "external_id is required"})
        return None
    try:
        geom = shape(feature["geometry"]) if feature.get("geometry") else None
    except Exception:  # malformed geometry is a data error, reported per feature
        result.rejected.append({"external_id": ext, "error": "invalid geometry"})
        return None
    crop = props.get("crop")
    if not crop or not session.get(Crop, crop):
        result.rejected.append({"external_id": ext, "error": f"unknown crop '{crop}'"})
        return None
    anchor = geom.representative_point() if geom is not None else None
    region = props.get("region") or (region_for_point(session, anchor.x, anchor.y) if anchor else None)
    if region and not session.get(Region, region):
        result.rejected.append({"external_id": ext, "error": f"unknown region '{region}'"})
        return None
    country = props.get("country") or (session.get(Region, region).country if region else None)

    farmer = session.scalar(select(Farmer).where(Farmer.external_id == ext))
    if farmer is None:
        farmer = Farmer(external_id=ext, name=props.get("farmer_name") or ext)
        session.add(farmer)
    elif props.get("farmer_name"):
        farmer.name = props["farmer_name"]
    if props.get("organisation"):
        org = caches["org"].get(props["organisation"]) or session.scalar(
            select(Society).where(Society.name == props["organisation"]))
        if org is None:
            org = Society(name=props["organisation"])
            session.add(org)
            session.flush()
        caches["org"][props["organisation"]] = org
        farmer.society_id = org.id
    session.flush()

    farm = session.scalar(select(Farm).where(Farm.external_id == ext))
    if farm is None:
        farm = Farm(external_id=ext, farmer_id=farmer.id)
        session.add(farm)
        result.created += 1
    else:
        result.updated += 1
    area = props.get("area_ha")
    if area is None and props.get("area_acres") is not None:
        area = float(props["area_acres"]) * ACRE_HA
    farm.region_code, farm.crop_code = region, crop
    farm.area_ha = float(area) if area is not None else farm.area_ha
    farm.plants = props.get("plants", farm.plants)
    farm.intercrops = props.get("intercrops") or farm.intercrops or []
    farm.irrigated = bool(props.get("irrigated", farm.irrigated))
    farm.irrigation_source = props.get("irrigation_source", farm.irrigation_source)
    farm.attrs = {**(farm.attrs or {}), **(props.get("attrs") or {})}
    if country and props.get("admin"):
        leaf, path = resolve_admin(session, country, props["admin"], caches["admin"])
        farm.admin_area_id, farm.admin_path = (leaf.id if leaf else None), path

    farm.boundary = farm.monitor_geom = None
    farm.boundary_issues, farm.boundary_area_ha = [], None
    if isinstance(geom, Polygon):
        chk = check_boundary(list(geom.exterior.coords), farm.area_ha)
        farm.boundary_status, farm.boundary_issues = chk.status, chk.issues + chk.warnings
        farm.boundary_vertices, farm.boundary_area_ha = chk.vertices, chk.area_ha
        farm.boundary_source = props.get("boundary_source", "walked")
        if chk.polygon is not None:
            farm.boundary = from_shape(chk.polygon, srid=4326)
        else:
            result.boundary_rejected += 1
        farm.gps, farm.gps_quality = from_shape(anchor, srid=4326), "ok"
    elif isinstance(geom, Point):
        farm.gps, farm.gps_quality = from_shape(geom, srid=4326), props.get("gps_quality", "ok")
        farm.boundary_status = "missing"
    finalise_monitoring(session, farm, anchor, caches)
    result.by_tier[farm.monitor_tier] = result.by_tier.get(farm.monitor_tier, 0) + 1
    return farm


def finalise_monitoring(session: Session, farm: Farm, anchor: Point | None, caches: dict | None = None) -> None:
    """Pick the monitoring geometry (boundary > trusted pin > none) and the weather cell."""
    from geoalchemy2.shape import to_shape

    s = get_settings()
    if farm.boundary is not None:
        farm.monitor_geom, farm.monitor_tier = farm.boundary, "polygon"
    elif farm.gps is not None and farm.gps_quality == "ok":
        p = to_shape(farm.gps)
        farm.monitor_geom = from_shape(pin_footprint(p.x, p.y, farm.area_ha), srid=4326)
        farm.monitor_tier = "pin"
    else:
        farm.monitor_tier = "none"
    farm.monitoring_enabled = farm.monitor_tier != "none" and farm.region_code is not None
    if farm.monitoring_enabled and anchor is not None:
        cid, clat, clon = weather_cell(anchor.x, anchor.y, s.weather_cell_deg)
        cache = caches.setdefault("cell", {}) if caches is not None else {}
        if cid not in cache and not session.get(WeatherCell, cid):
            session.add(WeatherCell(id=cid, lat=clat, lon=clon, provider=s.weather_provider))
            session.flush()
        cache[cid] = True
        farm.weather_cell_id = cid


def import_geojson(session: Session, actor: Principal | None, collection: dict) -> FarmImportResult:
    if collection.get("type") != "FeatureCollection":
        raise Invalid("expected a GeoJSON FeatureCollection")
    features = collection.get("features") or []
    if len(features) > 20000:
        raise Invalid("at most 20,000 features per import; split the file")
    result = FarmImportResult()
    caches: dict = {"admin": {}, "org": {}, "cell": {}}
    for f in features:
        upsert_farm_feature(session, f, caches, result)
    audit.record(session, "farms.import", "farm", "geojson",
                 after={"created": result.created, "updated": result.updated, "rejected": len(result.rejected),
                        "boundary_rejected": result.boundary_rejected, "by_tier": result.by_tier},
                 **_actor(actor))
    return result


def geojson_region(bbox: tuple[float, float, float, float]) -> dict:
    x0, y0, x1, y1 = bbox
    return json.loads(json.dumps({"type": "Polygon",
                                  "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}))
