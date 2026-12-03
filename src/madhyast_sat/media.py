"""Photo evidence links. A photo is served only through a short-lived signed link, handed out by API responses
to signed-in users who may see it. The link works in a plain <img> tag (no bearer header needed) and stops
working after MEDIA_URL_TTL_S, so a copied or leaked link does not give lasting access."""

import hashlib
import hmac
import time

from .config import get_settings

MEDIA_URL_TTL_S = 3600


def _key() -> bytes:
    s = get_settings()
    if s.media_signing_key:
        return s.media_signing_key.get_secret_value().encode()
    if s.env in ("local", "test"):  # UAT: derive from the local sign-in secret, so nothing extra to configure
        return hashlib.sha256(b"media-link:" + s.local_jwt_secret.get_secret_value().encode()).digest()
    raise RuntimeError("set MSAT_MEDIA_SIGNING_KEY (a random value of at least 32 characters)")


def _sig(media_id: str, exp: int) -> str:
    return hmac.new(_key(), f"{media_id}.{exp}".encode(), hashlib.sha256).hexdigest()[:40]


def signed_url(media_id: str, ttl_s: int = MEDIA_URL_TTL_S, now: float | None = None) -> str:
    exp = int((now if now is not None else time.time()) + ttl_s)
    return f"/media/{media_id}?exp={exp}&sig={_sig(media_id, exp)}"


def verify(media_id: str, exp: int | None, sig: str | None, now: float | None = None) -> bool:
    if exp is None or not sig or exp < (now if now is not None else time.time()):
        return False
    return hmac.compare_digest(sig, _sig(media_id, exp))
