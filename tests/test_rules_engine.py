"""Pure rule-engine tests: DSL validation, metrics, three-valued logic, persistence, fallback, scope."""

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from madhyast_sat.rules.context import CohortStat, FarmContext, IndexPoint, WeatherDay
from madhyast_sat.rules.defaults import ARECANUT_SHIVAMOGGA_CALENDAR, RULE_SET_V2026_2
from madhyast_sat.rules.dsl import EngineSettings, RuleDef, RuleSetDoc
from madhyast_sat.rules.evaluator import evaluate_rule, summarize

ENGINE = EngineSettings(min_canopy_ndvi=0.45)
AS_OF = date(2026, 7, 20)
RULES = {r["code"]: r for r in RULE_SET_V2026_2["rules"]}


def ctx(series=None, weather=None, cohort=None, attrs=None, as_of=AS_OF, calendar=None):
    return FarmContext(
        farm_id=1, as_of=as_of,
        attrs={"crop": "arecanut", "region": "shivamogga", "taluk": "Sagar", "admin_names": ["Shivamogga", "Sagar"],
               "tier": "polygon", "irrigated": False, **(attrs or {})},
        series=series or {}, index_collection={"NDRE": "sentinel-2-l2a", "GNDVI": "sentinel-2-l2a",
                                               "NDMI": "sentinel-2-l2a", "NDVI": "sentinel-2-l2a"},
        cohort=cohort or {}, weather=weather or {},
        calendar=ARECANUT_SHIVAMOGGA_CALENDAR if calendar is None else calendar,
    )


def pts(index_values: list[tuple[int, float]], vf=0.9):
    return [IndexPoint(AS_OF - timedelta(days=d), vf, {"mean": v}) for d, v in sorted(index_values, reverse=True)]


def humid(days=10, rh=95.0, rain=30.0, end=AS_OF):
    return {end - timedelta(days=i): WeatherDay(rain_mm=rain, rh_mean=rh) for i in range(days)}


def rule(code):
    return RuleDef.model_validate(RULES[code])


# ---------------------------------------------------------------- DSL

def test_default_rule_set_is_valid():
    doc = RuleSetDoc.model_validate(RULE_SET_V2026_2)
    assert {r.code for r in doc.rules} >= {"R-KOL-02", "R-NUT-01", "R-WAT-03", "R-DRN-04", "R-YLD-05", "R-HRV-06"}


@pytest.mark.parametrize("bad", [
    {"metric": "index.value", "index": "NDVI", "op": "between", "value": 0.3},
    {"metric": "index.value", "index": "NDVI", "op": "in", "value": 0.3},
    {"metric": "weather.sum", "field": "rain_mm", "window_days": 7, "op": ">=", "value": 10, "persist": 3},
    {"metric": "no.such.metric", "op": ">", "value": 1},
    {"metric": "index.value", "index": "NDVI", "op": "~=", "value": 1},
    {"metric": "index.value", "index": "NDVI", "op": ">", "value": 1, "typo_field": 1},
])
def test_invalid_conditions_rejected(bad):
    with pytest.raises(ValidationError):
        RuleDef.model_validate({**RULES["R-NUT-01"], "when": bad})


def test_duplicate_codes_rejected():
    with pytest.raises(ValidationError):
        RuleSetDoc.model_validate({"rules": [RULES["R-NUT-01"], RULES["R-NUT-01"]]})


def test_rule_round_trips_through_json():
    r = rule("R-WAT-03")
    again = RuleDef.model_validate(r.model_dump(mode="json", by_alias=True, exclude_none=True))
    assert again == r


# ---------------------------------------------------------------- Koleroga (delta + weather)

def test_koleroga_fires_on_red_edge_drop_in_wet_spell():
    c = ctx(series={"NDRE": pts([(0, 0.30), (10, 0.38)])}, weather=humid())
    o = evaluate_rule(rule("R-KOL-02"), c, ENGINE)
    assert o.status == "fired" and o.confidence == "high"
    assert any("NDRE change over 10 days: -0.08" in s for s in summarize(o.trace))


def test_koleroga_not_fired_when_dry():
    c = ctx(series={"NDRE": pts([(0, 0.30), (10, 0.38)])}, weather=humid(rh=70))
    assert evaluate_rule(rule("R-KOL-02"), c, ENGINE).status == "not_fired"


def test_unknown_when_weather_missing_never_fires():
    c = ctx(series={"NDRE": pts([(0, 0.30), (10, 0.38)])})
    o = evaluate_rule(rule("R-KOL-02"), c, ENGINE)
    assert o.status == "unknown"


def test_out_of_season_is_out_of_scope():
    c = ctx(series={"NDRE": pts([(0, 0.30), (10, 0.38)])}, weather=humid(), as_of=date(2026, 12, 1))
    assert evaluate_rule(rule("R-KOL-02"), c, ENGINE).status == "out_of_scope"


def test_fallback_runs_when_optical_is_stale():
    c = ctx(series={"NDRE": pts([(30, 0.30), (40, 0.38)])}, weather=humid(days=10, rh=96, rain=40))
    o = evaluate_rule(rule("R-KOL-02"), c, ENGINE)
    assert o.status == "fired" and o.used_fallback and o.confidence == "low"


def test_low_valid_fraction_points_are_ignored():
    # cloudy points do not count, so optical data is "stale" and only the weather fallback may fire (low confidence)
    c = ctx(series={"NDRE": pts([(0, 0.30), (10, 0.38)], vf=0.3)}, weather=humid())
    o = evaluate_rule(rule("R-KOL-02"), c, ENGINE)
    assert o.used_fallback and o.confidence == "low"
    assert not any("NDRE" in s for s in summarize(o.trace))


# ---------------------------------------------------------------- persistence + cohort

def _cohort(index, days, mean=0.6, sd=0.02, n=12):
    return {(index, AS_OF - timedelta(days=d), "mean"): CohortStat(mean, sd, n) for d in days}


def test_persist_requires_consecutive_observations():
    r = rule("R-NUT-01").model_copy(update={"scope": rule("R-NUT-01").scope.model_copy(update={"stages": None})})
    low = ctx(series={"GNDVI": pts([(0, 0.5), (5, 0.5), (10, 0.5)])}, cohort=_cohort("GNDVI", [0, 5, 10]))
    assert evaluate_rule(r, low, ENGINE).status == "fired"
    recovered = ctx(series={"GNDVI": pts([(0, 0.5), (5, 0.6), (10, 0.5)])}, cohort=_cohort("GNDVI", [0, 5, 10]))
    assert evaluate_rule(r, recovered, ENGINE).status == "not_fired"
    too_few = ctx(series={"GNDVI": pts([(0, 0.5), (5, 0.5)])}, cohort=_cohort("GNDVI", [0, 5]))
    assert evaluate_rule(r, too_few, ENGINE).status == "unknown"


def test_small_cohort_is_unknown():
    r = rule("R-NUT-01").model_copy(update={"scope": rule("R-NUT-01").scope.model_copy(update={"stages": None})})
    c = ctx(series={"GNDVI": pts([(0, 0.5), (5, 0.5), (10, 0.5)])}, cohort=_cohort("GNDVI", [0, 5, 10], n=3))
    assert evaluate_rule(r, c, ENGINE).status == "unknown"


def test_any_is_true_when_one_branch_true_even_if_other_unknown():
    # water stress: z_self unknown (no baseline) but z_cohort low, and a long dry spell
    as_of = date(2026, 1, 20)
    series = {"NDMI": [IndexPoint(as_of, 0.9, {"mean": 0.1})]}
    cohort = {("NDMI", as_of, "mean"): CohortStat(0.3, 0.05, 10)}
    weather = {as_of - timedelta(days=i): WeatherDay(rain_mm=0.0, rh_mean=60) for i in range(20)}
    o = evaluate_rule(rule("R-WAT-03"), ctx(series=series, cohort=cohort, weather=weather, as_of=as_of), ENGINE)
    assert o.status == "fired"


def test_scope_require_uses_farm_attributes():
    d = {**RULES["R-WAT-03"], "scope": {**RULES["R-WAT-03"]["scope"],
                                       "require": {"metric": "farm.attr", "field": "irrigated", "op": "==",
                                                   "value": False}}}
    r = RuleDef.model_validate(d)
    o = evaluate_rule(r, ctx(attrs={"irrigated": True}, as_of=date(2026, 1, 20)), ENGINE)
    assert o.status == "out_of_scope"


def test_slope_detects_decline():
    r = rule("R-YLD-05")
    series = {
        "GNDVI": pts([(d, 0.6 - 0.002 * (90 - d)) for d in range(0, 91, 10)]),
        "NDRE": pts([(0, 0.2), (10, 0.2), (20, 0.2)]),
    }
    cohort = _cohort("NDRE", [0, 10, 20], mean=0.3, sd=0.05)
    o = evaluate_rule(r, ctx(series=series, cohort=cohort), ENGINE)
    assert o.status == "fired"


def test_crop_rules_skip_locations_without_canopy_but_dq_rule_fires():
    c = ctx(series={"NDRE": pts([(0, 0.30), (10, 0.38)])}, weather=humid(), attrs={"canopy_ndvi": 0.05})
    o = evaluate_rule(rule("R-KOL-02"), c, ENGINE)
    assert o.status == "out_of_scope" and "does not show arecanut canopy" in o.reason
    assert evaluate_rule(rule("R-DQ-02"), c, ENGINE).status == "fired"


def test_no_data_age_reads_as_words():
    o = evaluate_rule(rule("R-DQ-01"), ctx(), ENGINE)
    assert o.status == "fired" and "no clear image on record" in summarize(o.trace)[0]


def test_stored_rule_keeps_explicit_null_off_switches():
    from madhyast_sat.rules.governance import to_stored

    r = rule("R-DQ-02")
    assert r.lifecycle.escalate_after_occurrences is None
    again = RuleDef.model_validate(to_stored(r))
    assert again.lifecycle.escalate_after_occurrences is None and again == r
