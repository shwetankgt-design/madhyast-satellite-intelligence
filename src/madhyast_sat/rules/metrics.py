"""Metric catalogue. Each metric returns (value, detail); value None means "not enough data".
Add a metric: write a function, register it in METRICS, add its condition model in dsl.py."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ..calendar import stages_on
from . import dsl
from .context import FarmContext, IndexPoint

NO_DATA_AGE = 9999


@dataclass(frozen=True)
class Env:
    ctx: FarmContext
    engine: dsl.EngineSettings
    min_valid_fraction: float


Result = tuple[Any, dict]


def _usable(env: Env, index: str) -> list[IndexPoint]:
    return [
        p
        for p in env.ctx.series.get(index, [])
        if p.day <= env.ctx.as_of and p.valid_fraction >= env.min_valid_fraction
    ]


def _point(env: Env, index: str, offset: int) -> IndexPoint | None:
    s = _usable(env, index)
    return s[-1 - offset] if len(s) > offset else None


def _stat(p: IndexPoint, stat: str) -> float | None:
    return p.stats.get(stat)


def index_value(c: dsl.IndexValue, env: Env, offset: int = 0) -> Result:
    p = _point(env, c.index, offset)
    if not p:
        return None, {"reason": "no usable observation"}
    return _stat(p, c.stat), {"obs_date": p.day.isoformat()}


def index_delta(c: dsl.IndexDelta, env: Env, offset: int = 0) -> Result:
    p = _point(env, c.index, offset)
    if not p or _stat(p, c.stat) is None:
        return None, {"reason": "no usable observation"}
    target = p.day - timedelta(days=c.window_days)
    earlier = [
        q
        for q in _usable(env, c.index)
        if q.day < p.day and abs((q.day - target).days) <= c.tolerance_days and _stat(q, c.stat) is not None
    ]
    if not earlier:
        return None, {"reason": f"no observation near {target.isoformat()}", "obs_date": p.day.isoformat()}
    q = min(earlier, key=lambda x: abs((x.day - target).days))
    return _stat(p, c.stat) - _stat(q, c.stat), {
        "obs_date": p.day.isoformat(),
        "compared_with": q.day.isoformat(),
        "now": _stat(p, c.stat),
        "then": _stat(q, c.stat),
    }


def _period(day: date, period_days: int) -> int:
    return (day.timetuple().tm_yday - 1) // period_days


def index_z_self(c: dsl.IndexZSelf, env: Env, offset: int = 0) -> Result:
    p = _point(env, c.index, offset)
    if not p or _stat(p, c.stat) is None:
        return None, {"reason": "no usable observation"}
    period = _period(p.day, env.engine.baseline_period_days)
    b = env.ctx.baselines.get((c.index, period))
    if not b or b.n < env.engine.min_baseline_n:
        return None, {"reason": "baseline not ready", "obs_date": p.day.isoformat(), "period": period}
    sd = max(b.sd or 0.0, env.engine.min_sd)
    return (_stat(p, c.stat) - b.mean) / sd, {
        "obs_date": p.day.isoformat(),
        "observed": _stat(p, c.stat),
        "baseline_mean": b.mean,
        "baseline_sd": sd,
        "baseline_n": b.n,
    }


def index_z_cohort(c: dsl.IndexZCohort, env: Env, offset: int = 0) -> Result:
    p = _point(env, c.index, offset)
    if not p or _stat(p, c.stat) is None:
        return None, {"reason": "no usable observation"}
    co = env.ctx.cohort.get((c.index, p.day, c.stat))
    if not co or co.n < env.engine.min_cohort_size:
        return None, {"reason": "cohort too small", "obs_date": p.day.isoformat(), "cohort_n": co.n if co else 0}
    sd = max(co.sd, env.engine.min_sd)
    return (_stat(p, c.stat) - co.mean) / sd, {
        "obs_date": p.day.isoformat(),
        "observed": _stat(p, c.stat),
        "cohort_mean": co.mean,
        "cohort_sd": sd,
        "cohort_n": co.n,
    }


def index_slope(c: dsl.IndexSlope, env: Env, offset: int = 0) -> Result:
    p = _point(env, c.index, offset)
    if not p:
        return None, {"reason": "no usable observation"}
    pts = [
        (q.day, _stat(q, c.stat))
        for q in _usable(env, c.index)
        if p.day - timedelta(days=c.window_days) <= q.day <= p.day and _stat(q, c.stat) is not None
    ]
    if len(pts) < 3:
        return None, {"reason": f"{len(pts)} observations in window, need 3"}
    xs = [(d - pts[0][0]).days for d, _ in pts]
    ys = [v for _, v in pts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return None, {"reason": "observations on one day"}
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / den
    return slope * 30, {"obs_date": p.day.isoformat(), "points": len(pts), "unit": "per 30 days"}


def _weather_window(env: Env, days: int) -> tuple[list[tuple[date, Any]] | None, dict]:
    available = [d for d in env.ctx.weather if d <= env.ctx.as_of]
    if not available:
        return None, {"reason": "no weather data"}
    last = max(available)
    lag = (env.ctx.as_of - last).days
    if lag > env.engine.weather_max_lag_days:
        return None, {"reason": f"weather {lag} days old"}
    window = [(last - timedelta(days=i)) for i in range(days)]
    rows = [(d, env.ctx.weather[d]) for d in window if d in env.ctx.weather]
    if len(rows) < env.engine.weather_min_coverage * days:
        return None, {"reason": f"weather covers {len(rows)} of {days} days"}
    return rows, {"window_end": last.isoformat(), "days": len(rows)}


def _field_values(rows, field: str) -> list[float]:
    return [getattr(w, field) for _, w in rows if getattr(w, field) is not None]


def weather_sum(c: dsl.WeatherSum, env: Env, offset: int = 0) -> Result:
    rows, detail = _weather_window(env, c.window_days)
    if rows is None:
        return None, detail
    return round(sum(_field_values(rows, c.field)), 2), detail


def weather_mean(c: dsl.WeatherMean, env: Env, offset: int = 0) -> Result:
    rows, detail = _weather_window(env, c.window_days)
    vals = _field_values(rows or [], c.field)
    if rows is None or not vals:
        return None, detail
    return round(sum(vals) / len(vals), 2), detail


def weather_count_days(c: dsl.WeatherCountDays, env: Env, offset: int = 0) -> Result:
    rows, detail = _weather_window(env, c.window_days)
    if rows is None:
        return None, detail
    return sum(1 for v in _field_values(rows, c.field) if compare(v, c.cmp_op, c.cmp_value)), detail


def weather_dry_spell(c: dsl.WeatherDrySpell, env: Env, offset: int = 0) -> Result:
    rows, detail = _weather_window(env, 1)
    if rows is None:
        return None, detail
    day, spell = rows[0][0], 0
    while day in env.ctx.weather and (env.ctx.weather[day].rain_mm or 0) < c.threshold_mm:
        spell += 1
        day -= timedelta(days=1)
    return spell, detail


def farm_attr(c: dsl.FarmAttr, env: Env, offset: int = 0) -> Result:
    v = env.ctx.attrs.get(c.field)
    return v, ({} if v is not None else {"reason": f"farm attribute '{c.field}' missing"})


def _collection_dates(env: Env, collection: str | None) -> list[date]:
    days: set[date] = set()
    for index, points in env.ctx.series.items():
        if collection and env.ctx.index_collection.get(index) != collection:
            continue
        days.update(p.day for p in points if p.day <= env.ctx.as_of and p.valid_fraction >= env.min_valid_fraction)
    return sorted(days)


def data_age(c: dsl.DataAge, env: Env, offset: int = 0) -> Result:
    days = _collection_dates(env, c.collection)
    if not days:
        return NO_DATA_AGE, {"reason": "no usable observation"}
    return (env.ctx.as_of - days[-1]).days, {"last_obs": days[-1].isoformat()}


def data_valid_obs(c: dsl.DataValidObs, env: Env, offset: int = 0) -> Result:
    start = env.ctx.as_of - timedelta(days=c.window_days)
    return sum(1 for d in _collection_dates(env, c.collection) if d >= start), {}


def calendar_month(c: dsl.CalendarMonth, env: Env, offset: int = 0) -> Result:
    return env.ctx.as_of.month, {}


def calendar_stage(c: dsl.CalendarStage, env: Env, offset: int = 0) -> Result:
    if not env.ctx.calendar:
        return None, {"reason": "no crop calendar for this crop and region"}
    return stages_on(env.ctx.calendar, env.ctx.as_of), {}


METRICS: dict[str, Callable[..., Result]] = {
    "index.value": index_value,
    "index.delta": index_delta,
    "index.z_self": index_z_self,
    "index.z_cohort": index_z_cohort,
    "index.slope": index_slope,
    "weather.sum": weather_sum,
    "weather.mean": weather_mean,
    "weather.count_days": weather_count_days,
    "weather.dry_spell": weather_dry_spell,
    "farm.attr": farm_attr,
    "data.age_days": data_age,
    "data.valid_obs": data_valid_obs,
    "calendar.month": calendar_month,
    "calendar.stage": calendar_stage,
}

METRIC_DOCS = {
    "index.value": "Latest value of an index statistic on the farm.",
    "index.delta": "Change between the latest observation and the one closest to N days earlier.",
    "index.z_self": "Standard deviations from the farm's own normal for this time of year.",
    "index.z_cohort": "Standard deviations from similar farms (cohort fields) on the same image date.",
    "index.slope": "Linear trend of the index over a window, per 30 days.",
    "weather.sum": "Sum of a daily weather field over the last N days (e.g. rainfall).",
    "weather.mean": "Mean of a daily weather field over the last N days.",
    "weather.count_days": "Number of days in the last N where the field meets a comparison.",
    "weather.dry_spell": "Consecutive days ending today with rain below a threshold.",
    "farm.attr": "A farm attribute: crop, region, country, any admin level by its local name (district, taluk, "
                 "county...), irrigated, area_ha, intercrops, canopy_ndvi, or custom.<key> from the farm record.",
    "data.age_days": "Days since the last usable observation.",
    "data.valid_obs": "Usable observations in the last N days.",
    "calendar.month": "Month of the evaluation date.",
    "calendar.stage": "Current crop stage(s) from the crop calendar of the farm's crop and region.",
}


def compare(v: Any, op: str, target: Any) -> bool | None:
    if v is None:
        return None
    try:
        match op:
            case "<":
                return v < target
            case "<=":
                return v <= target
            case ">":
                return v > target
            case ">=":
                return v >= target
            case "==":
                return v == target
            case "!=":
                return v != target
            case "between":
                return target[0] <= v <= target[1]
            case "in":
                return bool(set(v) & set(target)) if isinstance(v, list) else v in target
            case "not_in":
                return not (set(v) & set(target)) if isinstance(v, list) else v not in target
    except TypeError:
        return None
    raise ValueError(f"unknown operator {op}")
