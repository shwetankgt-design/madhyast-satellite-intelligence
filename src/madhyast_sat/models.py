"""Relational model (PostgreSQL 16 + PostGIS 3). Rasters never live here: only scene metadata,
per-farm statistics, rules, alerts and the audit trail."""

from datetime import date, datetime

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

TS = DateTime(timezone=True)

# Workflow board stages (X-13): New -> In review -> Approved -> In field -> Verified -> Closed (or Rejected).
# Cleared / expired are closed by the rule engine when the signal goes away or is not seen again.
OPEN_ALERT_STATUSES = ("new", "in_review", "approved", "in_field", "verified")
CLOSED_ALERT_STATUSES = ("closed", "rejected", "cleared", "expired")
ITEM_TYPES = ("crop", "enrol", "dq")  # crop action, boundary walk, data fix


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------- configuration: where and what


class Region(Base):
    """An area the platform monitors: a district, a state, a country, any polygon on Earth.
    Imagery is searched over the whole region, with or without farms."""

    __tablename__ = "region"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    country: Mapped[str] = mapped_column(String(2))  # ISO 3166-1 alpha-2
    geom: Mapped[object] = mapped_column(Geometry("MULTIPOLYGON", srid=4326))
    timezone: Mapped[str] = mapped_column(String(60), default="UTC")
    collections: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=lambda: ["sentinel-2-l2a"])
    max_cloud_pct: Mapped[float] = mapped_column(Float, default=80.0)
    weather_provider: Mapped[str] = mapped_column(String(30), default="nasa_power")
    admin_levels: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list)  # e.g. district, taluk, village
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Crop(Base):
    __tablename__ = "crop"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    scientific_name: Mapped[str] = mapped_column(String(160), default="")
    crop_type: Mapped[str] = mapped_column(String(20), default="annual")  # annual | perennial | biennial
    # Median NDVI below which the mapped spot is "not this crop" (wrong GPS, water, buildings). Null = no check,
    # e.g. annual crops that are bare soil between seasons.
    canopy_ndvi_min: Mapped[float | None] = mapped_column(Float)
    description: Mapped[str] = mapped_column(Text, default="")
    # Crop profile for data checks and advice, e.g. {"density_per_ha": [370, 2700], "yield_qtl_per_ha": 20}
    profile: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class CropCalendar(Base):
    """Named crop stages for a crop, optionally per region (seasons differ by hemisphere and climate).
    stages: [{"name": "monsoon", "start": "06-01", "end": "09-30"}]; ranges may wrap the year end."""

    __tablename__ = "crop_calendar"
    id: Mapped[int] = mapped_column(primary_key=True)
    crop_code: Mapped[str] = mapped_column(ForeignKey("crop.code", ondelete="CASCADE"))
    region_code: Mapped[str | None] = mapped_column(ForeignKey("region.code", ondelete="CASCADE"))
    stages: Mapped[list] = mapped_column(JSONB, default=list)
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        UniqueConstraint("crop_code", "region_code", postgresql_nulls_not_distinct=True,
                         name="uq_crop_calendar_crop_region"),
    )


class Programme(Base):
    """A monitoring programme = which regions x which crops, with its own live rule set and approvals.
    Empty regions/crops means all."""

    __tablename__ = "programme"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    regions: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    crops: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


# ---------------------------------------------------------------- geography & people


class Country(Base):
    __tablename__ = "country"
    code: Mapped[str] = mapped_column(String(2), primary_key=True)  # ISO 3166-1 alpha-2
    name: Mapped[str] = mapped_column(String(120))


class GeoArea(Base):
    """Boundary master: 1 = state, 2 = district, 3 = village. Loaded from open boundary files (see docs)."""

    __tablename__ = "geo_area"
    id: Mapped[int] = mapped_column(primary_key=True)
    country: Mapped[str] = mapped_column(ForeignKey("country.code"))
    level: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("geo_area.id", ondelete="CASCADE"), index=True)
    geom: Mapped[object] = mapped_column(Geometry("MULTIPOLYGON", srid=4326))
    __table_args__ = (Index("ix_geo_area_lookup", "country", "level", func.lower(text("name"))),)


class AdminArea(Base):
    """Administrative hierarchy in local vocabulary: district/taluk/village in India, state/county in the US,
    province/municipality in Brazil. Level 1 is the highest level below country."""

    __tablename__ = "admin_area"
    id: Mapped[int] = mapped_column(primary_key=True)
    country: Mapped[str] = mapped_column(String(2))
    level: Mapped[int] = mapped_column(Integer)
    level_name: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(160))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("admin_area.id"))
    __table_args__ = (
        UniqueConstraint("country", "level", "name", "parent_id", postgresql_nulls_not_distinct=True,
                         name="uq_admin_area"),
    )


class Society(Base):
    """Producer organisation: FPO, cooperative, producer company, association."""

    __tablename__ = "society"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    kind: Mapped[str] = mapped_column(String(40), default="FPO")


class Farmer(Base):
    __tablename__ = "farmer"
    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    gender: Mapped[str | None] = mapped_column(String(1))
    age: Mapped[int | None]
    society_id: Mapped[int | None] = mapped_column(ForeignKey("society.id"))
    phone: Mapped[str | None] = mapped_column(String(20))
    # Data-protection law (DPDP Act 2023 in India, GDPR elsewhere): no message to a farmer without consent.
    consent_status: Mapped[str] = mapped_column(String(20), default="unknown")
    consent_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Farm(Base):
    __tablename__ = "farm"
    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(40), unique=True)
    farmer_id: Mapped[int] = mapped_column(ForeignKey("farmer.id"))
    region_code: Mapped[str | None] = mapped_column(ForeignKey("region.code"))
    crop_code: Mapped[str | None] = mapped_column(ForeignKey("crop.code"))
    admin_area_id: Mapped[int | None] = mapped_column(ForeignKey("admin_area.id"))
    # Denormalised admin chain for fast filtering and rule attributes: [{"level_name": "taluk", "name": "Sagar"}]
    admin_path: Mapped[list] = mapped_column(JSONB, default=list)
    area_ha: Mapped[float | None] = mapped_column(Float)
    plants: Mapped[int | None]
    intercrops: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    irrigation_source: Mapped[str | None] = mapped_column(String(80))
    irrigated: Mapped[bool] = mapped_column(Boolean, default=False)
    survey_status: Mapped[str] = mapped_column(String(20), default="submitted")
    attrs: Mapped[dict] = mapped_column(JSONB, default=dict)  # custom attributes, usable in rules as custom.<key>

    gps: Mapped[object | None] = mapped_column(Geometry("POINT", srid=4326))
    gps_quality: Mapped[str] = mapped_column(String(20), default="missing")  # ok | shared_point | missing
    boundary: Mapped[object | None] = mapped_column(Geometry("POLYGON", srid=4326))
    boundary_source: Mapped[str | None] = mapped_column(String(30))
    boundary_vertices: Mapped[int] = mapped_column(Integer, default=0)
    boundary_status: Mapped[str] = mapped_column(String(20), default="missing")  # valid | rejected | missing
    boundary_issues: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    boundary_area_ha: Mapped[float | None] = mapped_column(Float)

    # Geometry actually used for monitoring: the valid boundary, else a footprint around a trusted GPS pin.
    monitor_geom: Mapped[object | None] = mapped_column(Geometry("POLYGON", srid=4326))
    monitor_tier: Mapped[str] = mapped_column(String(10), default="none")  # polygon | pin | none
    monitoring_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    weather_cell_id: Mapped[str | None] = mapped_column(ForeignKey("weather_cell.id"))
    last_clear_obs: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())

    farmer: Mapped[Farmer] = relationship()
    crop: Mapped[Crop | None] = relationship()
    region: Mapped[Region | None] = relationship()

    __table_args__ = (
        Index("ix_farm_monitoring", "monitoring_enabled"),
        Index("ix_farm_region_crop", "region_code", "crop_code"),
        Index("ix_farm_admin_path", "admin_path", postgresql_using="gin"),
    )

    def admin_name(self, level_name: str) -> str | None:
        return next((a["name"] for a in self.admin_path or [] if a.get("level_name") == level_name), None)


# ---------------------------------------------------------------- imagery


class IndexDefinition(Base):
    """Configurable band maths. Expression uses band names of the collection, e.g. (B08-B04)/(B08+B04)."""

    __tablename__ = "index_definition"
    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    collection: Mapped[str] = mapped_column(String(40))
    expression: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    valid_min: Mapped[float] = mapped_column(Float, default=-1.0)
    valid_max: Mapped[float] = mapped_column(Float, default=1.0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))


class Scene(Base):
    __tablename__ = "scene"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(30))
    collection: Mapped[str] = mapped_column(String(40))
    item_id: Mapped[str] = mapped_column(String(160))
    acquired_at: Mapped[datetime] = mapped_column(TS)
    platform: Mapped[str | None] = mapped_column(String(30))
    tile_id: Mapped[str | None] = mapped_column(String(20))
    cloud_pct: Mapped[float | None] = mapped_column(Float)
    footprint: Mapped[object] = mapped_column(Geometry("GEOMETRY", srid=4326))
    assets: Mapped[dict] = mapped_column(JSONB)
    properties: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="discovered")
    status_reason: Mapped[str | None] = mapped_column(Text)
    farms_processed: Mapped[int] = mapped_column(Integer, default=0)
    discovered_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(TS)
    pull_id: Mapped[int | None] = mapped_column(ForeignKey("data_pull.id", ondelete="SET NULL"))  # first found by
    __table_args__ = (
        UniqueConstraint("collection", "item_id"),
        Index("ix_scene_acquired", "acquired_at"),
    )


class FarmObservation(Base):
    __tablename__ = "farm_observation"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farm.id", ondelete="CASCADE"))
    scene_id: Mapped[int] = mapped_column(ForeignKey("scene.id", ondelete="CASCADE"))
    obs_date: Mapped[date] = mapped_column(Date)
    collection: Mapped[str] = mapped_column(String(40))
    farm_pixels: Mapped[int]
    valid_pixels: Mapped[int]
    valid_fraction: Mapped[float] = mapped_column(Float)
    usable: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    __table_args__ = (
        UniqueConstraint("farm_id", "scene_id"),
        # overlapping tiles of one pass must not count twice (persist / cohort statistics)
        UniqueConstraint("farm_id", "obs_date", "collection", name="uq_obs_farm_date_collection"),
        Index("ix_obs_farm_date", "farm_id", "obs_date"),
    )


class FarmIndexStat(Base):
    __tablename__ = "farm_index_stat"
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("farm_observation.id", ondelete="CASCADE"), primary_key=True
    )
    index_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    farm_id: Mapped[int] = mapped_column(Integer)
    obs_date: Mapped[date] = mapped_column(Date)
    mean: Mapped[float | None] = mapped_column(Float)
    median: Mapped[float | None] = mapped_column(Float)
    sd: Mapped[float | None] = mapped_column(Float)
    p10: Mapped[float | None] = mapped_column(Float)
    p90: Mapped[float | None] = mapped_column(Float)
    min: Mapped[float | None] = mapped_column(Float)
    max: Mapped[float | None] = mapped_column(Float)
    __table_args__ = (Index("ix_stat_farm_index_date", "farm_id", "index_code", "obs_date"),)


class FarmBaseline(Base):
    """Farm's own normal for an index in a season period (default 16-day bins of day-of-year)."""

    __tablename__ = "farm_baseline"
    farm_id: Mapped[int] = mapped_column(ForeignKey("farm.id", ondelete="CASCADE"), primary_key=True)
    index_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    period: Mapped[int] = mapped_column(Integer, primary_key=True)
    mean: Mapped[float] = mapped_column(Float)
    sd: Mapped[float | None] = mapped_column(Float)
    n: Mapped[int]
    computed_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class WeatherCell(Base):
    __tablename__ = "weather_cell"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    provider: Mapped[str] = mapped_column(String(30))


class WeatherDaily(Base):
    __tablename__ = "weather_daily"
    cell_id: Mapped[str] = mapped_column(ForeignKey("weather_cell.id"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    rain_mm: Mapped[float | None] = mapped_column(Float)
    rh_mean: Mapped[float | None] = mapped_column(Float)
    t_max: Mapped[float | None] = mapped_column(Float)
    t_min: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(30))


# ---------------------------------------------------------------- rules & governance


class RuleSet(Base):
    """Versioned unit of approval. Lifecycle: draft -> in_review -> approved -> live -> retired."""

    __tablename__ = "rule_set"
    id: Mapped[int] = mapped_column(primary_key=True)
    programme_code: Mapped[str] = mapped_column(ForeignKey("programme.code"))
    label: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="draft")
    description: Mapped[str] = mapped_column(Text, default="")
    engine: Mapped[dict] = mapped_column(JSONB, default=dict)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("rule_set.id"))
    change_note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(TS)
    activated_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    activated_at: Mapped[datetime | None] = mapped_column(TS)
    retired_at: Mapped[datetime | None] = mapped_column(TS)

    rules: Mapped[list["RuleSetRule"]] = relationship(
        back_populates="rule_set", cascade="all, delete-orphan", order_by="RuleSetRule.code"
    )
    approvals: Mapped[list["RuleSetApproval"]] = relationship(cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("status in ('draft','in_review','approved','live','retired')", name="ck_rule_set_status"),
        UniqueConstraint("programme_code", "label", name="uq_rule_set_programme_label"),
        # one live rule set per programme
        Index("uq_rule_set_live_per_programme", "programme_code", unique=True,
              postgresql_where=text("status = 'live'")),
    )


class RuleSetRule(Base):
    __tablename__ = "rule_set_rule"
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_set_id: Mapped[int] = mapped_column(ForeignKey("rule_set.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(20))
    definition: Mapped[dict] = mapped_column(JSONB)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())
    rule_set: Mapped[RuleSet] = relationship(back_populates="rules")
    __table_args__ = (UniqueConstraint("rule_set_id", "code"),)


class RuleSetApproval(Base):
    __tablename__ = "rule_set_approval"
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_set_id: Mapped[int] = mapped_column(ForeignKey("rule_set.id", ondelete="CASCADE"))
    approver_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    decision: Mapped[str] = mapped_column(String(10))  # approve | reject
    comment: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    __table_args__ = (UniqueConstraint("rule_set_id", "approver_id"),)


class RuleRun(Base):
    __tablename__ = "rule_run"
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_set_id: Mapped[int] = mapped_column(ForeignKey("rule_set.id"))
    as_of: Mapped[date] = mapped_column(Date)
    trigger: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    farms_evaluated: Mapped[int] = mapped_column(Integer, default=0)
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)


# ---------------------------------------------------------------- alerts & field work


class Alert(Base):
    """A work item on the workflow board: a crop action from a satellite rule, a boundary-walk request or a data
    fix. Village-level items (e.g. walk every farm in a village) have no farm_id but an area_name."""

    __tablename__ = "alert"
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int | None] = mapped_column(ForeignKey("farm.id", ondelete="CASCADE"))
    item_type: Mapped[str] = mapped_column(String(10), default="crop")
    area_name: Mapped[str | None] = mapped_column(String(160))
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    data_age_days: Mapped[int | None] = mapped_column(Integer)
    stale: Mapped[bool] = mapped_column(Boolean, default=False)
    escalation_level: Mapped[int] = mapped_column(Integer, default=0)  # 0 none, 1 FPO manager, 2 agronomy lead
    programme_code: Mapped[str] = mapped_column(ForeignKey("programme.code"))
    rule_code: Mapped[str] = mapped_column(String(20))
    rule_set_id: Mapped[int] = mapped_column(ForeignKey("rule_set.id"))
    category: Mapped[str] = mapped_column(String(20))
    severity: Mapped[int]
    priority: Mapped[str] = mapped_column(String(10))
    confidence: Mapped[str] = mapped_column(String(10), default="high")
    status: Mapped[str] = mapped_column(String(20), default="new")
    title: Mapped[str] = mapped_column(String(200))
    advice: Mapped[str] = mapped_column(Text)
    obs_date: Mapped[date | None] = mapped_column(Date)
    first_fired_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    clear_streak: Mapped[int] = mapped_column(Integer, default=0)
    evidence: Mapped[dict] = mapped_column(JSONB)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    due_at: Mapped[datetime | None] = mapped_column(TS)
    closed_at: Mapped[datetime | None] = mapped_column(TS)
    close_reason: Mapped[str | None] = mapped_column(Text)

    farm: Mapped[Farm | None] = relationship()
    events: Mapped[list["AlertEvent"]] = relationship(order_by="AlertEvent.id", cascade="all, delete-orphan")

    __table_args__ = (
        # At most one open alert per farm and rule: re-detections update it instead of piling up.
        Index(
            "uq_alert_open_per_farm_rule",
            "farm_id",
            "programme_code",
            "rule_code",
            unique=True,
            postgresql_where=text("status in ('new','in_review','approved','in_field','verified')"),
        ),
        Index("ix_alert_status", "status"),
        CheckConstraint("item_type in ('crop','enrol','dq')", name="ck_alert_item_type"),
    )


class AlertEvent(Base):
    __tablename__ = "alert_event"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alert.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    actor_label: Mapped[str] = mapped_column(String(80))
    event: Mapped[str] = mapped_column(String(40))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSONB, default=dict)


class FieldValidation(Base):
    """LRP ground truth for an alert. Drives rule precision."""

    __tablename__ = "field_validation"
    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alert.id", ondelete="CASCADE"))
    validator_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    outcome: Mapped[str] = mapped_column(String(20))  # confirmed | partial | not_found
    observed_at: Mapped[datetime] = mapped_column(TS)
    notes: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[object | None] = mapped_column(Geometry("POINT", srid=4326))
    photos: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    distance_m: Mapped[float | None] = mapped_column(Float)  # from the farm, at the moment of the check
    geofence_ok: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    __table_args__ = (CheckConstraint("outcome in ('confirmed','partial','not_found')", name="ck_validation_outcome"),)


class FarmCellGrid(Base):
    """10 m cell values inside the farm for one observation (FR-SAT-08). Cell centres are in the scene CRS so cells
    match across dates; the API converts them to map squares."""

    __tablename__ = "farm_cell_grid"
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("farm_observation.id", ondelete="CASCADE"), primary_key=True)
    farm_id: Mapped[int] = mapped_column(Integer, index=True)
    obs_date: Mapped[date] = mapped_column(Date)
    crs: Mapped[str] = mapped_column(String(20))
    res_m: Mapped[float] = mapped_column(Float)
    cells: Mapped[list] = mapped_column(JSONB)  # [[x, y, clear(0/1)], ...]
    values: Mapped[dict] = mapped_column(JSONB)  # {"NDVI": [v | null, ...], ...} aligned with cells


class Media(Base):
    """Photo evidence from the field app. Stored on local disk for UAT (cloud storage in production)."""

    __tablename__ = "media"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    content_type: Mapped[str] = mapped_column(String(40))
    size_bytes: Mapped[int]
    path: Mapped[str] = mapped_column(Text)
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alert.id", ondelete="SET NULL"))
    lon: Mapped[float | None] = mapped_column(Float)
    lat: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class ScoutingReport(Base):
    """A problem an LRP found while scouting, with or without an alert. Drives rule recall."""

    __tablename__ = "scouting_report"
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farm.id", ondelete="CASCADE"))
    rule_code: Mapped[str] = mapped_column(String(20))
    reporter_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    observed_at: Mapped[datetime] = mapped_column(TS)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Notification(Base):
    """Transactional outbox: written in the same transaction as the alert, sent by the dispatcher."""

    __tablename__ = "notification"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alert.id", ondelete="SET NULL"))
    channel: Mapped[str] = mapped_column(String(20))
    recipient: Mapped[str] = mapped_column(String(160))
    template: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(TS)
    __table_args__ = (Index("ix_notification_pending", "status", postgresql_where=text("status = 'pending'")),)


# ---------------------------------------------------------------- platform


class AppUser(Base):
    __tablename__ = "app_user"
    id: Mapped[int] = mapped_column(primary_key=True)
    subject: Mapped[str] = mapped_column(String(200), unique=True)  # IdP subject claim
    email: Mapped[str | None] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(160), default="")
    phone: Mapped[str | None] = mapped_column(String(20))
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list)
    territory: Mapped[dict] = mapped_column(JSONB, default=dict)  # {"regions": [...], "areas": ["Sagar", ...]}
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    last_seen_at: Mapped[datetime | None] = mapped_column(TS)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    actor_label: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(60))
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    request_id: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (Index("ix_audit_entity", "entity", "entity_id"),)


class Job(Base):
    """Postgres-backed work queue (FOR UPDATE SKIP LOCKED). No extra broker to run or secure."""

    __tablename__ = "job"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    run_after: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
    locked_by: Mapped[str | None] = mapped_column(String(80))
    locked_at: Mapped[datetime | None] = mapped_column(TS)
    last_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    pull_id: Mapped[int | None] = mapped_column(ForeignKey("data_pull.id", ondelete="SET NULL"), index=True)
    __table_args__ = (
        Index("ix_job_claim", "status", "run_after", "priority"),
        Index(
            "uq_job_dedupe_active",
            "dedupe_key",
            unique=True,
            postgresql_where=text("status in ('queued','running') and dedupe_key is not null"),
        ),
    )


PULL_ACTIVE = ("queued", "searching", "processing")
PULL_DONE = ("completed", "partial", "failed", "cancelled")


class DataPull(Base):
    """One request for imagery (by a person or the scheduler): the unit an operator plans, watches, cancels and
    audits. It fans out into search chunks (region x time window) and then process jobs, all linked by pull_id,
    so every scene and farm value can be traced back to the pull that brought it in."""

    __tablename__ = "data_pull"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    collection: Mapped[str] = mapped_column(String(40))
    region_code: Mapped[str | None] = mapped_column(String(40))  # None = every enabled region
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    mode: Mapped[str] = mapped_column(String(20))  # range | incremental
    trigger: Mapped[str] = mapped_column(String(20))  # manual | schedule | api
    reason: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[dict] = mapped_column(JSONB, default=dict)  # max_cloud, auto_process, evaluate_after
    status: Mapped[str] = mapped_column(String(20), default="queued")
    chunks_total: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id", ondelete="SET NULL"))
    requested_label: Mapped[str] = mapped_column(String(160), default="system")
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(TS)
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    __table_args__ = (
        CheckConstraint("start_date <= end_date", name="ck_data_pull_window"),
        CheckConstraint("status in ('queued','searching','processing','completed','partial','failed','cancelled')",
                        name="ck_data_pull_status"),
        Index("ix_data_pull_active", "collection", "status"),
    )


class IngestWatermark(Base):
    """How far the archive has been searched without a gap, per sensor and region: drives catch-up pulls and the
    data freshness SLA."""

    __tablename__ = "ingest_watermark"
    collection: Mapped[str] = mapped_column(String(40), primary_key=True)
    region_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    covered_through: Mapped[date] = mapped_column(Date)
    latest_image_at: Mapped[datetime | None] = mapped_column(TS)
    last_success_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    last_pull_id: Mapped[int | None] = mapped_column(BigInteger)


class Schedule(Base):
    """Cron schedules, editable through the API. Cloud Scheduler only calls `scheduler tick`."""

    __tablename__ = "schedule"
    name: Mapped[str] = mapped_column(String(60), primary_key=True)
    cron: Mapped[str] = mapped_column(String(60))
    job_kind: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(TS)
    last_run_at: Mapped[datetime | None] = mapped_column(TS)
