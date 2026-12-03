"""Collection profiles: canonical band names and how each provider names its assets.
Index expressions are written against canonical names (B03, B08, vh ...) so providers are interchangeable."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CollectionProfile:
    key: str
    kind: str  # optical | sar
    bands: dict[str, tuple[str, ...]]  # canonical -> candidate asset keys across providers
    provider_collection: dict[str, str]
    mask_band: str | None = None
    mask_invalid: frozenset[int] = field(default_factory=frozenset)
    resolution_m: float = 10.0
    snap_m: float = 60.0  # snap read windows so 10/20/60 m bands align exactly
    cloud_property: str | None = None


# SCL classes treated as not clear: 0 no data, 1 saturated, 3 cloud shadow, 8/9 cloud, 10 cirrus, 11 snow
SENTINEL_2 = CollectionProfile(
    key="sentinel-2-l2a",
    kind="optical",
    bands={
        "B02": ("B02", "blue", "B02_10m"),
        "B03": ("B03", "green", "B03_10m"),
        "B04": ("B04", "red", "B04_10m"),
        "B05": ("B05", "rededge1", "B05_20m"),
        "B08": ("B08", "nir", "B08_10m"),
        "B8A": ("B8A", "nir08", "B8A_20m"),
        "B11": ("B11", "swir16", "B11_20m"),
        "B12": ("B12", "swir22", "B12_20m"),
        "SCL": ("SCL", "scl", "SCL_20m"),
    },
    provider_collection={
        "planetary_computer": "sentinel-2-l2a",
        "earth_search": "sentinel-2-c1-l2a",
        "cdse": "sentinel-2-l2a",
    },
    mask_band="SCL",
    mask_invalid=frozenset({0, 1, 3, 8, 9, 10, 11}),
    cloud_property="eo:cloud_cover",
)

SENTINEL_1_RTC = CollectionProfile(
    key="sentinel-1-rtc",
    kind="sar",
    bands={"vv": ("vv",), "vh": ("vh",)},
    provider_collection={"planetary_computer": "sentinel-1-rtc"},
    snap_m=10.0,
)

PROFILES = {p.key: p for p in (SENTINEL_2, SENTINEL_1_RTC)}


def get_profile(key: str) -> CollectionProfile:
    if key not in PROFILES:
        raise KeyError(f"unknown collection {key}; known: {sorted(PROFILES)}")
    return PROFILES[key]


def data_bands(profile: CollectionProfile) -> set[str]:
    return {b for b in profile.bands if b != profile.mask_band}
