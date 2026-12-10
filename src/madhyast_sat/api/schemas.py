from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from ..security import ROLES


class Page(BaseModel):
    limit: int = Field(50, ge=1, le=500)
    offset: int = Field(0, ge=0)


class CreateRuleSet(BaseModel):
    programme: str
    label: str = Field(pattern=r"^v\d+(\.\d+)*[a-z0-9.-]*$", examples=["v2026.3"])
    template: str | None = Field(None, description="Start from a template instead of the live set")
    from_id: int | None = Field(None, description="Clone from this set; default is the live set")
    change_note: str = Field(min_length=5)


class Review(BaseModel):
    decision: Literal["approve", "reject"]
    comment: str = ""


class SubmitBody(BaseModel):
    change_note: str = ""


class SimulateBody(BaseModel):
    start: date
    end: date
    farm_ids: list[int] | None = None
    step_days: int = Field(7, ge=1, le=31)


class TestRuleBody(BaseModel):
    rule: dict
    farm_id: int
    as_of: date
    rule_set_id: int | None = Field(None, description="Engine settings from this set; default live")


class IndexBody(BaseModel):
    name: str
    collection: str
    expression: str
    description: str = ""
    valid_min: float = -1.0
    valid_max: float = 1.0
    enabled: bool = True


class ExpressionCheck(BaseModel):
    collection: str
    expression: str


class AlertAction(BaseModel):
    note: str = ""
    assignee_id: int | None = None


class ValidationBody(BaseModel):
    outcome: Literal["confirmed", "partial", "not_found"]
    observed_at: datetime
    notes: str = ""
    lon: float | None = Field(None, ge=-180, le=180)
    lat: float | None = Field(None, ge=-90, le=90)
    photos: list[str] = Field(default_factory=list, max_length=10)


class ScoutingBody(BaseModel):
    rule_code: str = Field(pattern=r"^R-[A-Z]{2,5}-\d{2}$")
    observed_at: datetime
    notes: str = ""


class BoundaryBody(BaseModel):
    coordinates: list[tuple[float, float]] = Field(min_length=3, max_length=2000, description="[lon, lat] pairs")
    source: Literal["walked", "digitised", "survey_offsets"] = "walked"


class IngestBody(BaseModel):
    collection: Literal["sentinel-2-l2a", "sentinel-1-rtc"] = "sentinel-2-l2a"
    region: str | None = Field(None, description="One region; default all enabled regions")
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def _window(self):
        if self.start and self.end and self.start > self.end:
            raise ValueError("start must not be after end")
        if self.start and self.end and (self.end - self.start).days > 400:
            raise ValueError("pull at most 400 days at a time")
        return self


class PullBody(BaseModel):
    collection: Literal["sentinel-2-l2a", "sentinel-1-rtc"] = "sentinel-2-l2a"
    region: str | None = Field(None, description="One region; default every enabled region")
    mode: Literal["range", "incremental"] = Field("range", description="incremental: from the watermark to today")
    start: date | None = None
    end: date | None = None
    max_cloud: float | None = Field(None, ge=0, le=100, description="Override the region's cloud limit (%)")
    auto_process: bool = Field(True, description="Queue processing for each new image")
    evaluate_after: bool = Field(True, description="Run rules when the pull finishes (recent windows only)")
    reason: str = Field("", max_length=500)

    @model_validator(mode="after")
    def _window(self):
        if self.mode == "range" and (self.start is None or self.end is None):
            raise ValueError("a date-range pull needs start and end")
        if self.start and self.end and self.start > self.end:
            raise ValueError("start must not be after end")
        if self.start and self.end and (self.end - self.start).days >= 400:
            raise ValueError("pull at most 400 days at a time")
        return self


class EvaluateBody(BaseModel):
    programme: str | None = Field(None, description="One programme; default every live programme")
    as_of: date | None = None
    farm_ids: list[int] | None = None


class ScheduleBody(BaseModel):
    cron: str | None = None
    enabled: bool | None = None
    payload: dict | None = None

    @field_validator("cron")
    @classmethod
    def _cron(cls, v):
        from croniter import croniter

        if v is not None and not croniter.is_valid(v):
            raise ValueError("invalid cron expression")
        return v


class UserPatch(BaseModel):
    roles: list[str] | None = None
    territory: dict | None = None
    active: bool | None = None
    phone: str | None = Field(None, pattern=r"^\+\d{8,15}$")
    name: str | None = None

    @field_validator("roles")
    @classmethod
    def _roles(cls, v):
        bad = set(v or []) - set(ROLES)
        if bad:
            raise ValueError(f"unknown roles {sorted(bad)}; allowed {list(ROLES)}")
        return v


class RegionBody(BaseModel):
    name: str | None = None
    country: str | None = Field(None, pattern=r"^[A-Z]{2}$")
    geometry: dict | None = Field(None, description="GeoJSON Polygon or MultiPolygon, lon/lat")
    timezone: str | None = None
    collections: list[str] | None = None
    max_cloud_pct: float | None = Field(None, ge=0, le=100)
    weather_provider: Literal["nasa_power"] | None = None
    admin_levels: list[str] | None = Field(None, description="Local level names top-down, e.g. state, county")
    enabled: bool | None = None


class CropBody(BaseModel):
    name: str | None = None
    scientific_name: str | None = None
    crop_type: Literal["annual", "perennial", "biennial"] | None = None
    canopy_ndvi_min: float | None = Field(None, ge=0, le=1)
    description: str | None = None


class Stage(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    start: str = Field(pattern=r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$", examples=["06-01"])
    end: str = Field(pattern=r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$", examples=["09-30"])


class CalendarBody(BaseModel):
    stages: list[Stage] = Field(min_length=1, max_length=40)


class ProgrammeBody(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,39}$")
    name: str = Field(min_length=3)
    description: str = ""
    regions: list[str] = Field(default_factory=list, description="Region codes; empty = all")
    crops: list[str] = Field(default_factory=list, description="Crop codes; empty = all")
    template: str | None = "generic"
    clone_from_rule_set: int | None = None


class ProgrammePatch(BaseModel):
    name: str | None = None
    regions: list[str] | None = None
    crops: list[str] | None = None
    enabled: bool | None = None
