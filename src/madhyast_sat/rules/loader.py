"""Builds FarmContext objects from the database in a few batch queries (no per-farm round trips)."""

from collections import defaultdict
from datetime import date, timedelta
from math import sqrt

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..geo import ACRE_HA
from ..models import (
    AdminArea,
    Crop,
    CropCalendar,
    Farm,
    FarmBaseline,
    Farmer,
    FarmIndexStat,
    FarmObservation,
    IndexDefinition,
    Programme,
    Region,
    Society,
    WeatherDaily,
)
from .context import Baseline, CohortStat, FarmContext, IndexPoint, WeatherDay
from .dsl import EngineSettings

# Farm attributes a rule may reference (farm.attr, cohort_fields). On top of these: every admin level by its local
# name (district, taluk, village, county, municipio ...), admin1..admin5, and custom.<key> from farm.attrs.
BUILTIN_ATTRS = {
    "crop", "crop_type", "region", "country", "organisation", "society", "irrigated", "irrigation_source",
    "intercrops", "intercropped", "area_ha", "area_acres", "plants", "density_per_ha", "tier", "survey_status",
    "canopy_ndvi", "canopy_below_crop_min", "admin1", "admin2", "admin3", "admin4", "admin5",
}
CANOPY_WINDOW_DAYS = 120
CANOPY_MIN_POINTS = 3
STATS = ("mean", "median", "p10", "p90", "min", "max")
SERIES_LOOKBACK_DAYS = 200
WEATHER_LOOKBACK_DAYS = 60


def known_attrs(session: Session) -> set[str]:
    """Built-ins + admin level names declared by regions or present in the admin registry."""
    declared = {lv for levels in session.scalars(select(Region.admin_levels)) for lv in levels or []}
    return BUILTIN_ATTRS | declared | set(session.scalars(select(AdminArea.level_name).distinct()))


def canopy_ndvi(points: list[IndexPoint], as_of: date) -> float | None:
    """Median NDVI of clear observations in the last 120 days: does the mapped spot look like crop canopy?"""
    vals = sorted(p.stats["mean"] for p in points
                  if p.stats.get("mean") is not None and p.valid_fraction >= 0.6
                  and as_of - timedelta(days=CANOPY_WINDOW_DAYS) <= p.day <= as_of)
    if len(vals) < CANOPY_MIN_POINTS:
        return None
    mid = len(vals) // 2
    return round(vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2, 3)


def farm_attrs(farm: Farm, crop: Crop | None, country: str | None, organisation: str | None) -> dict:
    inter = list(farm.intercrops or [])
    path = farm.admin_path or []
    attrs = {
        "crop": farm.crop_code,
        "crop_type": crop.crop_type if crop else None,
        "crop_canopy_ndvi_min": crop.canopy_ndvi_min if crop else None,
        "region": farm.region_code,
        "country": country,
        "organisation": organisation,
        "society": organisation,
        "irrigated": bool(farm.irrigated),
        "irrigation_source": farm.irrigation_source,
        "intercrops": inter,
        "intercropped": bool(inter),
        "area_ha": farm.area_ha,
        "area_acres": round(farm.area_ha / ACRE_HA, 3) if farm.area_ha else None,
        "plants": farm.plants,
        "density_per_ha": round(farm.plants / farm.area_ha) if farm.plants and farm.area_ha else None,
        "tier": farm.monitor_tier,
        "survey_status": farm.survey_status,
        "admin_names": [a["name"] for a in path],
    }
    for a in path:
        attrs[f"admin{a.get('level')}"] = a["name"]
        attrs[a["level_name"]] = a["name"]
    for k, v in (farm.attrs or {}).items():
        attrs[f"custom.{k}"] = v
    return attrs


def build_contexts(
    session: Session,
    as_of: date,
    engine: EngineSettings,
    farm_ids: list[int] | None = None,
    since: date | None = None,
    programme: Programme | None = None,
) -> list[FarmContext]:
    """Contexts for monitored farms (of one programme, if given). Cohort statistics use every monitored farm in
    scope, leave-one-out."""
    min_px = get_settings().min_farm_pixels
    start = (since or as_of) - timedelta(days=SERIES_LOOKBACK_DAYS)

    q = (select(Farm, Crop, Region.country, Society.name)
         .join(Farmer, Farmer.id == Farm.farmer_id)
         .outerjoin(Crop, Crop.code == Farm.crop_code)
         .outerjoin(Region, Region.code == Farm.region_code)
         .outerjoin(Society, Society.id == Farmer.society_id)
         .where(Farm.monitoring_enabled))
    if programme is not None:
        if programme.regions:
            q = q.where(Farm.region_code.in_(programme.regions))
        if programme.crops:
            q = q.where(Farm.crop_code.in_(programme.crops))
    rows = session.execute(q).all()
    farms = {f.id: (f, farm_attrs(f, c, country, org)) for f, c, country, org in rows}
    if not farms:
        return []
    # Only monitored farms have contexts; ids of unmonitored farms (e.g. a territory filter) are skipped.
    wanted = (set(farm_ids) & set(farms)) if farm_ids else set(farms)

    index_collection = dict(
        session.execute(select(IndexDefinition.code, IndexDefinition.collection).where(IndexDefinition.enabled)).all()
    )

    series: dict[int, dict[str, list[IndexPoint]]] = defaultdict(lambda: defaultdict(list))
    stat_rows = session.execute(
        select(FarmIndexStat, FarmObservation.valid_fraction)
        .join(FarmObservation, FarmObservation.id == FarmIndexStat.observation_id)
        .where(FarmObservation.obs_date.between(start, as_of), FarmObservation.valid_pixels >= min_px,
               FarmIndexStat.index_code.in_(index_collection))
        .order_by(FarmIndexStat.obs_date)
    ).all()
    for s, vf in stat_rows:
        if s.farm_id in farms:
            series[s.farm_id][s.index_code].append(
                IndexPoint(s.obs_date, vf, {k: getattr(s, k) for k in STATS})
            )

    cohort = _cohort_stats(series, farms, engine)

    baselines: dict[int, dict[tuple[str, int], Baseline]] = defaultdict(dict)
    for b in session.scalars(select(FarmBaseline).where(FarmBaseline.farm_id.in_(wanted))):
        baselines[b.farm_id][(b.index_code, b.period)] = Baseline(b.mean, b.sd, b.n)

    cells = {farms[i][0].weather_cell_id for i in wanted if farms[i][0].weather_cell_id}
    weather: dict[str, dict[date, WeatherDay]] = defaultdict(dict)
    if cells:
        w_start = (since or as_of) - timedelta(days=WEATHER_LOOKBACK_DAYS)
        for w in session.scalars(
            select(WeatherDaily).where(WeatherDaily.cell_id.in_(cells), WeatherDaily.day.between(w_start, as_of))
        ):
            weather[w.cell_id][w.day] = WeatherDay(w.rain_mm, w.rh_mean, w.t_max, w.t_min)

    calendars: dict[tuple[str, str | None], list] = {
        (c.crop_code, c.region_code): c.stages
        for c in session.scalars(select(CropCalendar).where(
            CropCalendar.crop_code.in_({f.crop_code for f, _ in farms.values() if f.crop_code})))
    }

    out = []
    for fid in sorted(wanted & set(farms)):
        farm, attrs = farms[fid]
        cv, cmin = canopy_ndvi(series[fid].get("NDVI", []), as_of), attrs.get("crop_canopy_ndvi_min")
        attrs = {**attrs, "canopy_ndvi": cv,
                 "canopy_below_crop_min": (cv < cmin) if cv is not None and cmin is not None else None}
        out.append(FarmContext(
            farm_id=fid, as_of=as_of, attrs=attrs,
            series={k: v for k, v in series[fid].items()},
            index_collection=index_collection,
            baselines=baselines[fid],
            cohort=cohort.get(fid, {}),
            weather=weather.get(farm.weather_cell_id, {}),
            calendar=calendars.get((farm.crop_code, farm.region_code)) or calendars.get((farm.crop_code, None)) or [],
        ))
    return out


def _cohort_stats(series, farms, engine: EngineSettings) -> dict[int, dict]:
    """Per farm: mean/sd of its cohort on each image date, excluding the farm itself."""
    acc: dict[tuple, list[float]] = defaultdict(lambda: [0, 0.0, 0.0])  # n, sum, sumsq
    keyed = []
    for fid, by_index in series.items():
        key = tuple(str(farms[fid][1].get(f)) for f in engine.cohort_fields)
        for index, points in by_index.items():
            for p in points:
                for stat in STATS:
                    v = p.stats.get(stat)
                    if v is None:
                        continue
                    a = acc[(key, index, p.day, stat)]
                    a[0] += 1
                    a[1] += v
                    a[2] += v * v
                    keyed.append((fid, key, index, p.day, stat, v))
    out: dict[int, dict] = defaultdict(dict)
    for fid, key, index, day, stat, v in keyed:
        n, s, ss = acc[(key, index, day, stat)]
        n, s, ss = n - 1, s - v, ss - v * v
        if n < 2:
            continue
        mean = s / n
        var = max((ss - n * mean * mean) / (n - 1), 0.0)
        out[fid][(index, day, stat)] = CohortStat(mean, sqrt(var), n)
    return out
