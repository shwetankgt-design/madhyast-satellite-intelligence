"""Rule definition language.

A rule is JSON, stored per rule set and validated by these models. Conditions are combined with
`all` / `any` / `not` and each leaf names a metric from the catalogue in `metrics.py`.

Example (Koleroga):
    {"all": [
        {"metric": "index.delta", "index": "NDRE", "window_days": 10, "op": "<=", "value": -0.06},
        {"metric": "weather.count_days", "field": "rh_mean", "cmp_op": ">", "cmp_value": 90,
         "window_days": 10, "op": ">=", "value": 3}
    ]}
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, field_validator, model_validator

Op = Literal["<", "<=", ">", ">=", "==", "!=", "between", "in", "not_in"]
Stat = Literal["mean", "median", "p10", "p90", "min", "max"]
WeatherField = Literal["rain_mm", "rh_mean", "t_max", "t_min"]
Channel = Literal["lrp_app", "whatsapp_lrp", "whatsapp_farmer", "webhook", "log"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class _Condition(_Strict):
    op: Op
    value: float | int | bool | str | list[Any]
    label: str | None = None
    persist: int | None = Field(
        default=None, ge=2, le=10, description="Condition must hold on this many most recent usable observations"
    )

    @model_validator(mode="after")
    def _check_value(self):
        if self.op == "between":
            if not (isinstance(self.value, list) and len(self.value) == 2):
                raise ValueError("'between' needs value [low, high]")
        elif self.op in ("in", "not_in"):
            if not isinstance(self.value, list):
                raise ValueError(f"'{self.op}' needs a list value")
        elif isinstance(self.value, list):
            raise ValueError(f"'{self.op}' needs a single value")
        if self.persist and not self.metric.startswith("index."):  # type: ignore[attr-defined]
            raise ValueError("persist is only allowed on index.* metrics")
        return self


class IndexValue(_Condition):
    metric: Literal["index.value"]
    index: str
    stat: Stat = "mean"


class IndexDelta(_Condition):
    metric: Literal["index.delta"]
    index: str
    stat: Stat = "mean"
    window_days: int = Field(ge=3, le=120)
    tolerance_days: int = Field(default=6, ge=0, le=30)


class IndexZSelf(_Condition):
    metric: Literal["index.z_self"]
    index: str
    stat: Stat = "mean"


class IndexZCohort(_Condition):
    metric: Literal["index.z_cohort"]
    index: str
    stat: Stat = "mean"


class IndexSlope(_Condition):
    metric: Literal["index.slope"]
    index: str
    stat: Stat = "mean"
    window_days: int = Field(ge=10, le=365)


class WeatherSum(_Condition):
    metric: Literal["weather.sum"]
    field: WeatherField
    window_days: int = Field(ge=1, le=120)


class WeatherMean(_Condition):
    metric: Literal["weather.mean"]
    field: WeatherField
    window_days: int = Field(ge=1, le=120)


class WeatherCountDays(_Condition):
    metric: Literal["weather.count_days"]
    field: WeatherField
    cmp_op: Literal["<", "<=", ">", ">="]
    cmp_value: float
    window_days: int = Field(ge=1, le=120)


class WeatherDrySpell(_Condition):
    metric: Literal["weather.dry_spell"]
    threshold_mm: float = 1.0


class FarmAttr(_Condition):
    metric: Literal["farm.attr"]
    field: str


class DataAge(_Condition):
    metric: Literal["data.age_days"]
    collection: str | None = None


class DataValidObs(_Condition):
    metric: Literal["data.valid_obs"]
    window_days: int = Field(ge=1, le=365)
    collection: str | None = None


class CalendarMonth(_Condition):
    metric: Literal["calendar.month"]


class CalendarStage(_Condition):
    """Current crop stage(s) from the crop calendar of the farm's crop and region, e.g. ["monsoon", "harvest"]."""

    metric: Literal["calendar.stage"]


CONDITION_TYPES = (
    IndexValue,
    IndexDelta,
    IndexZSelf,
    IndexZCohort,
    IndexSlope,
    WeatherSum,
    WeatherMean,
    WeatherCountDays,
    WeatherDrySpell,
    FarmAttr,
    DataAge,
    DataValidObs,
    CalendarMonth,
    CalendarStage,
)


class AllNode(_Strict):
    all: list[Node] = Field(min_length=1)


class AnyNode(_Strict):
    any: list[Node] = Field(min_length=1)


class NotNode(_Strict):
    not_: Node = Field(alias="not")


def _node_tag(v: Any) -> str | None:
    if isinstance(v, dict):
        for key in ("all", "any", "not"):
            if key in v:
                return key
        return v.get("metric")
    if isinstance(v, AllNode):
        return "all"
    if isinstance(v, AnyNode):
        return "any"
    if isinstance(v, NotNode):
        return "not"
    return getattr(v, "metric", None)


Node = Annotated[
    Union[
        Annotated[AllNode, Tag("all")],
        Annotated[AnyNode, Tag("any")],
        Annotated[NotNode, Tag("not")],
        *[Annotated[t, Tag(t.model_fields["metric"].annotation.__args__[0])] for t in CONDITION_TYPES],  # type: ignore[misc]
    ],
    Discriminator(_node_tag),
]

AllNode.model_rebuild()
AnyNode.model_rebuild()
NotNode.model_rebuild()


class Scope(_Strict):
    crops: list[str] | None = Field(default=None, description="Crop codes; null = every crop in the programme")
    regions: list[str] | None = Field(default=None, description="Region codes; null = every region")
    areas: list[str] | None = Field(default=None, description="Admin area names at any level (taluk, county, ...)")
    stages: list[str] | None = Field(default=None, description="Crop-calendar stages when the rule runs")
    months: list[int] | None = Field(default=None, description="Calendar months (1-12) when the rule runs")
    tiers: list[Literal["polygon", "pin"]] = Field(default_factory=lambda: ["polygon", "pin"])
    require: Node | None = Field(default=None, description="Farm/calendar pre-condition, e.g. no irrigation")
    min_valid_fraction: float = Field(default=0.6, ge=0, le=1)
    max_data_age_days: int = Field(default=20, ge=1, le=365)

    @field_validator("months")
    @classmethod
    def _months(cls, v):
        if v and any(m < 1 or m > 12 for m in v):
            raise ValueError("months must be 1-12")
        return v


class Fallback(_Strict):
    """Evaluated when optical data is older than `after_data_age_days` (monsoon cloud)."""

    after_data_age_days: int = Field(ge=1, le=365)
    when: Node
    confidence: Literal["low", "medium"] = "low"
    note: str = ""


class Translation(_Strict):
    title: str = Field(min_length=1, max_length=200)
    advice: str = Field(min_length=1)


class Action(_Strict):
    title: str = Field(min_length=3, max_length=200)
    advice: str = Field(min_length=3)
    priority: Literal["low", "medium", "high"] = "medium"
    due_days: int = Field(default=7, ge=0, le=90)
    channels: list[Channel] = Field(default_factory=lambda: ["lrp_app"])
    template: str = "crop_alert_v1"
    translations: dict[str, Translation] = Field(
        default_factory=dict, description="Farmer-language text by ISO code, e.g. {'kn': {...}} for Kannada")


class Lifecycle(_Strict):
    cooldown_days: int = Field(default=14, ge=0, le=365)
    clear_after_evaluations: int = Field(default=2, ge=1, le=20)
    clear_when: Node | None = None
    expire_after_days: int = Field(default=30, ge=1, le=365)
    escalate_after_occurrences: int | None = Field(default=3, ge=2, le=50)


class RuleDef(_Strict):
    code: str = Field(pattern=r"^R-[A-Z]{2,5}-\d{2}$")
    name: str = Field(min_length=3, max_length=120)
    description: str = ""
    category: Literal["disease", "nutrient", "water", "drainage", "harvest", "data_quality", "other"]
    severity: int = Field(ge=1, le=3)
    enabled: bool = True
    scope: Scope = Field(default_factory=Scope)
    when: Node
    fallback: Fallback | None = None
    action: Action
    lifecycle: Lifecycle = Field(default_factory=Lifecycle)


class EngineSettings(_Strict):
    baseline_period_days: int = Field(default=16, ge=5, le=60)
    min_baseline_n: int = Field(default=3, ge=1)
    min_sd: float = Field(default=0.01, gt=0, description="Floor for SD in z-scores, avoids explosive z on flat series")
    cohort_fields: list[str] = Field(default_factory=lambda: ["region", "crop", "irrigated"])
    min_cohort_size: int = Field(default=5, ge=2)
    # New engine settings default to "off" so existing rule sets behave exactly as approved.
    min_canopy_ndvi: float | None = Field(
        default=None, ge=0, le=1,
        description="Crop rules skip farms whose recent median NDVI is below this: the mapped spot is not crop "
                    "canopy (wrong GPS, water, buildings). Data-quality rules still run.")
    use_crop_canopy_threshold: bool = Field(
        default=False, description="Use each crop's own canopy_ndvi_min (crop library) instead of min_canopy_ndvi")
    stale_after_days: int = Field(default=12, ge=10, le=15,
                                  description="FR-SAT-14: older data makes an item 'scout first' and needs approval")
    weather_max_lag_days: int = Field(default=4, ge=0, le=15)
    weather_min_coverage: float = Field(default=0.8, ge=0, le=1)


class RuleSetDoc(_Strict):
    engine: EngineSettings = Field(default_factory=EngineSettings)
    rules: list[RuleDef]

    @model_validator(mode="after")
    def _unique(self):
        codes = [r.code for r in self.rules]
        dupes = {c for c in codes if codes.count(c) > 1}
        if dupes:
            raise ValueError(f"duplicate rule codes: {sorted(dupes)}")
        return self


def iter_conditions(node: Any):
    """Yield every leaf condition in a node tree."""
    if node is None:
        return
    if isinstance(node, AllNode):
        for c in node.all:
            yield from iter_conditions(c)
    elif isinstance(node, AnyNode):
        for c in node.any:
            yield from iter_conditions(c)
    elif isinstance(node, NotNode):
        yield from iter_conditions(node.not_)
    else:
        yield node


def rule_conditions(rule: RuleDef):
    fallback = rule.fallback.when if rule.fallback else None
    for node in (rule.when, rule.scope.require, rule.lifecycle.clear_when, fallback):
        yield from iter_conditions(node)


def attr_known(name: str, known_attrs: set[str]) -> bool:
    return name in known_attrs or (name.startswith("custom.") and len(name) > 7)


def semantic_errors(doc: RuleSetDoc, known_indices: set[str], known_attrs: set[str],
                    known_crops: set[str] | None = None, known_regions: set[str] | None = None,
                    known_stages: set[str] | None = None) -> list[str]:
    """Checks that need the database: indices, attributes, crops, regions and stages exist."""
    errors: list[str] = []
    for f in doc.engine.cohort_fields:
        if not attr_known(f, known_attrs):
            errors.append(f"engine.cohort_fields: unknown farm attribute '{f}'")
    for rule in doc.rules:
        sc = rule.scope
        for label, values, known in (("crop", sc.crops, known_crops), ("region", sc.regions, known_regions),
                                     ("stage", sc.stages, known_stages)):
            for v in values or []:
                if known is not None and v not in known:
                    errors.append(f"{rule.code}: unknown {label} '{v}'")
        for c in rule_conditions(rule):
            idx = getattr(c, "index", None)
            if idx and idx not in known_indices:
                errors.append(f"{rule.code}: unknown or disabled index '{idx}'")
            if isinstance(c, FarmAttr) and not attr_known(c.field, known_attrs):
                errors.append(f"{rule.code}: unknown farm attribute '{c.field}'")
    return errors


def json_schema() -> dict:
    """JSON Schema of a rule, for the rule builder UI."""
    return RuleDef.model_json_schema(by_alias=True)
