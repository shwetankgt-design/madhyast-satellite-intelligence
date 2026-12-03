"""Geometry rules, valid anywhere on Earth. Distances and areas are computed in the local UTM zone of each shape
(picked from its longitude and hemisphere), so a farm in Karnataka, Kenya or Brazil is measured equally well.
Boundary acceptance follows FR-GIS-04: at least 6 vertices, closed, not self-crossing."""

import math
from dataclasses import dataclass, field
from functools import lru_cache

from pyproj import Transformer
from shapely.geometry import Point, Polygon
from shapely.ops import transform
from shapely.validation import make_valid

HA_M2 = 10_000.0
ACRE_HA = 0.40468564224

MIN_VERTICES = 6
# A walked GPS track rarely ends exactly where it began. Close the gap when it is small in absolute terms and
# relative to the walk; anything larger means the walk was abandoned and must be redone.
AUTO_CLOSE_GAP_M = 25.0
AUTO_CLOSE_MAX_SHARE = 0.10
SELF_CROSS_KEEP_SHARE = 0.95
MIN_FARM_HA = 0.008


def utm_epsg(lon: float, lat: float) -> int:
    zone = min(int((lon + 180) // 6) + 1, 60)
    return (32600 if lat >= 0 else 32700) + zone


@lru_cache(maxsize=128)
def _transformers(epsg: int):
    fwd = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True).transform
    inv = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True).transform
    return fwd, inv


def to_local(lon: float, lat: float):
    """(forward, inverse) transforms between WGS84 and the UTM zone containing this point."""
    return _transformers(utm_epsg(lon, lat))


@dataclass
class BoundaryCheck:
    status: str  # valid | rejected
    polygon: Polygon | None
    vertices: int
    area_ha: float | None
    issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def area_acres(self) -> float | None:
        return self.area_ha / ACRE_HA if self.area_ha is not None else None


def area_ha(poly_wgs: Polygon) -> float:
    c = poly_wgs.centroid
    fwd, _ = to_local(c.x, c.y)
    return transform(fwd, poly_wgs).area / HA_M2


def check_boundary(coords: list[tuple[float, float]], declared_ha: float | None = None) -> BoundaryCheck:
    """coords are (lon, lat). Returns the polygon only when it passes."""
    issues: list[str] = []
    warnings: list[str] = []
    pts = [(float(x), float(y)) for x, y in coords]
    if not pts:
        return BoundaryCheck("rejected", None, 0, None, ["no coordinates"])
    fwd, _ = to_local(*pts[0])
    if len(pts) >= 2 and pts[0] != pts[-1]:
        local = [fwd(*p) for p in pts]
        gap = Point(local[0]).distance(Point(local[-1]))
        walked = sum(Point(a).distance(Point(b)) for a, b in zip(local, local[1:], strict=False))
        if gap <= AUTO_CLOSE_GAP_M and gap <= AUTO_CLOSE_MAX_SHARE * (walked + gap):
            pts.append(pts[0])
            warnings.append(f"closed automatically (gap {gap:.1f} m)")
        else:
            issues.append(f"boundary is not closed (gap {gap:.0f} m)")
    unique = len(set(pts))
    if unique < MIN_VERTICES:
        issues.append(f"{unique} vertices, need at least {MIN_VERTICES}; re-walk the boundary")
    if issues:
        return BoundaryCheck("rejected", None, unique, None, issues, warnings)
    poly = Polygon(pts)
    if not poly.is_valid or not poly.exterior.is_simple:
        repaired = _repair_jitter(poly)
        if repaired is None:
            issues.append("boundary crosses itself")
            return BoundaryCheck("rejected", None, unique, None, issues, warnings)
        warnings.append("small GPS self-crossing repaired")
        poly = repaired
    ha = area_ha(poly)
    if ha < MIN_FARM_HA:
        issues.append(f"area {ha:.4f} ha is too small to be a farm")
    if declared_ha and ha and not (0.25 <= ha / declared_ha <= 4):
        warnings.append(f"walked area {ha:.2f} ha differs from declared {declared_ha:.2f} ha")
    return BoundaryCheck("rejected" if issues else "valid", None if issues else poly, unique, ha, issues, warnings)


def _repair_jitter(poly: Polygon) -> Polygon | None:
    """GPS jitter makes tiny loops where the walker doubles back. Accept the repaired outline only when its
    largest part keeps >= 95% of the enclosed area; a real figure-of-eight walk is still rejected."""
    fixed = make_valid(poly)
    parts = [g for g in getattr(fixed, "geoms", [fixed]) if isinstance(g, Polygon)]
    if not parts:
        return None
    main = max(parts, key=lambda g: g.area)
    total = sum(g.area for g in parts)
    if total == 0 or main.area / total < SELF_CROSS_KEEP_SHARE:
        return None
    return Polygon(main.exterior)


def offsets_to_lonlat(origin_lon: float, origin_lat: float, offsets_m: list[list[float]]) -> list[tuple[float, float]]:
    """Some field apps store walked boundaries as metre offsets (east, north) around the GPS point."""
    fwd, inv = to_local(origin_lon, origin_lat)
    ox, oy = fwd(origin_lon, origin_lat)
    return [inv(ox + dx, oy + dy) for dx, dy in offsets_m]


def pin_footprint(lon: float, lat: float, area: float | None, max_ha: float = 1.0) -> Polygon:
    """Circle with the declared area (ha) around a trusted GPS pin. Lower confidence than a walked boundary."""
    a = min(area or 0.2, max_ha)
    r = math.sqrt(a * HA_M2 / math.pi)
    fwd, inv = to_local(lon, lat)
    x, y = fwd(lon, lat)
    return transform(inv, Point(x, y).buffer(r, quad_segs=8))


def weather_cell(lon: float, lat: float, deg: float) -> tuple[str, float, float]:
    clat = math.floor(lat / deg) * deg + deg / 2
    clon = math.floor(lon / deg) * deg + deg / 2
    return f"C{deg:g}_{clat:.3f}_{clon:.3f}", clat, clon
