"""Plot intelligence for one farm: farmer labels, plot statistics, the 10 m intra-plot map (zone status, index value,
change since the previous image), management zones, detected patterns, season trend with own and peer bands and
radar estimates, harvest readiness; plus the LRP task card and the farmer's view (Kannada / English)."""

from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
from pyproj import Transformer
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import i18n
from .errors import NotFound
from .insights import INDICES, farm_health
from .models import (
    OPEN_ALERT_STATUSES,
    Alert,
    Farm,
    FarmCellGrid,
    FarmIndexStat,
    FarmObservation,
    WeatherDaily,
)
from .rules.governance import get_live, load_doc, programmes_for_farm
from .rules.loader import build_contexts

DIRS = ["east", "north-east", "north", "north-west", "west", "south-west", "south", "south-east"]


@lru_cache(maxsize=16)
def _to_wgs(crs: str):
    return Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform


def _engine_for(session: Session, farm: Farm):
    for p in programmes_for_farm(session, farm.region_code, farm.crop_code):
        rs = get_live(session, p.code)
        if rs:
            return load_doc(rs).engine, p
    from .rules.dsl import EngineSettings

    return EngineSettings(), None


def _cell_square(x: float, y: float, h: float, tr) -> list:
    ring = [tr(x - h, y - h), tr(x + h, y - h), tr(x + h, y + h), tr(x - h, y + h)]
    return [[round(lon, 7), round(lat, 7)] for lon, lat in ring + ring[:1]]


def _direction(dx: float, dy: float) -> str:
    if (dx * dx + dy * dy) ** 0.5 < 12:
        return "centre"
    import math

    return DIRS[int(((math.degrees(math.atan2(dy, dx)) + 22.5) % 360) // 45)]


def plot_intelligence(session: Session, farm_id: int, obs_date: date | None = None, index: str = "NDVI") -> dict:
    farm = session.get(Farm, farm_id)
    if farm is None:
        raise NotFound(f"farm {farm_id} not found")
    engine, prog = _engine_for(session, farm)
    health = next(iter(farm_health(session, prog.code if prog else None, [farm_id])), None) if prog else None
    grids = list(session.scalars(select(FarmCellGrid).where(FarmCellGrid.farm_id == farm_id)
                                 .order_by(FarmCellGrid.obs_date)))
    # optical grids only (radar grids carry VH/RVI, not the optical indices drawn here)
    usable_grids = [g for g in grids if "NDVI" in g.values and sum(c[2] for c in g.cells) >= max(3, 0.3 * len(g.cells))]
    dates = [g.obs_date for g in usable_grids]
    cur = next((g for g in usable_grids if g.obs_date == obs_date), usable_grids[-1] if usable_grids else None)
    prev = None
    if cur:
        earlier = [g for g in usable_grids if g.obs_date < cur.obs_date]
        prev = earlier[-1] if earlier else None
    ctx = next(iter(build_contexts(session, date.today(), engine, [farm_id], programme=prog)), None)

    grid = zones = mz = None
    patterns: list[dict] = []
    if cur:
        grid, zones = _grid_layers(cur, prev, ctx, index)
        mz = _management_zones(usable_grids, cur)
        patterns = _patterns(ctx, usable_grids)
    stats = _plot_stats(session, farm_id, cur.obs_date if cur else None, health)
    return {
        "farm": {"id": farm.id, "external_id": farm.external_id, "crop": farm.crop_code, "region": farm.region_code,
                 "admin": farm.admin_path, "tier": farm.monitor_tier, "area_ha": farm.area_ha,
                 "boundary_status": farm.boundary_status},
        "health": health, "labels": health["labels"] if health else [],
        "dates": dates, "obs_date": cur.obs_date if cur else None, "index": index,
        "estimated_footprint": farm.monitor_tier == "pin",
        "grid": grid, "zones": zones, "management_zones": mz, "stats": stats, "patterns": patterns,
        "harvest": _harvest(session, farm, health),
    }


def _grid_layers(cur: FarmCellGrid, prev: FarmCellGrid | None, ctx, index: str):
    tr = _to_wgs(cur.crs)
    h = cur.res_m / 2
    prev_map = {}
    if prev and index in prev.values:
        prev_map = {(round(c[0]), round(c[1])): v for c, v in zip(prev.cells, prev.values[index], strict=True)}
    peer = {}
    if ctx:
        for idx in INDICES:
            co = ctx.cohort.get((idx, cur.obs_date, "mean"))
            if co and co.n >= 3:
                peer[idx] = (co.mean, max(co.sd, 0.02))
    vals = {idx: cur.values.get(idx) or [None] * len(cur.cells) for idx in INDICES}
    own = {}
    for idx, arr in vals.items():
        v = [x for x in arr if x is not None]
        if v:
            m = sum(v) / len(v)
            own[idx] = (m, max((sum((x - m) ** 2 for x in v) / len(v)) ** 0.5, 0.02))
    cx = sum(c[0] for c in cur.cells) / len(cur.cells)
    cy = sum(c[1] for c in cur.cells) / len(cur.cells)
    feats = []
    zone_cells = defaultdict(list)
    for i, (x, y, clear) in enumerate(cur.cells):
        v = vals[index][i] if index in vals else None
        status = "cloudy" if not clear else _cell_status({k: vals[k][i] for k in vals}, peer, own)
        pv = prev_map.get((round(x), round(y)))
        change = round(v - pv, 4) if v is not None and pv is not None else None
        feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [_cell_square(x, y, h, tr)]},
                      "properties": {"value": v, "status": status, "change": change}})
        zone_cells[status].append((x, y))
    cell_ha = cur.res_m ** 2 / 1e4
    zones = []
    for status, cells in sorted(zone_cells.items(), key=lambda kv: -len(kv[1])):
        zx = sum(c[0] for c in cells) / len(cells)
        zy = sum(c[1] for c in cells) / len(cells)
        zones.append({"status": status, "cells": len(cells), "area_ha": round(len(cells) * cell_ha, 3),
                      "where": _direction(zx - cx, zy - cy), "signal": i18n.ZONE_SIGNAL.get(status, "")})
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"obs_date": cur.obs_date.isoformat(),
                           "prev_date": prev.obs_date.isoformat() if prev else None,
                           "cell_m": cur.res_m, "peer_reference": bool(peer)}}, zones


def _cell_status(v: dict, peer: dict, own: dict) -> str:
    """Zone status of one 10 m cell against similar farms (or, without a cohort, against the plot itself)."""
    def low(idx, k=1.5):
        ref = peer.get(idx) or own.get(idx)
        return v.get(idx) is not None and ref is not None and v[idx] < ref[0] - k * ref[1]

    def high(idx, k=1.5):
        ref = peer.get(idx) or own.get(idx)
        return v.get(idx) is not None and ref is not None and v[idx] > ref[0] + k * ref[1]

    if high("NDWI"):
        return "waterlogged"
    if low("NDMI"):
        return "water_stress"
    if low("GNDVI") or low("NDRE"):
        return "nutrient_stress"
    if low("NDVI") and low("FVC", 1.0):
        return "low_vigour"
    return "healthy"


def _management_zones(grids: list[FarmCellGrid], cur: FarmCellGrid) -> dict | None:
    """Management zones: cells grouped by their season-long NDVI level (1-D k-means, up to 3 zones)."""
    series = defaultdict(list)
    for g in grids:
        for c, v in zip(g.cells, g.values.get("NDVI", []), strict=True):
            if v is not None:
                series[(round(c[0]), round(c[1]))].append(v)
    keys = [(round(c[0]), round(c[1])) for c in cur.cells]
    means = np.array([np.mean(series[k]) if series.get(k) else np.nan for k in keys])
    ok = ~np.isnan(means)
    if ok.sum() < 6:
        return None
    k = 3 if ok.sum() >= 12 else 2
    centres = np.quantile(means[ok], np.linspace(0.2, 0.8, k))
    for _ in range(20):
        lab = np.argmin(np.abs(means[ok][:, None] - centres[None, :]), axis=1)
        centres = np.array([means[ok][lab == j].mean() if (lab == j).any() else centres[j] for j in range(k)])
    order = np.argsort(centres)
    names = ["Low vigour", "Medium vigour", "High vigour"] if k == 3 else ["Lower vigour", "Higher vigour"]
    tr = _to_wgs(cur.crs)
    h = cur.res_m / 2
    feats, idx_ok = [], np.flatnonzero(ok)
    rank = {int(o): r for r, o in enumerate(order)}
    for pos, j in zip(idx_ok, lab, strict=True):
        x, y, _ = cur.cells[pos]
        feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [_cell_square(x, y, h, tr)]},
                      "properties": {"zone": names[rank[int(j)]], "mean_ndvi": round(float(means[pos]), 3)}})
    return {"type": "FeatureCollection", "features": feats,
            "zones": [{"zone": names[r], "mean_ndvi": round(float(centres[o]), 3),
                       "cells": int((lab == o).sum())} for r, o in enumerate(order)]}


def _patterns(ctx, grids: list[FarmCellGrid]) -> list[dict]:
    out = []
    if ctx is None:
        return out
    pts = [p for p in ctx.series.get("NDVI", []) if p.valid_fraction >= 0.5 and p.stats.get("mean") is not None]
    for a, b in zip(pts, pts[1:], strict=False):
        if (b.day - a.day).days <= 12 and b.stats["mean"] - a.stats["mean"] <= -0.08:
            out.append({"pattern": "Sudden drop", "when": b.day, "detail":
                        f"NDVI fell {a.stats['mean'] - b.stats['mean']:.2f} between {a.day:%d %b} and {b.day:%d %b}"})
    recent = grids[-4:]
    if len(recent) >= 3:
        low = defaultdict(int)
        for g in recent:
            v = [x for x in g.values.get("NDVI", []) if x is not None]
            if not v:
                continue
            thr = float(np.percentile(v, 20))
            for c, x in zip(g.cells, g.values["NDVI"], strict=True):
                if x is not None and x <= thr:
                    low[(round(c[0]), round(c[1]))] += 1
        persistent = sum(1 for n in low.values() if n >= 3)
        if persistent >= 2:
            out.append({"pattern": "Persistent low zone", "when": recent[-1].obs_date,
                        "detail": f"{persistent} cells ({persistent * recent[-1].res_m ** 2 / 1e4:.2f} ha) in the "
                                  f"lowest fifth of the plot on {len(recent)} recent images"})
    last60 = [p for p in pts if p.day >= ctx.as_of - timedelta(days=60)]
    if len(last60) >= 4:
        xs = np.array([(p.day - last60[0].day).days for p in last60], dtype=float)
        ys = np.array([p.stats["mean"] for p in last60])
        slope = float(np.polyfit(xs, ys, 1)[0]) * 30
        if abs(slope) < 0.005 and ys.mean() < 0.6:
            out.append({"pattern": "Stalled growth", "when": last60[-1].day,
                        "detail": f"NDVI flat ({slope:+.3f} per 30 days) at a low level over 60 days"})
    return out


def _plot_stats(session: Session, farm_id: int, obs_date: date | None, health: dict | None) -> list[dict]:
    if not obs_date:
        return []
    rows = session.scalars(select(FarmIndexStat).join(FarmObservation, FarmObservation.id ==
                                                      FarmIndexStat.observation_id)
                           .where(FarmIndexStat.farm_id == farm_id, FarmIndexStat.obs_date == obs_date,
                                  FarmObservation.collection == "sentinel-2-l2a"))
    z_own = (health or {}).get("z_own", {})
    z_peer = (health or {}).get("z_peer", {}) if health and health.get("obs_date") == obs_date else {}
    order = {k: i for i, k in enumerate(INDICES)}
    return sorted(({"index": r.index_code, "mean": r.mean, "min": r.min, "max": r.max, "sd": r.sd,
                    "z_own": z_own.get(r.index_code), "z_peer": z_peer.get(r.index_code)} for r in rows),
                  key=lambda r: order.get(r["index"], 99))


def _harvest(session: Session, farm: Farm, health: dict | None) -> dict:
    hrv = session.scalar(select(Alert).where(Alert.farm_id == farm.id, Alert.rule_code == "R-HRV-06",
                                             Alert.status.in_(OPEN_ALERT_STATUSES)))
    return {"model": "Chali maturity model needs field maturity samples to calibrate (phase 2)",
            "proxy_signal": "R-HRV-06 open: canopy greener than similar farms in the harvest window" if hrv
            else "No late-harvest signal", "proxy_alert_id": hrv.id if hrv else None}


# ---------------------------------------------------------------- season trend (FR-SAT-16, X-04)


def season_trend(session: Session, farm_id: int, index: str, start: date, end: date) -> dict:
    farm = session.get(Farm, farm_id)
    if farm is None:
        raise NotFound(f"farm {farm_id} not found")
    engine, prog = _engine_for(session, farm)
    ctxs = build_contexts(session, end, engine, None, since=start, programme=prog)
    ctx = next((c for c in ctxs if c.farm_id == farm_id), None)
    points, peer = [], []
    if ctx:
        for p in ctx.series.get(index, []):
            if p.day < start or p.stats.get("mean") is None:
                continue
            points.append({"date": p.day, "value": p.stats["mean"], "valid_fraction": p.valid_fraction,
                           "quality": "clear" if p.valid_fraction >= 0.7 else "partial" if p.valid_fraction >= 0.3
                           else "cloudy"})
            co = ctx.cohort.get((index, p.day, "mean"))
            if co and co.n >= 3:
                peer.append({"date": p.day, "mean": co.mean, "low": co.mean - co.sd, "high": co.mean + co.sd})
    own = []
    if ctx:
        for (idx, period), b in sorted(ctx.baselines.items()):
            if idx == index and b.n >= 3:
                own.append({"period": period, "mean": b.mean, "sd": b.sd})
    radar = _radar_estimates(session, farm_id, index, start, end) if index in ("NDVI", "NDMI") else None
    weather = []
    if farm.weather_cell_id:
        weekly = defaultdict(float)
        for w in session.scalars(select(WeatherDaily).where(WeatherDaily.cell_id == farm.weather_cell_id,
                                                            WeatherDaily.day.between(start, end))):
            wk = w.day - timedelta(days=w.day.weekday())
            weekly[wk] += w.rain_mm or 0
        weather = [{"week": k, "rain_mm": round(v, 1)} for k, v in sorted(weekly.items())]
    return {"index": index, "points": points, "peer_band": peer, "own_normal": own,
            "own_normal_note": None if own else "Own normal appears after one full season of images",
            "radar": radar, "weekly_rain": weather}


def _radar_estimates(session: Session, farm_id: int, index: str, start: date, end: date) -> dict | None:
    """FR-SAT-04: estimate the optical index on radar dates from a pooled regression on dates where a clear optical
    image and a radar pass fall within 3 days. Shown as estimates; never used alone to instruct farmers."""
    s1 = session.execute(select(FarmIndexStat.farm_id, FarmIndexStat.obs_date, FarmIndexStat.index_code,
                                FarmIndexStat.mean).join(FarmObservation, FarmObservation.id ==
                                                         FarmIndexStat.observation_id)
                         .where(FarmObservation.collection == "sentinel-1-rtc", FarmObservation.usable,
                                FarmIndexStat.index_code.in_(("VH_DB", "RVI")),
                                FarmIndexStat.obs_date.between(start - timedelta(days=3), end))).all()
    radar = defaultdict(dict)
    for fid, d, code, v in s1:
        radar[(fid, d)][code] = v
    if not radar:
        return None
    opt = defaultdict(dict)
    for fid, d, v in session.execute(select(FarmIndexStat.farm_id, FarmIndexStat.obs_date, FarmIndexStat.mean)
                                     .join(FarmObservation, FarmObservation.id == FarmIndexStat.observation_id)
                                     .where(FarmObservation.collection == "sentinel-2-l2a",
                                            FarmObservation.valid_fraction >= 0.7, FarmIndexStat.index_code == index,
                                            FarmIndexStat.obs_date.between(start - timedelta(days=3),
                                                                           end + timedelta(days=3)))):
        opt[fid][d] = v
    xs, ys = [], []
    for (fid, d), r in radar.items():
        if "VH_DB" not in r or "RVI" not in r:
            continue
        near = [v for od, v in opt.get(fid, {}).items() if abs((od - d).days) <= 3]
        if near:
            xs.append([1.0, r["VH_DB"], r["RVI"]])
            ys.append(sum(near) / len(near))
    if len(xs) < 15:
        return {"model": None, "note": f"only {len(xs)} radar–optical pairs; need 15 to calibrate", "points": []}
    X, Y = np.array(xs), np.array(ys)
    coef, *_ = np.linalg.lstsq(X, Y, rcond=None)
    pred = X @ coef
    r2 = 1 - ((Y - pred) ** 2).sum() / max(((Y - Y.mean()) ** 2).sum(), 1e-9)
    pts = []
    for (fid, d), r in sorted(radar.items(), key=lambda kv: kv[0][1]):
        if fid == farm_id and "VH_DB" in r and "RVI" in r and start <= d <= end:
            pts.append({"date": d, "value": round(float(coef @ [1.0, r["VH_DB"], r["RVI"]]), 3)})
    return {"model": {"pairs": len(xs), "r2": round(float(r2), 2)}, "points": pts,
            "note": "Estimated from Sentinel-1 radar; shown as an estimate, never used alone for advice"}


# ---------------------------------------------------------------- field: task card and farmer view (FR-SAT-12/06)


def task_card(session: Session, alert: Alert, lang: str = "en") -> dict:
    farm = session.get(Farm, alert.farm_id) if alert.farm_id else None
    zone = None
    if farm:
        pi = plot_intelligence(session, farm.id)
        bad = [z for z in (pi["zones"] or []) if z["status"] not in ("healthy", "cloudy")]
        if bad:
            zone = bad[0]
        cells = None
        if pi["grid"] and zone:
            cells = {"type": "FeatureCollection", "features": [f for f in pi["grid"]["features"]
                                                               if f["properties"]["status"] == zone["status"]]}
    else:
        cells = None
    import json

    from sqlalchemy import func

    geom = json.loads(session.scalar(select(func.ST_AsGeoJSON(func.coalesce(Farm.monitor_geom, Farm.gps)))
                                     .where(Farm.id == farm.id))) if farm else None
    t = i18n.action_text(alert, lang)
    return {
        "id": alert.id, "type": alert.item_type, "status": alert.status, "priority": alert.priority,
        "title": t["title"], "advice": t["advice"], "farm": farm.external_id if farm else None,
        "area_name": alert.area_name, "geometry": geom, "zone": zone, "zone_cells": cells,
        "where": (f"{zone['where']} of the farm · about {zone['area_ha']:.2f} ha" if zone else
                  ("whole farm" if farm else f"village {alert.area_name}")),
        "by_when": alert.due_at, "why": (alert.evidence or {}).get("summary", []),
        "data_age_days": alert.data_age_days, "stale": alert.stale,
        "scout_first": alert.stale, "geofence_m": 100,
        "village_farms": (alert.evidence or {}).get("farms", []) if not farm else [],
    }


def farmer_view(session: Session, farm_id: int, lang: str = "kn") -> dict:
    farm = session.get(Farm, farm_id)
    if farm is None:
        raise NotFound(f"farm {farm_id} not found")
    _, prog = _engine_for(session, farm)
    health = next(iter(farm_health(session, prog.code if prog else None, [farm_id])), None) if prog else None
    task = session.scalar(select(Alert).where(Alert.farm_id == farm_id, Alert.item_type == "crop",
                                              Alert.status.in_(("approved", "in_field")))
                          .order_by(Alert.severity.desc()))
    labels = []
    for lb in (health or {}).get("labels", []):
        labels.append({"label": i18n.label(lb["key"], lang), "status": lb["status"],
                       "status_text": i18n.status(lb["status"], lang)})
    stale = health["stale"] if health else True
    return {"lang": lang, "greeting": i18n.t("hello", lang), "labels": labels,
            "image_date": health["obs_date"] if health else None, "stale": stale,
            "stale_text": i18n.t("stale", lang) if stale else None,
            "task": None if task is None or task.stale else {**i18n.action_text(task, lang), "due": task.due_at},
            "footer": i18n.t("ask_expert", lang), "review_note": i18n.REVIEW_NOTE if lang == "kn" else None,
            "status_word": {s: i18n.status(s, lang) for s in ("Healthy", "Monitor", "Act")}}
