"""In-memory evaluation context for one farm on one date. Pure data: the evaluator never touches the DB,
so the same code serves live runs, simulations and unit tests."""

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class IndexPoint:
    day: date
    valid_fraction: float
    stats: dict[str, float | None]


@dataclass(frozen=True)
class Baseline:
    mean: float
    sd: float | None
    n: int


@dataclass(frozen=True)
class CohortStat:
    mean: float
    sd: float
    n: int


@dataclass(frozen=True)
class WeatherDay:
    rain_mm: float | None = None
    rh_mean: float | None = None
    t_max: float | None = None
    t_min: float | None = None


@dataclass
class FarmContext:
    farm_id: int
    as_of: date
    attrs: dict
    series: dict[str, list[IndexPoint]] = field(default_factory=dict)  # index -> usable points, ascending
    index_collection: dict[str, str] = field(default_factory=dict)  # index -> collection
    baselines: dict[tuple[str, int], Baseline] = field(default_factory=dict)  # (index, period)
    cohort: dict[tuple[str, date, str], CohortStat] = field(default_factory=dict)  # (index, day, stat)
    weather: dict[date, WeatherDay] = field(default_factory=dict)
    calendar: list[dict] = field(default_factory=list)  # crop stages for this farm's crop and region
