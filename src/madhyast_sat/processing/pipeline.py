"""Scene -> per-farm index statistics.

For each scene: pick monitored farms inside the footprint, group them into ~2.5 km clusters, read only those
windows from the COGs (HTTP range reads), convert DN to reflectance, mask cloud/shadow from SCL (dilated),
compute every enabled index for the collection, and store mean/median/sd/p10/p90/min/max per farm."""

import math
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import numpy as np
import rasterio
from affine import Affine
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds
from shapely import wkb
from shapely.ops import transform
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import NotFound
from ..ingest.collections import CollectionProfile, get_profile
from ..ingest.providers import get_provider
from ..jobs.queue import enqueue
from ..logging import log
from ..models import Farm, FarmCellGrid, FarmIndexStat, FarmObservation, IndexDefinition, Scene
from ..rules.runner import too_old_for_live_run
from . import expressions

GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.TIF,.tiff,.jp2",
    "GDAL_HTTP_MULTIRANGE": "YES",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_HTTP_MAX_RETRY": "4",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "VSI_CACHE": "TRUE",
}
EVALUATE_DELAY_S = 900


def _dilate(mask: np.ndarray, px: int) -> np.ndarray:
    out = mask.copy()
    for _ in range(px):
        m = out.copy()
        m[1:, :] |= out[:-1, :]
        m[:-1, :] |= out[1:, :]
        m[:, 1:] |= out[:, :-1]
        m[:, :-1] |= out[:, 1:]
        out = m
    return out


def _stats(values: np.ndarray) -> dict:
    if values.size == 0:
        return dict.fromkeys(("mean", "median", "sd", "p10", "p90", "min", "max"))
    p10, med, p90 = np.percentile(values, [10, 50, 90])
    return {"mean": float(values.mean()), "median": float(med), "sd": float(values.std()), "p10": float(p10),
            "p90": float(p90), "min": float(values.min()), "max": float(values.max())}


class SceneReader:
    def __init__(self, scene: Scene, profile: CollectionProfile):
        self.scene = scene
        self.profile = profile
        self.provider = get_provider(scene.provider)
        self.collection_id = profile.provider_collection[scene.provider]
        self._ds: dict[str, rasterio.io.DatasetReader] = {}

    def open(self, band: str):
        if band not in self._ds:
            href = self.provider.sign(self.scene.assets[band]["href"], self.collection_id)
            self._ds[band] = rasterio.open(href)
        return self._ds[band]

    def close(self):
        for ds in self._ds.values():
            ds.close()

    def crs(self):
        first = next(b for b in self.profile.bands if b != self.profile.mask_band)
        return self.open(first).crs

    def grid(self, bounds) -> tuple[tuple[float, float, float, float], Affine, tuple[int, int]]:
        """Snap bounds to the band grid so every band's window lines up pixel for pixel."""
        ref = self.open(next(b for b in self.profile.bands if b != self.profile.mask_band))
        x0, y0, snap, res = ref.transform.c, ref.transform.f, self.profile.snap_m, self.profile.resolution_m
        minx = x0 + math.floor((bounds[0] - x0) / snap) * snap
        maxx = x0 + math.ceil((bounds[2] - x0) / snap) * snap
        maxy = y0 - math.floor((y0 - bounds[3]) / snap) * snap
        miny = y0 - math.ceil((y0 - bounds[1]) / snap) * snap
        shape = (round((maxy - miny) / res), round((maxx - minx) / res))
        return (minx, miny, maxx, maxy), Affine(res, 0, minx, 0, -res, maxy), shape

    def read(self, band: str, bounds, shape, categorical: bool = False) -> np.ndarray:
        ds = self.open(band)
        arr = ds.read(1, window=from_bounds(*bounds, transform=ds.transform), out_shape=shape, boundless=True,
                      fill_value=0, resampling=Resampling.nearest if categorical else Resampling.bilinear)
        if categorical:
            return arr
        meta = self.scene.assets[band]
        out = arr.astype("float32")
        nodata = (arr == 0) | ~np.isfinite(out)
        if self.profile.kind == "sar":
            nodata |= out <= 0
        out = out * meta.get("scale", 1.0) + meta.get("offset", 0.0)
        out[nodata] = np.nan
        return out


def process_scene(session: Session, scene_id: int, farm_ids: list[int] | None = None) -> dict:
    """Process a scene for every monitored farm in it, or only `farm_ids` (backfill for a new/re-walked farm)."""
    s = get_settings()
    scene = session.get(Scene, scene_id, with_for_update=True)
    if scene is None:
        raise NotFound(f"scene {scene_id}")
    profile = get_profile(scene.collection)
    indices = list(session.scalars(
        select(IndexDefinition).where(IndexDefinition.enabled, IndexDefinition.collection == scene.collection)
    ))
    if not indices:
        scene.status, scene.status_reason = "skipped", "no enabled index for this collection"
        return {"skipped": scene.status_reason}

    q = (select(Farm.id, func.ST_AsBinary(Farm.monitor_geom))
         .where(Farm.monitoring_enabled, func.ST_Intersects(
             Farm.monitor_geom, select(Scene.footprint).where(Scene.id == scene.id).scalar_subquery())))
    if farm_ids:
        q = q.where(Farm.id.in_(farm_ids))
    farms = session.execute(q).all()
    if farm_ids and not farms:
        return {"skipped": "farm not in this scene"}
    if not farms:
        scene.status, scene.status_reason, scene.processed_at = "skipped", "no monitored farm in footprint", \
            datetime.now(UTC)
        return {"skipped": scene.status_reason}

    needed = set().union(*(expressions.bands_used(i.expression) for i in indices))
    previous_status = scene.status
    scene.status = "processing"
    session.flush()
    reader = SceneReader(scene, profile)
    obs_date = scene.acquired_at.date()
    written = usable = 0
    timer = defaultdict(float)
    crs_code = None
    try:
        with rasterio.Env(**GDAL_ENV, **reader.provider.gdal_options()):
            t0 = time.perf_counter()
            crs = reader.crs()
            crs_code = crs.to_string()
            to_scene = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
            timer["open"] += time.perf_counter() - t0
            geoms = {fid: transform(to_scene, wkb.loads(bytes(g))) for fid, g in farms}
            clusters: dict[tuple[int, int], list[int]] = defaultdict(list)
            for fid, g in geoms.items():
                c = g.centroid
                clusters[(int(c.x // s.cluster_size_m), int(c.y // s.cluster_size_m))].append(fid)

            for fids in clusters.values():
                xs = [geoms[f].bounds for f in fids]
                pad = 3 * profile.resolution_m
                bounds = (min(b[0] for b in xs) - pad, min(b[1] for b in xs) - pad,
                          max(b[2] for b in xs) + pad, max(b[3] for b in xs) + pad)
                t0 = time.perf_counter()
                bounds, out_transform, shape = reader.grid(bounds)
                bands = {b: reader.read(b, bounds, shape) for b in needed}
                t1 = time.perf_counter()
                clear = np.ones(shape, dtype=bool)
                if profile.mask_band:
                    scl = reader.read(profile.mask_band, bounds, shape, categorical=True)
                    clear = ~_dilate(np.isin(scl, list(profile.mask_invalid)), s.scl_mask_dilate_px)
                for arr in bands.values():
                    clear &= np.isfinite(arr)
                t2 = time.perf_counter()
                idx_arrays = {}
                for d in indices:
                    a = expressions.evaluate(d.expression, bands)
                    a[(a < d.valid_min) | (a > d.valid_max)] = np.nan
                    idx_arrays[d.code] = a
                t3 = time.perf_counter()
                timer["read"] += t1 - t0
                timer["mask"] += t2 - t1
                timer["index"] += t3 - t2

                t4 = time.perf_counter()
                for fid in fids:
                    farm_mask = _farm_mask(geoms[fid], out_transform, shape, s.edge_buffer_m, s.min_farm_pixels)
                    farm_px = int(farm_mask.sum())
                    valid = farm_mask & clear
                    valid_px = int(valid.sum())
                    vf = valid_px / farm_px if farm_px else 0.0
                    if not _claim_observation(session, fid, obs_date, scene, valid_px):
                        continue
                    obs = FarmObservation(farm_id=fid, scene_id=scene.id, obs_date=obs_date,
                                          collection=scene.collection, farm_pixels=farm_px, valid_pixels=valid_px,
                                          valid_fraction=round(vf, 4), usable=valid_px >= s.min_farm_pixels)
                    session.add(obs)
                    session.flush()
                    if obs.usable:
                        usable += 1
                        for code, a in idx_arrays.items():
                            vals = a[valid & np.isfinite(a)]
                            session.add(FarmIndexStat(observation_id=obs.id, index_code=code, farm_id=fid,
                                                      obs_date=obs_date, **_stats(vals)))
                        if profile.kind == "optical":
                            session.execute(
                                Farm.__table__.update().where(Farm.id == fid)
                                .where((Farm.last_clear_obs.is_(None)) | (Farm.last_clear_obs < obs_date))
                                .values(last_clear_obs=obs_date)
                            )
                    if valid_px:
                        session.add(_cell_grid(obs, farm_mask, valid, idx_arrays, out_transform, crs_code,
                                               profile.resolution_m))
                    written += 1
                timer["farms"] += time.perf_counter() - t4
    finally:
        reader.close()

    scene.properties = {**(scene.properties or {}), "steps": [
        {"name": "Find image", "detail": f"STAC catalogue ({scene.provider})", "seconds": None},
        {"name": "Open image", "detail": f"cloud-optimised GeoTIFF, {crs_code}", "seconds": round(timer["open"], 2)},
        {"name": "Read farm windows", "detail": f"{len(needed)} bands, 10 m, HTTP range reads",
         "seconds": round(timer["read"], 2)},
        {"name": "Mask clouds and shadows",
         "detail": "SCL classes + 2 px buffer" if profile.mask_band else "radar: no cloud mask",
         "seconds": round(timer["mask"], 2)},
        {"name": "Compute indices", "detail": ", ".join(i.code for i in indices), "seconds": round(timer["index"], 2)},
        {"name": "Farm and cell statistics", "detail": f"{written} farms, 10 m cells",
         "seconds": round(timer["farms"], 2)},
    ]}

    if farm_ids:  # backfill: leave the scene's own bookkeeping as it was
        scene.status = previous_status if previous_status != "processing" else "processed"
        return {"farms": written, "usable": usable, "obs_date": obs_date.isoformat(), "backfill": True}
    scene.status, scene.processed_at, scene.farms_processed = "processed", datetime.now(UTC), written
    scene.status_reason = f"{usable} of {written} farms usable"
    # Rules run only for recent images; historical backfills feed baselines and trends, not today's board.
    if usable and not too_old_for_live_run(obs_date):
        enqueue(session, "evaluate_rules", {"as_of": obs_date.isoformat(), "trigger": f"scene:{scene.id}"},
                dedupe_key=f"evaluate_rules:{obs_date.isoformat()}", delay_s=EVALUATE_DELAY_S)
    log.info("scene processed", scene_id=scene.id, item=scene.item_id, farms=written, usable=usable)
    return {"farms": written, "usable": usable, "obs_date": obs_date.isoformat()}


def _cell_grid(obs, farm_mask, valid, idx_arrays, out_transform, crs_code, res) -> FarmCellGrid:
    """Per-cell values inside the farm (FR-SAT-08). Cells keyed by their centre in scene CRS metres."""
    rows, cols = np.nonzero(farm_mask)
    xs = out_transform.c + (cols + 0.5) * out_transform.a
    ys = out_transform.f + (rows + 0.5) * out_transform.e
    cells = [[round(float(x), 1), round(float(y), 1), int(valid[r, c])] for x, y, r, c in zip(xs, ys, rows, cols,
                                                                                              strict=True)]
    values = {}
    for code, a in idx_arrays.items():
        v = a[rows, cols]
        ok = valid[rows, cols] & np.isfinite(v)
        values[code] = [round(float(x), 4) if k else None for x, k in zip(v, ok, strict=True)]
    return FarmCellGrid(observation_id=obs.id, farm_id=obs.farm_id, obs_date=obs.obs_date, crs=crs_code,
                        res_m=res, cells=cells, values=values)


def _claim_observation(session: Session, farm_id: int, obs_date, scene: Scene, valid_px: int) -> bool:
    """One observation per farm, date and collection. Overlapping tiles of the same pass compete; the one with
    more clear pixels wins. An advisory lock serialises workers processing sibling tiles at the same time."""
    session.execute(text("select pg_advisory_xact_lock(:k)"), {"k": farm_id})
    existing = session.scalar(
        select(FarmObservation).where(FarmObservation.farm_id == farm_id, FarmObservation.obs_date == obs_date,
                                      FarmObservation.collection == scene.collection)
    )
    if existing is None:
        return True
    if existing.scene_id != scene.id and existing.valid_pixels >= valid_px:
        return False
    session.execute(delete(FarmObservation).where(FarmObservation.id == existing.id))
    session.flush()
    return True


def _farm_mask(geom, out_transform, shape, edge_buffer_m: float, min_px: int) -> np.ndarray:
    """Pixels inside the farm, excluding a thin edge so neighbouring land does not leak in.
    Falls back to the full outline for small farms where the inner buffer leaves too few pixels."""
    inner = geom.buffer(-edge_buffer_m) if edge_buffer_m else geom
    for g in (inner, geom):
        if g.is_empty:
            continue
        m = geometry_mask([g], out_shape=shape, transform=out_transform, invert=True, all_touched=False)
        if m.sum() >= min_px or g is geom:
            if m.sum() == 0:  # farm smaller than a pixel: take the pixels it touches
                m = geometry_mask([geom], out_shape=shape, transform=out_transform, invert=True, all_touched=True)
            return m
    return np.zeros(shape, dtype=bool)


def backfill_farm(session: Session, farm_id: int, days: int = 120) -> dict:
    """A farm that was just registered or re-walked missed the images already held. Read them for this farm only,
    then re-run the rules for it. "skipped" is included: those had no farm in them until now."""
    since = datetime.now(UTC) - timedelta(days=days)
    scene_ids = list(session.scalars(
        select(Scene.id).where(Scene.status.in_(("discovered", "processed", "skipped")), Scene.acquired_at >= since,
                               func.ST_Intersects(Scene.footprint, select(Farm.monitor_geom)
                                                  .where(Farm.id == farm_id).scalar_subquery()))
        .order_by(Scene.acquired_at)))
    for sid in scene_ids:
        enqueue(session, "process_scene", {"scene_id": sid, "farm_ids": [farm_id]},
                dedupe_key=f"process_scene:{sid}:farm:{farm_id}")
    enqueue(session, "evaluate_rules", {"farm_ids": [farm_id], "trigger": f"backfill:{farm_id}"},
            dedupe_key=f"evaluate_rules:farm:{farm_id}", delay_s=120, priority=-1)
    return {"scenes": len(scene_ids)}


def recent_unprocessed(session: Session, days: int = 30) -> list[int]:
    since = datetime.now(UTC) - timedelta(days=days)
    return list(session.scalars(select(Scene.id).where(Scene.status == "discovered", Scene.acquired_at >= since)))
