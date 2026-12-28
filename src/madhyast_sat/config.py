"""Runtime configuration. Every value can be set by environment variable (prefix MSAT_) or .env file."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MSAT_", env_file=".env", extra="ignore")

    env: Literal["local", "test", "staging", "production"] = "local"
    log_level: str = "INFO"

    # Database
    database_url: str = "postgresql+psycopg://madhyast@localhost:5432/madhyast"
    db_pool_size: int = 10

    # Auth: "oidc" verifies tokens from an identity provider (Google Identity Platform, Azure AD, Keycloak).
    # "local" signs HS256 tokens with a shared secret and is refused outside local/test.
    auth_mode: Literal["oidc", "local"] = "local"
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_jwks_url: str | None = None
    local_jwt_secret: SecretStr = SecretStr("change-me-local-only")
    # Team share site (madhyast-share): only partner users may sign in or call the API. Set MSAT_SHARE_ONLY=true there.
    share_only: bool = False
    # Hosted UAT: test-user sign-in also needs this shared code (header X-UAT-Code). Unset = not required.
    uat_access_code: SecretStr | None = None
    service_token_audience: str | None = None  # Cloud Scheduler OIDC audience for /internal endpoints
    # The Madhyast Field Android app (Capacitor) calls the API from these WebView origins.
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost", "https://localhost",
                                                             "capacitor://localhost"])

    # Imagery providers, tried in order. planetary_computer and earth_search need no login.
    imagery_providers: list[str] = Field(default_factory=lambda: ["planetary_computer", "earth_search"])
    ingest_lookback_days: int = 10
    planetary_computer_subscription_key: SecretStr | None = None  # optional, raises rate limits
    cdse_username: str | None = None
    cdse_password: SecretStr | None = None
    earthdata_token: SecretStr | None = None  # NASA Earthdata, needed only for NISAR

    # Processing
    edge_buffer_m: float = 5.0
    min_farm_pixels: int = 8
    cluster_size_m: int = 2560
    scl_mask_dilate_px: int = 2

    # Weather
    weather_provider: Literal["nasa_power"] = "nasa_power"
    weather_cell_deg: float = 0.5

    # Photo evidence (UAT: local disk; production: a cloud storage bucket mounted or synced here)
    media_dir: str = "media"
    media_signing_key: SecretStr | None = None  # signs short-lived photo links; required in staging/production
    max_photo_bytes: int = 6_000_000

    # Governance
    rule_approvals_required: int = 2
    calibration_review_precision: float = 0.65

    # Jobs
    job_visibility_timeout_s: int = 1800
    worker_poll_interval_s: float = 2.0

    # Notifications
    notify_channels_enabled: list[str] = Field(default_factory=lambda: ["log"])
    whatsapp_phone_number_id: str | None = None
    whatsapp_access_token: SecretStr | None = None
    whatsapp_api_version: str = "v21.0"
    webhook_url: str | None = None
    webhook_secret: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
