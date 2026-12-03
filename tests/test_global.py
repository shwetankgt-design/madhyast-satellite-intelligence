"""The platform is not tied to one place or crop: geometry, calendars and scope work anywhere."""

from datetime import date

import pytest

from madhyast_sat.calendar import stages_on, validate_stages
from madhyast_sat.geo import check_boundary, offsets_to_lonlat, utm_epsg
from madhyast_sat.rules.context import FarmContext, IndexPoint
from madhyast_sat.rules.dsl import EngineSettings, RuleDef, RuleSetDoc
from madhyast_sat.rules.evaluator import evaluate_rule
from madhyast_sat.rules.templates import TEMPLATES

PLACES = {  # lon, lat, expected UTM EPSG
    "Shivamogga, India": (75.57, 13.93, 32643),
    "Minas Gerais, Brazil (coffee)": (-45.95, -21.25, 32723),
    "Kericho, Kenya (tea)": (35.28, -0.37, 32736),
    "Iowa, USA (maize)": (-93.6, 42.0, 32615),
    "Punjab, India (wheat)": (75.85, 30.9, 32643),
    "Mekong delta, Vietnam (rice)": (105.6, 10.0, 32648),
}


@pytest.mark.parametrize("place", PLACES)
def test_one_hectare_measures_one_hectare_anywhere(place):
    lon, lat, epsg = PLACES[place]
    assert utm_epsg(lon, lat) == epsg
    side = [(0, 0), (50, 0), (100, 0), (100, 50), (100, 100), (50, 100), (0, 100), (0, 50), (0, 0)]
    chk = check_boundary(offsets_to_lonlat(lon, lat, side))
    assert chk.status == "valid"
    assert chk.area_ha == pytest.approx(1.0, rel=0.002)


def test_calendar_wraps_year_end_and_handles_southern_hemisphere():
    india_harvest = [{"name": "harvest", "start": "11-01", "end": "02-28"}]
    assert stages_on(india_harvest, date(2027, 1, 15)) == ["harvest"]
    assert stages_on(india_harvest, date(2027, 6, 15)) == []
    brazil_coffee = [{"name": "flowering", "start": "09-01", "end": "11-30"},
                     {"name": "harvest", "start": "05-01", "end": "09-30"}]
    assert stages_on(brazil_coffee, date(2026, 9, 15)) == ["flowering", "harvest"]  # stages may overlap
    assert validate_stages([{"name": "Bad Name", "start": "13-01", "end": "02-30"}])


def _ctx(as_of, attrs, calendar=None, ndvi=None):
    series = {"NDVI": [IndexPoint(as_of, 0.9, {"mean": v}) for v in ([ndvi] if ndvi is not None else [])]}
    return FarmContext(farm_id=1, as_of=as_of, attrs={"tier": "polygon", **attrs}, series=series,
                       index_collection={"NDVI": "sentinel-2-l2a"}, calendar=calendar or [])


def _rule(scope, when=None):
    return RuleDef.model_validate({
        "code": "R-TST-01", "name": "test rule", "category": "other", "severity": 1, "scope": scope,
        "when": when or {"metric": "index.value", "index": "NDVI", "op": "<", "value": 0.5},
        "action": {"title": "check", "advice": "check the field"}})


def test_scope_by_crop_region_area_and_stage():
    coffee_br = {"crop": "coffee", "region": "sul-de-minas", "admin_names": ["Minas Gerais", "Varginha"]}
    cal = [{"name": "harvest", "start": "05-01", "end": "09-30"}]
    e = EngineSettings()
    on = date(2026, 7, 1)
    assert evaluate_rule(_rule({"crops": ["coffee"]}), _ctx(on, coffee_br, ndvi=0.3), e).status == "fired"
    assert evaluate_rule(_rule({"crops": ["tea"]}), _ctx(on, coffee_br, ndvi=0.3), e).status == "out_of_scope"
    assert evaluate_rule(_rule({"regions": ["shivamogga"]}), _ctx(on, coffee_br, ndvi=0.3), e).status \
        == "out_of_scope"
    assert evaluate_rule(_rule({"areas": ["Varginha"]}), _ctx(on, coffee_br, ndvi=0.3), e).status == "fired"
    assert evaluate_rule(_rule({"stages": ["harvest"]}), _ctx(on, coffee_br, cal, 0.3), e).status == "fired"
    assert evaluate_rule(_rule({"stages": ["harvest"]}), _ctx(date(2026, 12, 1), coffee_br, cal, 0.3), e).status \
        == "out_of_scope"
    assert evaluate_rule(_rule({"stages": ["harvest"]}), _ctx(on, coffee_br, None, 0.3), e).status == "unknown"


def test_custom_attribute_and_calendar_stage_metric():
    r = _rule({}, {"all": [
        {"metric": "farm.attr", "field": "custom.variety", "op": "in", "value": ["Catuai", "Mundo Novo"]},
        {"metric": "calendar.stage", "op": "in", "value": ["flowering"]}]})
    cal = [{"name": "flowering", "start": "09-01", "end": "11-30"}]
    c = _ctx(date(2026, 10, 1), {"custom.variety": "Catuai"}, cal)
    assert evaluate_rule(r, c, EngineSettings()).status == "fired"
    c2 = _ctx(date(2026, 10, 1), {"custom.variety": "Bourbon"}, cal)
    assert evaluate_rule(r, c2, EngineSettings()).status == "not_fired"


def test_crop_specific_canopy_threshold():
    e = EngineSettings(use_crop_canopy_threshold=True)
    tea_pin_on_road = {"crop": "tea", "crop_canopy_ndvi_min": 0.5, "canopy_ndvi": 0.2}
    assert evaluate_rule(_rule({}), _ctx(date(2026, 3, 1), tea_pin_on_road, ndvi=0.2), e).status == "out_of_scope"
    rice_after_harvest = {"crop": "rice", "crop_canopy_ndvi_min": None, "canopy_ndvi": 0.2}  # annual: no guard
    assert evaluate_rule(_rule({}), _ctx(date(2026, 3, 1), rice_after_harvest, ndvi=0.2), e).status == "fired"


@pytest.mark.parametrize("name", TEMPLATES)
def test_templates_are_valid(name):
    doc = RuleSetDoc.model_validate(TEMPLATES[name]["rule_set"])
    assert doc.rules


def test_generic_template_location_check_uses_crop_threshold():
    doc = RuleSetDoc.model_validate(TEMPLATES["generic"]["rule_set"])
    dq2 = next(r for r in doc.rules if r.code == "R-DQ-02")
    c = _ctx(date(2026, 3, 1), {"crop": "coffee", "canopy_below_crop_min": True})
    assert evaluate_rule(dq2, c, doc.engine).status == "fired"
