"""Authentication (OIDC JWT, or local HS256 for development) and role-based access control.
Identity comes from the token; roles come from the app_user table, so access is managed in one place."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import AppUser

ROLES = ("admin", "agronomist", "fpo_manager", "rule_author", "rule_approver", "analyst", "field_officer",
         "data_manager", "viewer", "service", "partner")

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "viewer": {"farms:read", "alerts:read", "config:read"},
    # Team share-link role: no permissions, only the Plot and Outlook tabs (screens below).
    "partner": {"config:read"},  # region and crop reference lists the console shell loads
    "analyst": {"farms:read", "alerts:read", "alerts:write", "rules:read", "scenes:read", "calibration:read",
                "rules:simulate", "pipeline:run", "config:read"},
    "field_officer": {"farms:read", "farms:write", "alerts:read", "alerts:write", "validations:write",
                      "boundaries:write", "config:read"},
    # Agronomy lead: reviews and approves board items (FR-AI-01), receives second-level escalations.
    "agronomist": {"farms:read", "alerts:read", "alerts:write", "alerts:approve", "rules:read", "rules:simulate",
                   "scenes:read", "calibration:read", "config:read", "pipeline:run"},
    # FPO / society manager: first escalation level for overdue field work in their territory.
    "fpo_manager": {"farms:read", "alerts:read", "alerts:write", "config:read", "calibration:read"},
    # farms:import (bulk GeoJSON load) is kept from field officers: one call can overwrite thousands of records.
    "data_manager": {"farms:read", "farms:write", "farms:import", "boundaries:write", "config:read", "scenes:read",
                     "alerts:read"},
    "rule_author": {"rules:read", "rules:write", "rules:simulate", "indices:write", "farms:read", "alerts:read",
                    "calibration:read", "scenes:read", "config:read", "calendars:write"},
    "rule_approver": {"rules:read", "rules:approve", "rules:activate", "rules:simulate", "farms:read", "alerts:approve",
                      "alerts:read", "calibration:read", "scenes:read", "config:read"},
    "service": {"pipeline:run", "scheduler:tick"},
    "admin": {"*"},
}

# Console tabs each role may open (ids match the web console routes). A user with several roles gets the union.
# "*" = every tab. The console hides everything else and refuses to open it by address.
ROLE_SCREENS: dict[str, list[str]] = {
    "admin": ["*"],
    "agronomist": ["today", "coverage", "farmers", "registry", "exceptions", "command", "plot", "outlook", "workflow",
                   "field-preview", "calibration", "requirements", "pipeline"],
    "fpo_manager": ["today", "farmers", "exceptions", "command", "plot", "outlook", "workflow"],
    "analyst": ["today", "farmers", "exceptions", "command", "plot", "outlook", "pipeline", "datapull",
                "calibration", "rules"],
    "rule_author": ["rules", "calibration"],
    "rule_approver": ["rules", "calibration"],
    "data_manager": ["coverage", "farmers", "registry"],
    "field_officer": ["workflow"],
    "viewer": ["today", "farmers", "exceptions", "command", "plot", "outlook"],
    "partner": ["plot", "outlook"],
}


def screens_for(roles) -> list[str]:
    out: list[str] = []
    for r in roles or []:
        out += [x for x in ROLE_SCREENS.get(r, []) if x not in out]
    return ["*"] if "*" in out else out


# Roles limited to their own territory (see scope.py). A user who also holds an office role is not limited.
SCOPED_ROLES = {"field_officer", "fpo_manager"}
# Placeholder secrets that ship in code or examples; local tokens signed with them could be forged by anyone.
_KNOWN_LOCAL_SECRETS = {"change-me-local-only", "replace-with-a-long-random-string"}

_bearer = HTTPBearer(auto_error=False)


def permissions_for(roles) -> list[str]:
    return sorted(set().union(*(ROLE_PERMISSIONS.get(r, set()) for r in roles))) if roles else []


@dataclass(frozen=True)
class Principal:
    user_id: int
    subject: str
    name: str
    roles: tuple[str, ...]
    areas: tuple[str, ...] = ()
    regions: tuple[str, ...] = ()

    @property
    def scoped(self) -> bool:
        return bool(self.roles) and set(self.roles) <= SCOPED_ROLES

    def can(self, permission: str) -> bool:
        return any("*" in ROLE_PERMISSIONS.get(r, ()) or permission in ROLE_PERMISSIONS.get(r, ()) for r in self.roles)

    @property
    def label(self) -> str:
        return self.name or self.subject


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600)


def _local_secret() -> str:
    """Local (HS256) signing secret. Refused outside local/test, and refused when it is a published placeholder
    or too short, because then anyone could mint an admin token."""
    s = get_settings()
    if s.env not in ("local", "test"):
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "local auth is disabled outside local/test")
    secret = s.local_jwt_secret.get_secret_value()
    if s.env != "test" and (secret in _KNOWN_LOCAL_SECRETS or len(secret) < 32):
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            "set MSAT_LOCAL_JWT_SECRET to a random value of at least 32 characters")
    return secret


def decode_token(token: str) -> dict:
    s = get_settings()
    if s.auth_mode == "local":
        return jwt.decode(token, _local_secret(), algorithms=["HS256"], audience="madhyast")
    if not (s.oidc_jwks_url and s.oidc_issuer and s.oidc_audience):
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "OIDC is not configured")
    key = _jwks_client(s.oidc_jwks_url).get_signing_key_from_jwt(token).key
    return jwt.decode(token, key, algorithms=["RS256", "ES256"], audience=s.oidc_audience, issuer=s.oidc_issuer)


def issue_local_token(subject: str, name: str = "", email: str | None = None, hours: int = 12) -> str:
    secret = _local_secret()
    now = datetime.now(UTC)
    claims = {"sub": subject, "name": name, "email": email, "aud": "madhyast", "iat": now,
              "exp": now + timedelta(hours=hours)}
    return jwt.encode(claims, secret, algorithm="HS256")


def resolve_user(session: Session, claims: dict) -> AppUser:
    user = session.scalar(select(AppUser).where(AppUser.subject == claims["sub"]))
    if user is None:
        user = AppUser(subject=claims["sub"], email=claims.get("email"), name=claims.get("name") or "",
                       roles=["viewer"])
        session.add(user)
    user.last_seen_at = datetime.now(UTC)
    session.flush()
    return user


def get_session(request: Request):
    from .db import new_session

    session = new_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def current_principal(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_session),
) -> Principal:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token",
                            headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = decode_token(creds.credentials)
    except jwt.PyJWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"invalid token: {e}",
                            headers={"WWW-Authenticate": "Bearer"}) from e
    user = resolve_user(session, claims)
    if not user.active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "user is deactivated")
    t = user.territory or {}
    p = Principal(user.id, user.subject, user.name, tuple(user.roles), tuple(t.get("areas") or ()),
                  tuple(t.get("regions") or ()))
    # A token from the main site is valid on the share site too (same signing key), so refuse it here.
    if get_settings().share_only and set(p.roles) != {"partner"}:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "this site is only for the team share link")
    request.state.principal = p
    return p


def require(permission: str):
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if not p.can(permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"missing permission {permission}")
        return p

    return dep


def require_any(permission: str, *screen_ids: str):
    """Allows a user with the permission, or with one of the console tabs that shows the same data."""
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        have = screens_for(p.roles)
        if p.can(permission) or set(screen_ids) & set(have):
            return p
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"missing permission {permission}")

    return dep


def require_screen(*screen_ids: str):
    """Data behind a console tab is served only to users who have that tab (or one of them)."""
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        have = screens_for(p.roles)
        if "*" not in have and not set(screen_ids) & set(have):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "your role does not include this part of the console")
        return p

    return dep
