"""Imagery providers behind one interface. Search uses STAC; pixels are read straight from cloud-optimised
GeoTIFFs with HTTP range requests, so whole scenes are never downloaded.

planetary_computer  Microsoft Planetary Computer. No account. Short-lived SAS token per collection.
earth_search        Element 84 Earth Search on AWS Open Data. No account. Sentinel-2 only.
cdse                Copernicus Data Space Ecosystem. Free account required (username/password -> OAuth token)."""

from __future__ import annotations

import threading
import time
from datetime import UTC, date, datetime

import httpx
import pystac
from pystac_client import Client

from ..config import get_settings
from .collections import CollectionProfile


class ProviderError(RuntimeError):
    pass


class Provider:
    name: str = ""
    stac_url: str = ""
    requires_login = False

    def supports(self, profile: CollectionProfile) -> bool:
        return self.name in profile.provider_collection

    def search(self, profile: CollectionProfile, area: dict, start: date, end: date,
               max_cloud: float) -> list[pystac.Item]:
        """area: GeoJSON geometry (any shape, anywhere)."""
        query = {profile.cloud_property: {"lt": max_cloud}} if profile.cloud_property else None
        try:
            client = Client.open(self.stac_url, headers=self.headers())
            items = client.search(
                collections=[profile.provider_collection[self.name]], intersects=area,
                datetime=f"{start.isoformat()}/{end.isoformat()}T23:59:59Z", query=query, max_items=2000,
            ).item_collection()
        except Exception as e:  # network, auth, API errors all mean "try the next provider"
            raise ProviderError(f"{self.name} search failed: {e}") from e
        return list(items)

    def headers(self) -> dict:
        return {}

    def sign(self, href: str, collection: str) -> str:
        return href

    def gdal_options(self) -> dict:
        return {}


class PlanetaryComputer(Provider):
    name = "planetary_computer"
    stac_url = "https://planetarycomputer.microsoft.com/api/stac/v1"
    token_url = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{collection}"

    def __init__(self):
        self._tokens: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def headers(self) -> dict:
        key = get_settings().planetary_computer_subscription_key
        return {"Ocp-Apim-Subscription-Key": key.get_secret_value()} if key else {}

    def _token(self, collection: str) -> str:
        with self._lock:
            tok, exp = self._tokens.get(collection, ("", 0.0))
            if time.time() < exp - 300:
                return tok
            r = httpx.get(self.token_url.format(collection=collection), headers=self.headers(), timeout=30)
            r.raise_for_status()
            body = r.json()
            expiry = datetime.fromisoformat(body["msft:expiry"].replace("Z", "+00:00")).timestamp()
            self._tokens[collection] = (body["token"], expiry)
            return body["token"]

    def sign(self, href: str, collection: str) -> str:
        if "blob.core.windows.net" not in href:
            return href
        return f"{href}{'&' if '?' in href else '?'}{self._token(collection)}"


class EarthSearch(Provider):
    name = "earth_search"
    stac_url = "https://earth-search.aws.element84.com/v1"


class CDSE(Provider):
    name = "cdse"
    stac_url = "https://stac.dataspace.copernicus.eu/v1"
    requires_login = True
    token_url = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"

    def __init__(self):
        self._token: tuple[str, float] = ("", 0.0)
        self._lock = threading.Lock()

    def _bearer(self) -> str:
        s = get_settings()
        if not (s.cdse_username and s.cdse_password):
            raise ProviderError("CDSE credentials not configured (MSAT_CDSE_USERNAME / MSAT_CDSE_PASSWORD)")
        with self._lock:
            tok, exp = self._token
            if time.time() < exp - 60:
                return tok
            r = httpx.post(self.token_url, timeout=30, data={
                "grant_type": "password", "client_id": "cdse-public",
                "username": s.cdse_username, "password": s.cdse_password.get_secret_value(),
            })
            if r.status_code != 200:
                raise ProviderError(f"CDSE login failed with HTTP {r.status_code}")
            body = r.json()
            self._token = (body["access_token"], time.time() + body.get("expires_in", 600))
            return self._token[0]

    def gdal_options(self) -> dict:
        return {"GDAL_HTTP_HEADERS": f"Authorization: Bearer {self._bearer()}"}


_REGISTRY: dict[str, Provider] = {}


def get_provider(name: str) -> Provider:
    if name not in _REGISTRY:
        cls = {"planetary_computer": PlanetaryComputer, "earth_search": EarthSearch, "cdse": CDSE}.get(name)
        if cls is None:
            raise ProviderError(f"unknown provider {name}")
        _REGISTRY[name] = cls()
    return _REGISTRY[name]


def asset_scaling(item: pystac.Item, asset_key: str, provider: str, profile: CollectionProfile) -> tuple[float, float]:
    """Return (scale, offset) so that reflectance = DN * scale + offset."""
    if profile.kind != "optical":
        return 1.0, 0.0
    rb = item.assets[asset_key].extra_fields.get("raster:bands") or []
    if rb and ("scale" in rb[0] or "offset" in rb[0]):
        return float(rb[0].get("scale", 1.0)), float(rb[0].get("offset", 0.0))
    if asset_key.upper().startswith("SCL"):
        return 1.0, 0.0
    # ESA processing baseline 04.00 (Jan 2022) added a -1000 DN offset to L2A reflectance.
    baseline = str(item.properties.get("s2:processing_baseline", "00.00"))
    return 0.0001, (-0.1 if baseline >= "04.00" else 0.0)


def now_utc() -> datetime:
    return datetime.now(UTC)
