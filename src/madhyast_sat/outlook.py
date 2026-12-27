"""Production outlook for buyers: expected volume per farm, its range, and how far a buyer can plan on it.

expected = normal volume x (1 + season change + stress allowance)
- Normal volume: the yield the farmer reported in the survey when plausible, else area x the crop's benchmark yield.
- Season change: the farm's canopy (NDVI and NDRE) now against the same weeks last year on the same farm. The upside is
  capped low because a dense canopy saturates the indices and greener palms do not carry proportionally more nuts.
- Stress allowance: a flat deduction for farms below similar farms today (farm status Monitor or Act).
shortcut: indicative and uncalibrated (canopy change maps 1:1 to volume, allowances are expert assumptions); replace
ASSUMPTIONS with a fitted yield model once weighed harvests from one season are recorded."""

from collections import defaultdict
from datetime import date, timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .insights import DEFAULT_YIELD_QTL_PER_HA, farm_health
from .models import Crop, CropCalendar, Farm, FarmIndexStat, FarmObservation, Programme

ASSUMPTIONS = {
    "season_cap": (-0.20, 0.05),  # largest season change applied, down / up
    "stress": {"Monitor": -0.05, "Act": -0.15},  # by farm status
    "range_base": 0.15,  # +/- range with full evidence
    "range_per_gap": 0.08,  # added for each missing piece of evidence
    "fresh_days": 30,  # an image this recent counts as evidence
    "window_days": 60,  # weeks compared with last year
    "year_drop_inspect": -0.10,  # a fall this large needs a visit even when similar farms fell too
    "max_yield_factor": 2.5,  # reported yields above this multiple of the benchmark are not used
}
CANOPY = ("NDVI", "NDRE")
MIN_PAIRED_FARMS = 5


def normal_volume(area_ha: float | None, reported: float | None, benchmark: float) -> tuple[float, str]:
    """(quintals in a normal season, where the figure comes from)."""
    if reported and reported > 0:
        if not area_ha or reported / area_ha <= benchmark * ASSUMPTIONS["max_yield_factor"]:
            return float(reported), "reported"
        return area_ha * benchmark, "reported_implausible"
    return (area_ha or 0) * benchmark, "benchmark"


def readiness(status: str, location_check: bool, has_image: bool, season: float | None) -> str:
    if location_check or not has_image:
        return "unconfirmed"
    if status == "Act":
        return "at_risk"
    if status != "Healthy" or (season is not None and season <= ASSUMPTIONS["year_drop_inspect"]):
        return "inspect"
    return "secure"


def estimate(normal: float, season: float | None, ready: str, status: str, gaps: int) -> dict:
    """Expected, low and high volume. Unconfirmed farms carry no expected volume: the mapped spot is not the crop."""
    if ready == "unconfirmed":
        return {"expected": None, "low": None, "high": None, "change": None}
    lo, hi = ASSUMPTIONS["season_cap"]
    change = min(hi, max(lo, season or 0.0)) + ASSUMPTIONS["stress"].get(status, 0.0)
    spread = ASSUMPTIONS["range_base"] + ASSUMPTIONS["range_per_gap"] * gaps
    exp = normal * (1 + change)
    return {"expected": round(exp, 2), "low": round(exp * (1 - spread), 2), "high": round(exp * (1 + spread), 2),
            "change": round(change, 3)}


def harvest_window(stages: list[dict] | None, as_of: date) -> dict | None:
    """The harvest stage of the crop calendar that is running now, or the next one."""
    st = next((s for s in stages or [] if s["name"] == "harvest"), None)
    if not st:
        return None

    def day(year: int, mmdd: str) -> date:
        m, d = map(int, mmdd.split("-"))
        return date(year, m, d) if (m, d) != (2, 29) else date(year, 3, 1) - timedelta(days=1)

    wraps = st["end"] < st["start"]
    for year in (as_of.year - 1, as_of.year, as_of.year + 1):
        start, end = day(year, st["start"]), day(year + wraps, st["end"])
        if as_of <= end:
            total = (end - start).days + 1
            return {"start": start, "end": end, "started": as_of >= start,
                    "days_left": (end - as_of).days, "days_to_start": max(0, (start - as_of).days),
                    "elapsed": round(min(1.0, max(0.0, (as_of - start).days / total)), 3)}
    return None


def outlook(session: Session, programme: str | None = None, farm_ids: list[int] | None = None,
            as_of: date | None = None) -> dict:
    as_of = as_of or date.today()
    recs = farm_health(session, programme, farm_ids, as_of)
    ids = [r["farm_id"] for r in recs]
    crops = {c.code: c for c in session.scalars(select(Crop))}
    canopy = _canopy_history(session, ids, as_of)
    extra = {i: (a or {}, x, y) for i, a, x, y in session.execute(
        select(Farm.id, Farm.attrs, func.ST_X(func.ST_Centroid(Farm.monitor_geom)),
               func.ST_Y(func.ST_Centroid(Farm.monitor_geom))).where(Farm.id.in_(ids)))}
    farms = []
    for r in recs:
        attrs, lon, lat = extra[r["farm_id"]]
        normal, source = normal_volume(r["area_ha"], attrs.get("yield_qtl"), _benchmark(crops.get(r["crop"])))
        season = _season_change(canopy.get(r["farm_id"], {}))
        ready = readiness(r["status"], r["location_check"], r["obs_date"] is not None, season)
        evidence = {"boundary": r["tier"] == "polygon", "yield": source == "reported",
                    "image": r["data_age_days"] is not None and r["data_age_days"] <= ASSUMPTIONS["fresh_days"],
                    "last_year": season is not None}
        gaps = sum(not v for v in evidence.values())
        farms.append({
            "farm_id": r["farm_id"], "external_id": r["external_id"], "crop": r["crop"], "region": r["region"],
            "taluk": r["taluk"], "village": r["village"], "society": r["organisation"], "area_ha": r["area_ha"],
            "form": {"P": "processed", "R": "raw"}.get(attrs.get("sale_type")), "channel": attrs.get("channel"),
            "survey_yield": attrs.get("yield_qtl"),  # processed yield last season, as the farmer reported it
            "normal": round(normal, 2), "normal_source": source, "season_change": season, "readiness": ready,
            "issue": r["issue"], "status": r["status"], "obs_date": r["obs_date"], "evidence": evidence,
            "confidence": "high" if gaps <= 1 else "medium" if gaps == 2 else "low",
            # about 1 km: enough to plan sourcing, not enough to point at one farmer's plot
            "lon": round(lon, 2) if lon is not None else None, "lat": round(lat, 2) if lat is not None else None,
            **estimate(normal, season, ready, r["status"], gaps)})
    good = {f["farm_id"]: f["crop"] for f in farms if f["readiness"] != "unconfirmed"}
    calendars = {(c.crop_code, c.region_code): c.stages for c in session.scalars(select(CropCalendar))}
    pairs = sorted({(f["crop"], f["region"]) for f in farms if f["crop"]}, key=str)
    return {
        "as_of": as_of, "farms": farms, "assumptions": ASSUMPTIONS,
        "crops": [{"code": c, "name": crops[c].name if c in crops else c, "benchmark": _benchmark(crops.get(c))}
                  for c in sorted({c for c, _ in pairs})],
        "harvest": [{"crop": c, "region": g, **w} for c, g in pairs
                    if (w := harvest_window(calendars.get((c, g)) or calendars.get((c, None)), as_of))],
        "months": _months(canopy, good, as_of),
        "registered": _registered(session, programme, farm_ids, crops),
    }


def _benchmark(crop: Crop | None) -> float:
    return float(((crop.profile or {}) if crop else {}).get("yield_qtl_per_ha", DEFAULT_YIELD_QTL_PER_HA))


def _canopy_history(session: Session, ids: list[int], as_of: date) -> dict[int, dict[str, list]]:
    """{farm: {index: [(day, mean)]}} from clear optical images of the last ~20 months."""
    out: dict[int, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    q = (select(FarmIndexStat.farm_id, FarmIndexStat.index_code, FarmIndexStat.obs_date, FarmIndexStat.mean)
         .join(FarmObservation, FarmObservation.id == FarmIndexStat.observation_id)
         .where(FarmIndexStat.farm_id.in_(ids), FarmIndexStat.index_code.in_(CANOPY), FarmIndexStat.mean.is_not(None),
                FarmIndexStat.obs_date.between(as_of - timedelta(days=600), as_of), FarmObservation.usable,
                FarmObservation.collection != "sentinel-1-rtc", FarmObservation.valid_fraction >= 0.7))
    for fid, idx, d, v in session.execute(q):
        out[fid][idx].append((d, v))
    return out


def _season_change(series: dict[str, list]) -> float | None:
    """Relative canopy change against the same weeks last year on the same farm (mean of NDVI and NDRE)."""
    days = [d for pts in series.values() for d, _ in pts]
    if not days:
        return None
    end = max(days)
    start = end - timedelta(days=ASSUMPTIONS["window_days"])
    year = timedelta(days=365)
    ratios = []
    for pts in series.values():
        now = [v for d, v in pts if start <= d <= end]
        before = [v for d, v in pts if start - year <= d <= end - year]
        if len(now) >= 2 and len(before) >= 2 and median(before) > 0.1:
            ratios.append(median(now) / median(before) - 1)
    return round(sum(ratios) / len(ratios), 3) if ratios else None


def _months(canopy: dict, good: dict[int, str], as_of: date) -> list[dict]:
    """Canopy strength per month, 100 = same month last year; only farms with clear images in both years."""
    out = []
    first = as_of.replace(day=1)
    for _ in range(6):
        ratios = defaultdict(list)
        for fid, crop in good.items():
            pts = canopy.get(fid, {}).get("NDVI", [])
            now = [v for d, v in pts if (d.year, d.month) == (first.year, first.month)]
            before = [v for d, v in pts if (d.year, d.month) == (first.year - 1, first.month)]
            if now and before and median(before) > 0.1:
                ratios[crop].append(median(now) / median(before))
        out += [{"crop": c, "month": first, "index": round(100 * median(v), 1), "farms": len(v)}
                for c, v in ratios.items() if len(v) >= MIN_PAIRED_FARMS]
        first = (first - timedelta(days=1)).replace(day=1)
    return sorted(out, key=lambda m: m["month"])


def _registered(session: Session, programme: str | None, farm_ids: list[int] | None, crops: dict) -> list[dict]:
    """The whole registered supply base per crop, so the reader sees how much of it the satellite covers."""
    q = select(Farm.crop_code, Farm.area_ha, Farm.attrs).where(Farm.crop_code.is_not(None))
    if programme and (prog := session.get(Programme, programme)):
        q = q.where(Farm.region_code.in_(prog.regions), Farm.crop_code.in_(prog.crops))
    if farm_ids is not None:
        q = q.where(Farm.id.in_(farm_ids))
    tot: dict[str, list] = defaultdict(lambda: [0, 0.0])
    for crop, area, attrs in session.execute(q):
        tot[crop][0] += 1
        tot[crop][1] += normal_volume(area, (attrs or {}).get("yield_qtl"), _benchmark(crops.get(crop)))[0]
    return [{"crop": c, "farms": n, "normal": round(v)} for c, (n, v) in sorted(tot.items())]
