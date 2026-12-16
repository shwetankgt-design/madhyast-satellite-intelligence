"""Find new scenes and register them, region by region, anywhere on Earth.

The search area is the whole region and does not depend on farms. Providers are tried in
configured order; the first that answers wins (automatic failover)."""

import json
from datetime import date, timedelta

from shapely.geometry import mapping, shape
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..jobs.queue import enqueue
from ..logging import log
from ..models import Region, Scene
from .collections import get_profile
from .providers import ProviderError, asset_scaling, get_provider


def _canonical_assets(item, profile, provider: str) -> dict:
    out = {}
    for band, candidates in profile.bands.items():
        key = next((k for k in candidates if k in item.assets), None)
        if key:
            scale, offset = asset_scaling(item, key, provider, profile)
            out[band] = {"href": item.assets[key].href, "scale": scale, "offset": offset}
    return out


def search_area(session: Session, region: Region):
    """The whole region, whether or not it has farms yet: a farmer can be registered anywhere, any day, and the
    images must already be there. Searching stores only image metadata; pixels are read per farm.
    Simplified (~2 km, grown so nothing is cut off) because archives reject very detailed polygons."""
    full = shape(json.loads(session.scalar(select(func.ST_AsGeoJSON(Region.geom)).where(Region.code == region.code))))
    return full.simplify(0.02).buffer(0.02, join_style="mitre")


def ingest(session: Session, collection: str, start: date | None = None, end: date | None = None,
           region_code: str | None = None) -> dict:
    s = get_settings()
    profile = get_profile(collection)
    end = end or date.today()
    start = start or end - timedelta(days=s.ingest_lookback_days)
    q = select(Region).where(Region.enabled, Region.collections.any(collection))
    if region_code:
        q = q.where(Region.code == region_code)
    results = {}
    for region in session.scalars(q):
        area = search_area(session, region)
        results[region.code] = _ingest_area(session, profile, collection, area, start, end, region.max_cloud_pct)
    return {"collection": collection, "regions": results,
            "new": sum(r.get("new", 0) for r in results.values())}


def _ingest_area(session, profile, collection, area, start, end, max_cloud, *, pull_id=None,
                 auto_process=True) -> dict:
    s = get_settings()
    errors: list[str] = []
    for name in s.imagery_providers:
        provider = get_provider(name)
        if not provider.supports(profile):
            continue
        try:
            items = provider.search(profile, mapping(area), start, end, max_cloud)
        except ProviderError as e:
            log.warning("provider failed, trying next", provider=name, error=str(e))
            errors.append(str(e))
            continue
        new_ids = []
        for item in items:
            assets = _canonical_assets(item, profile, name)
            missing = set(profile.bands) - set(assets)
            if missing:
                log.warning("scene missing bands, skipped", item=item.id, missing=sorted(missing))
                continue
            props = item.properties
            stmt = insert(Scene).values(
                provider=name, collection=collection, item_id=item.id, acquired_at=item.datetime,
                platform=props.get("platform"),
                tile_id=str(props.get("s2:mgrs_tile") or props.get("sat:relative_orbit") or "") or None,
                cloud_pct=props.get(profile.cloud_property) if profile.cloud_property else None,
                footprint=f"SRID=4326;{shape(item.geometry).wkt}", assets=assets,
                properties={k: props.get(k) for k in ("proj:epsg", "proj:code", "s2:processing_baseline",
                                                      "sat:orbit_state", "s2:nodata_pixel_percentage")
                            if props.get(k) is not None},
                pull_id=pull_id,
            ).on_conflict_do_nothing(index_elements=["collection", "item_id"]).returning(Scene.id)
            sid = session.execute(stmt).scalar()
            if sid:
                new_ids.append(sid)
                if auto_process:
                    enqueue(session, "process_scene", {"scene_id": sid}, dedupe_key=f"process_scene:{sid}",
                            pull_id=pull_id)
        log.info("ingest finished", provider=name, collection=collection, found=len(items), new=len(new_ids))
        latest = max((i.datetime for i in items if i.datetime), default=None)
        return {"provider": name, "found": len(items), "new": len(new_ids), "failed_providers": errors,
                "latest_image_at": latest.isoformat() if latest else None}
    raise ProviderError(f"no provider could serve {collection}: {errors or 'none configured'}")
