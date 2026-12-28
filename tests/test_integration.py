"""End-to-end behaviour against a real PostGIS database: governance, alert lifecycle, queue, API security."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import box
from sqlalchemy import select

from madhyast_sat.errors import Conflict, Forbidden, Invalid
from madhyast_sat.models import (
    Alert,
    AppUser,
    Farm,
    Farmer,
    FarmIndexStat,
    FarmObservation,
    Job,
    Notification,
    RuleRun,
    RuleSet,
    Scene,
    WeatherCell,
    WeatherDaily,
)
from madhyast_sat.rules import governance
from madhyast_sat.rules.runner import run_evaluation, simulate
from madhyast_sat.security import Principal
from madhyast_sat.seed import seed_areca, seed_config

PROG = "areca-shivamogga"

AS_OF = date(2026, 7, 20)


def user(db, subject, roles, areas=None, regions=None):
    u = AppUser(subject=subject, name=subject, roles=roles,
                territory={"areas": areas or [], "regions": regions or []})
    db.add(u)
    db.flush()
    return Principal(u.id, subject, subject, tuple(roles), tuple(areas or ()), tuple(regions or ()))


def make_farm(db, n, cell, region="shivamogga", crop="arecanut", x0=75.0, y0=14.2,
              path=({"level": 1, "level_name": "district", "name": "Shivamogga"},
                    {"level": 2, "level_name": "taluk", "name": "Sagar"})):
    farmer = Farmer(external_id=f"T-{region}-{n}", name=f"Farmer {n}")
    db.add(farmer)
    db.flush()
    geom = from_shape(box(x0 + n * 0.001, y0, x0 + 0.0005 + n * 0.001, y0 + 0.0005), srid=4326)
    f = Farm(external_id=f"T-{region}-{n}", farmer_id=farmer.id, region_code=region, crop_code=crop,
             admin_path=list(path), monitor_geom=geom, monitor_tier="polygon", monitoring_enabled=True,
             weather_cell_id=cell.id, intercrops=[], attrs={}, boundary_issues=[])
    db.add(f)
    db.flush()
    return f


def add_obs(db, farm, scene, day, ndre):
    o = FarmObservation(farm_id=farm.id, scene_id=scene.id, obs_date=day, collection="sentinel-2-l2a",
                        farm_pixels=40, valid_pixels=40, valid_fraction=1.0, usable=True)
    db.add(o)
    db.flush()
    db.add(FarmIndexStat(observation_id=o.id, index_code="NDRE", farm_id=farm.id, obs_date=day, mean=ndre))


@pytest.fixture
def world(db):
    seed_config(db)
    seed_areca(db)
    cell = WeatherCell(id="C0.5_14.250_75.250", lat=14.25, lon=75.25, provider="nasa_power")
    db.add(cell)
    db.flush()
    farms = [make_farm(db, i, cell) for i in range(3)]
    scenes = []
    for k, day in enumerate([AS_OF - timedelta(days=10), AS_OF]):
        sc = Scene(provider="test", collection="sentinel-2-l2a", item_id=f"S{k}",
                   acquired_at=datetime.combine(day, datetime.min.time(), UTC),
                   footprint="SRID=4326;POLYGON((74 13,76 13,76 15,74 15,74 13))", assets={})
        db.add(sc)
        scenes.append(sc)
    db.flush()
    # farm 0: sharp red-edge drop (Koleroga signal); farms 1-2 healthy
    for f, (before, now) in zip(farms, [(0.40, 0.30), (0.40, 0.40), (0.41, 0.40)], strict=True):
        add_obs(db, f, scenes[0], scenes[0].acquired_at.date(), before)
        add_obs(db, f, scenes[1], scenes[1].acquired_at.date(), now)
    for i in range(15):
        db.add(WeatherDaily(cell_id=cell.id, day=AS_OF - timedelta(days=i), rain_mm=40, rh_mean=95,
                            source="test"))
    officer = user(db, "lrp-sagar", ["field_officer"], areas=["Sagar"])
    db.commit()
    return {"farms": farms, "officer": officer, "scenes": scenes}


# ---------------------------------------------------------------- alert lifecycle

def test_rule_run_creates_dedupes_and_clears(db, world):
    [run] = run_evaluation(db, AS_OF, "test")
    db.commit()
    assert run.stats["R-KOL-02"]["new"] == 1
    alert = db.scalar(select(Alert).where(Alert.rule_code == "R-KOL-02"))
    assert alert.farm_id == world["farms"][0].id and alert.item_type == "crop"
    # FR-AI-01: high priority waits for agronomist approval; nothing is sent yet
    assert alert.status == "new" and alert.requires_approval and alert.assignee_id is None
    assert alert.data_age_days == 0 and not alert.stale
    assert any("NDRE change over 10 days" in s for s in alert.evidence["summary"])
    assert db.scalar(select(Notification)) is None

    run_evaluation(db, AS_OF, "test")  # same signal again: update, not duplicate
    db.commit()
    db.refresh(alert)
    assert alert.occurrences == 2 and alert.priority == "high"
    assert db.query(Alert).filter(Alert.rule_code == "R-KOL-02").count() == 1

    # signal goes away: weather dries out -> clears after 2 evaluations (hysteresis)
    for w in db.scalars(select(WeatherDaily)):
        w.rh_mean = 60
    db.commit()
    run_evaluation(db, AS_OF, "test")
    db.commit()
    db.refresh(alert)
    assert alert.status == "new" and alert.clear_streak == 1
    run_evaluation(db, AS_OF, "test")
    db.commit()
    db.refresh(alert)
    assert alert.status == "cleared"

    # comes back within cooldown -> suppressed, no new alert
    for w in db.scalars(select(WeatherDaily)):
        w.rh_mean = 95
    db.commit()
    [r] = run_evaluation(db, AS_OF, "test")
    db.commit()
    assert r.stats["R-KOL-02"].get("suppressed") == 1
    assert db.query(Alert).filter(Alert.rule_code == "R-KOL-02").count() == 1


def test_workflow_board_full_cycle(db, world):
    """New -> In review -> Approved -> In field -> Verified -> Closed, with permissions, geo-fence and PoP credit."""
    from madhyast_sat import workflow
    from madhyast_sat.models import Media

    run_evaluation(db, AS_OF, "test")
    db.commit()
    a = db.scalar(select(Alert).where(Alert.rule_code == "R-KOL-02"))
    analyst = user(db, "analyst-t", ["analyst"])
    agro = user(db, "agro-t", ["agronomist"])
    lrp = world["officer"]
    workflow.transition(db, analyst, a.id, "review")
    with pytest.raises(Forbidden):
        workflow.transition(db, analyst, a.id, "approve")  # needs alerts:approve
    with pytest.raises(Forbidden):
        workflow.transition(db, lrp, a.id, "approve")  # field officers never move the board directly
    workflow.transition(db, agro, a.id, "approve", "spray justified")
    workflow.transition(db, agro, a.id, "dispatch")  # auto-picks the LRP whose territory covers the farm
    db.commit()
    db.refresh(a)
    assert a.status == "in_field" and a.assignee_id == lrp.user_id
    assert {n.channel for n in db.scalars(select(Notification).where(Notification.alert_id == a.id))} == \
        {"webhook", "whatsapp"}  # task card sent at dispatch (channels disabled in tests -> skipped)
    db.add(Media(id="p1", content_type="image/jpeg", size_bytes=10, path="unused.jpg", uploaded_by=lrp.user_id))
    db.add(Media(id="p2", content_type="image/jpeg", size_bytes=10, path="other.jpg", uploaded_by=agro.user_id))
    db.flush()
    with pytest.raises(Invalid):  # someone else's photo is not evidence of this visit
        workflow.add_validation(db, lrp, a.id, "confirmed", datetime.now(UTC), "", 75.0003, 14.2003, ["p2"])
    v = workflow.add_validation(db, lrp, a.id, "confirmed", datetime.now(UTC), "fruit rot on 12 trees",
                                75.0003, 14.2003, ["p1"])
    db.commit()
    db.refresh(a)
    assert a.status == "verified" and a.evidence["pop_credit"] is True
    assert v.geofence_ok is True and v.distance_m < 100
    with pytest.raises(Conflict):
        workflow.add_validation(db, lrp, a.id, "confirmed", datetime.now(UTC), "", None, None, [])
    workflow.transition(db, agro, a.id, "close")
    db.commit()
    assert db.get(Alert, a.id).status == "closed"
    assert [e.event for e in a.events][-4:] == ["field_check", "verified", "pop_credit", "close"]


def test_stale_data_becomes_scout_first_and_needs_approval(db, world):
    from madhyast_sat.rules.runner import run_evaluation as run

    run(db, AS_OF + timedelta(days=13), "test")  # last image is now 13 days old (> 12)
    db.commit()
    for a in db.scalars(select(Alert)):
        if a.data_age_days and a.data_age_days > 12:
            assert a.stale and a.requires_approval and a.title.startswith("Scout first:")


def test_work_items_and_escalation(db, world):
    from madhyast_sat import workflow

    agro = user(db, "agro-w", ["agronomist"])
    farms = world["farms"]
    items = workflow.create_work_item(db, agro, "enrol", "Walk farm boundaries", "", "high",
                                      area_name="Sagar", reason="village not zone-monitored")
    again = workflow.create_work_item(db, agro, "enrol", "Walk farm boundaries", "", "high", area_name="Sagar")
    dq = workflow.create_work_item(db, agro, "dq", "Fix GPS", "", "low", farm_ids=[farms[1].id])
    db.commit()
    assert len(items) == 1 and again == [] and items[0].farm_id is None and items[0].area_name == "Sagar"
    assert items[0].status == "in_field" and items[0].assignee_id == world["officer"].user_id
    assert len(items[0].evidence["farms"]) == 3 and dq[0].item_type == "dq"
    items[0].due_at = datetime.now(UTC) - timedelta(days=3)
    db.commit()
    out = workflow.escalate_overdue(db)
    assert (out["to_fpo_manager"], out["to_agronomy_lead"]) == (1, 0)
    out = workflow.escalate_overdue(db)
    assert (out["to_fpo_manager"], out["to_agronomy_lead"]) == (0, 1)
    assert db.get(Alert, items[0].id).escalation_level == 2


def test_field_validation_not_found_rejects_alert(db, world):
    from madhyast_sat import workflow

    run_evaluation(db, AS_OF, "test")
    db.commit()
    alert = db.scalar(select(Alert))
    agro = user(db, "agro-v", ["agronomist"])
    workflow.transition(db, agro, alert.id, "approve")
    workflow.transition(db, agro, alert.id, "dispatch")
    other = user(db, "lrp-other", ["field_officer"], areas=["Thirthahalli"])
    with pytest.raises(Forbidden):
        workflow.add_validation(db, other, alert.id, "confirmed", datetime.now(UTC), "", None, None, [])
    workflow.add_validation(db, world["officer"], alert.id, "not_found", datetime.now(UTC), "nuts healthy", 75.0,
                            14.2, [])
    db.commit()
    db.refresh(alert)
    assert alert.status == "rejected" and alert.close_reason == "false positive (field check)"


# ---------------------------------------------------------------- governance

def test_rule_set_governance_two_person_rule(db, world):
    author = user(db, "author", ["rule_author"])
    a1, a2 = user(db, "approver-1", ["rule_approver"]), user(db, "approver-2", ["rule_approver"])
    live = governance.get_live(db, PROG)
    draft = governance.create_draft(db, author, PROG, "v2026.3", None, "Tighten Koleroga threshold")
    rule = next(r.definition for r in draft.rules if r.code == "R-KOL-02")
    rule["when"]["all"][0]["value"] = -0.08
    governance.upsert_rule(db, author, draft.id, rule)
    with pytest.raises(Invalid):
        governance.upsert_rule(db, author, draft.id, {**rule, "severity": 9})
    governance.submit(db, author, draft.id)
    with pytest.raises(Conflict):
        governance.upsert_rule(db, author, draft.id, rule)  # not editable in review
    with pytest.raises(Forbidden):
        governance.review(db, author, draft.id, "approve", "")
    governance.review(db, a1, draft.id, "approve", "ok")
    with pytest.raises(Conflict):
        governance.review(db, a1, draft.id, "approve", "again")
    with pytest.raises(Conflict):
        governance.activate(db, a1, draft.id)  # needs second approval
    governance.review(db, a2, draft.id, "approve", "ok")
    governance.activate(db, a2, draft.id)
    db.commit()
    db.refresh(live)
    assert draft.status == "live" and live.status == "retired"
    assert db.query(RuleSet).filter(RuleSet.status == "live", RuleSet.programme_code == PROG).count() == 1

    # rollback to the previous set
    governance.activate(db, a1, live.id)
    db.commit()
    db.refresh(draft)
    assert live.status == "live" and draft.status == "retired"


def test_draft_with_unknown_index_cannot_be_submitted(db, world):
    author = user(db, "author", ["rule_author"])
    draft = governance.create_draft(db, author, PROG, "v2026.9", None, "Bad index test")
    rule = next(r.definition for r in draft.rules if r.code == "R-NUT-01")
    rule["when"]["index"] = "NOPE"
    governance.upsert_rule(db, author, draft.id, rule)
    with pytest.raises(Invalid) as e:
        governance.submit(db, author, draft.id)
    assert any("NOPE" in d for d in e.value.details)


def test_simulation_compares_draft_with_live(db, world):
    author = user(db, "author", ["rule_author"])
    draft = governance.create_draft(db, author, PROG, "v2026.4", None, "Stricter")
    rule = next(r.definition for r in draft.rules if r.code == "R-KOL-02")
    rule["when"]["all"][0]["value"] = -0.20
    governance.upsert_rule(db, author, draft.id, rule)
    db.commit()
    out = simulate(db, draft.id, AS_OF - timedelta(days=5), AS_OF)
    kol = next(r for r in out["rules"] if r["code"] == "R-KOL-02")
    assert kol["live"]["firings"] >= 1 and kol["candidate"]["firings"] == 0
    assert db.query(Alert).count() == 0  # simulation never writes alerts


# ---------------------------------------------------------------- queue

def test_queue_dedupe_claim_and_backoff(db):
    from madhyast_sat.jobs.queue import claim, enqueue, fail

    assert enqueue(db, "evaluate_rules", {}, dedupe_key="k1")
    assert enqueue(db, "evaluate_rules", {}, dedupe_key="k1") is None
    db.commit()
    job = claim(db, "w1")
    assert job and job.status == "running" and claim(db, "w2") is None
    fail(db, job, "boom")
    assert job.status == "queued" and job.run_after > datetime.now(UTC)
    job.attempts = job.max_attempts
    fail(db, job, "boom")
    assert db.get(Job, job.id).status == "dead"


# ---------------------------------------------------------------- API security

def test_api_auth_rbac_and_problem_json(db, world):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app
    from madhyast_sat.security import issue_local_token

    c = TestClient(create_app())
    assert c.get("/v1/farms").status_code == 401
    viewer = {"Authorization": f"Bearer {issue_local_token('viewer-1', 'Viewer')}"}
    r = c.get("/v1/farms", headers=viewer)
    assert r.status_code == 200 and r.json()["total"] == 3
    r = c.post("/v1/rule-sets", headers=viewer, json={"programme": PROG, "label": "v2026.5",
                                                      "change_note": "nope nope"})
    assert r.status_code == 403 and r.headers["content-type"].startswith("application/problem+json")

    db.add(AppUser(subject="admin-1", name="Admin", roles=["admin"]))
    db.commit()
    admin = {"Authorization": f"Bearer {issue_local_token('admin-1', 'Admin')}"}
    r = c.put("/v1/indices/BAD", headers=admin, json={"name": "x", "collection": "sentinel-2-l2a",
                                                      "expression": "B08.__class__"})
    assert r.status_code == 422
    r = c.post("/v1/rules/test", headers=admin, json={
        "rule": next(r for r in governance.load_doc(governance.get_live(db, PROG)).rules if r.code == "R-KOL-02")
        .model_dump(mode="json", by_alias=True),
        "farm_id": world["farms"][0].id, "as_of": AS_OF.isoformat()})
    assert r.status_code == 200 and r.json()["status"] == "fired"
    assert c.get("/v1/audit", headers=admin).status_code == 200
    assert c.get("/v1/audit", headers=viewer).status_code == 403


# ---------------------------------------------------------------- global: several regions, crops, programmes

BRAZIL = {"type": "Polygon", "coordinates": [[[-46.5, -22.0], [-45.0, -22.0], [-45.0, -21.0], [-46.5, -21.0],
                                              [-46.5, -22.0]]]}


def test_second_programme_in_another_hemisphere_is_isolated(db, world):
    from madhyast_sat import registry

    admin = user(db, "admin-g", ["admin"])
    a1, a2 = user(db, "ap-1", ["rule_approver"]), user(db, "ap-2", ["rule_approver"])
    registry.upsert_region(db, admin, "sul-de-minas", {"name": "Sul de Minas", "country": "BR",
                                                        "geometry": BRAZIL, "timezone": "America/Sao_Paulo",
                                                        "admin_levels": ["state", "municipality"]})
    registry.upsert_calendar(db, admin, "coffee", "sul-de-minas",
                             [{"name": "harvest", "start": "05-01", "end": "09-30"},
                              {"name": "flowering", "start": "09-01", "end": "11-30"}])
    prog, draft = registry.create_programme(db, admin, "coffee-minas", "Coffee, Sul de Minas", ["sul-de-minas"],
                                            ["coffee"], template="generic")
    assert draft.status == "draft" and {r.code for r in draft.rules} >= {"R-VEG-03", "R-DQ-02"}

    # farms arrive as GeoJSON; region detected from location, admin levels in local vocabulary
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-45.43 + i * 0.002, -21.55]},
         "properties": {"external_id": f"BR-{i}", "farmer_name": f"Produtor {i}", "crop": "coffee", "area_ha": 2,
                        "admin": [{"level_name": "state", "name": "Minas Gerais"},
                                  {"level_name": "municipality", "name": "Varginha"}],
                        "attrs": {"variety": "Catuai"}}} for i in range(3)
    ] + [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [10, 10]},
          "properties": {"external_id": "BAD-1", "crop": "unobtainium"}}]}
    res = registry.import_geojson(db, admin, fc)
    assert res.created == 3 and len(res.rejected) == 1 and res.by_tier == {"pin": 3}
    br = db.scalar(select(Farm).where(Farm.external_id == "BR-0"))
    assert br.region_code == "sul-de-minas" and br.admin_name("municipality") == "Varginha"

    governance.submit(db, admin, draft.id)
    governance.review(db, a1, draft.id, "approve", "ok")
    governance.review(db, a2, draft.id, "approve", "ok")
    governance.activate(db, a2, draft.id)
    db.commit()

    # both programmes live at once; each run sees only its own farms
    runs = run_evaluation(db, AS_OF, "test")
    db.commit()
    by_prog = {db.get(RuleSet, r.rule_set_id).programme_code: r.farms_evaluated for r in runs}
    assert by_prog == {"areca-shivamogga": 3, "coffee-minas": 3}
    assert governance.get_live(db, PROG).label == "v2026.2"  # untouched by the coffee activation
    assert {a.programme_code for a in db.scalars(select(Alert))} <= {"areca-shivamogga", "coffee-minas"}
    kol = db.scalar(select(Alert).where(Alert.rule_code == "R-KOL-02"))
    assert kol.programme_code == PROG and kol.farm.region_code == "shivamogga"


def test_config_api_and_ingest_search_area(db, world):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app
    from madhyast_sat.ingest.catalogue import search_area
    from madhyast_sat.models import Region
    from madhyast_sat.security import issue_local_token

    db.add(AppUser(subject="admin-c", name="Admin", roles=["admin"]))
    db.commit()
    h = {"Authorization": f"Bearer {issue_local_token('admin-c')}"}
    c = TestClient(create_app())
    r = c.put("/v1/regions/kericho", headers=h, json={
        "name": "Kericho tea", "country": "KE", "timezone": "Africa/Nairobi",
        "geometry": {"type": "Polygon", "coordinates": [[[35.0, -0.6], [35.6, -0.6], [35.6, -0.1], [35.0, -0.1],
                                                         [35.0, -0.6]]]}})
    assert r.status_code == 200, r.text
    assert c.put("/v1/regions/world", headers=h, json={
        "name": "too big", "country": "KE", "geometry": {"type": "Polygon", "coordinates": [
            [[-179, -80], [179, -80], [179, 80], [-179, 80], [-179, -80]]]}}).status_code == 422
    r = c.put("/v1/crops/tea/calendars/kericho", headers=h,
              json={"stages": [{"name": "flush", "start": "03-01", "end": "06-30"}]})
    assert r.status_code == 200
    r = c.post("/v1/programmes", headers=h, json={"code": "tea-kericho", "name": "Tea, Kericho",
                                                  "regions": ["kericho"], "crops": ["tea"]})
    assert r.status_code == 201 and r.json()["draft_rule_set"]["status"] == "draft"
    progs = {p["code"]: p for p in c.get("/v1/programmes", headers=h).json()}
    assert progs["areca-shivamogga"]["live_rule_set"] == "v2026.2" and progs["tea-kericho"]["live_rule_set"] is None
    assert "taluk" in c.get("/v1/rules/catalogue", headers=h).json()["farm_attributes"]

    # imagery search covers only grid cells with farms, not the whole region
    area = search_area(db, db.get(Region, "shivamogga"))
    assert area.area >= 1.3 * 1.2  # the whole region, not just where farms are
    assert search_area(db, db.get(Region, "kericho")).area >= 0.3  # no farms yet: still searched


# ---------------------------------------------------------------- field app

def test_field_registration_with_walk_and_backfill(db, world):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app
    from madhyast_sat.field import clean_walk
    from madhyast_sat.geo import offsets_to_lonlat

    # walk cleaning: inaccurate fixes and standing-still jitter are dropped
    pts, stats = clean_walk([
        {"lon": 75.0, "lat": 14.2, "accuracy_m": 5}, {"lon": 75.0, "lat": 14.200001, "accuracy_m": 5},
        {"lon": 75.001, "lat": 14.2, "accuracy_m": 80}, {"lon": 75.0005, "lat": 14.2, "accuracy_m": 4}])
    assert stats == {"points_raw": 4, "points_kept": 2, "median_accuracy_m": 4.5} and len(pts) == 2

    c = TestClient(create_app())
    lrp = c.post("/v1/auth/dev-login", json={"subject": "lrp-sagar"}).json()
    h = {"Authorization": f"Bearer {lrp['token']}"}
    opts = c.get("/v1/field/options", headers=h).json()
    assert opts["region"] == "shivamogga" and "Pepper" in opts["intercrops"]

    ring = offsets_to_lonlat(75.02, 14.21,
                             [(0, 0), (40, 0), (80, 0), (80, 40), (80, 80), (40, 80), (0, 80), (0, 40), (3, 4)])
    walk = [{"lon": x, "lat": y, "accuracy_m": 4.0} for x, y in ring]
    body = {"farmer": {"name": "Test Farmer", "gender": "M", "age": 50, "society": "Malnad HFPCL", "consent": True},
            "location": {"admin": [{"level_name": "district", "name": "Shivamogga"},
                                   {"level_name": "taluk", "name": "Sagar"},
                                   {"level_name": "village", "name": "Keladi"}]},
            "farm": {"area_acres": 1.6, "plants": 600, "intercrops": ["Pepper"], "irrigation_sources": ["Borewell"],
                     "sale_type": "processed", "channel": "FPC/FPO", "yield_qtl": 10},
            "gps": {"lon": 75.0201, "lat": 14.2101, "accuracy_m": 6},
            "boundary": {"method": "walked", "points": walk}}
    r = c.post("/v1/field/registrations", headers=h, json=body)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["region"] == "shivamogga" and out["monitor_tier"] == "polygon"
    assert out["boundary"]["status"] == "valid" and abs(out["boundary"]["area_ha"] - 0.64) < 0.01
    farm = db.scalar(select(Farm).where(Farm.external_id == out["external_id"]))
    assert farm.admin_name("village") == "Keladi" and farm.attrs["sale_type"] == "P" and farm.irrigated
    assert db.scalar(select(Job).where(Job.kind == "backfill_farm"))  # history fetched from processed images

    # reload into the form, then a bad re-walk keeps the good boundary
    back = c.get(f"/v1/field/registrations/{out['external_id']}", headers=h).json()
    assert back["farm"]["sale_type"] == "processed" and back["farmer"]["consent"] is True
    bad = dict(body, external_id=out["external_id"], boundary={"method": "walked", "points": walk[:3]})
    r2 = c.post("/v1/field/registrations", headers=h, json=bad).json()
    assert r2["created"] is False and r2["boundary"]["status"] == "rejected"
    assert r2["boundary"]["kept_previous_boundary"] is True and r2["monitor_tier"] == "polygon"
    db.expire_all()
    farm = db.scalar(select(Farm).where(Farm.external_id == out["external_id"]))
    assert farm.boundary_status == "valid" and farm.boundary is not None
    assert farm.attrs["last_failed_walk"]["status"] == "rejected"

    viewer = c.post("/v1/auth/dev-login", json={"subject": "lrp-sagar"}).json()  # field officer can register
    assert viewer["user"]["roles"] == ["field_officer"]


def test_territory_prefers_most_specific_admin_level(db, world):
    from madhyast_sat.rules.lifecycle import pick_officer

    district_lrp = user(db, "lrp-district", ["field_officer"], areas=["Shivamogga"])
    db.commit()
    names = ["Shivamogga", "Sagar"]
    assert pick_officer(db, "shivamogga", names).id == world["officer"].user_id  # taluk beats district
    assert pick_officer(db, "shivamogga", ["Shivamogga", "Bhadravathi"]).id == district_lrp.user_id


def test_photo_upload_task_card_and_farmer_view(db, world, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app
    from madhyast_sat.config import get_settings

    monkeypatch.setattr(get_settings(), "media_dir", str(tmp_path))
    run_evaluation(db, AS_OF, "test")
    db.commit()
    a = db.scalar(select(Alert).where(Alert.rule_code == "R-KOL-02"))
    c = TestClient(create_app())
    db.add(AppUser(subject="agro-x", name="Agro", roles=["agronomist"]))
    db.commit()
    agro = {"Authorization": "Bearer " + c.post("/v1/auth/dev-login", json={"subject": "agro-x"}).json()["token"]}
    lrp = {"Authorization": "Bearer " + c.post("/v1/auth/dev-login", json={"subject": "lrp-sagar"}).json()["token"]}
    assert c.post(f"/v1/alerts/{a.id}/actions/approve", headers=agro, json={}).status_code == 200
    assert c.post(f"/v1/alerts/{a.id}/actions/dispatch", headers=agro, json={}).status_code == 200
    card = c.get(f"/v1/alerts/{a.id}/task-card?lang=kn", headers=lrp).json()
    assert card["title"] == "ಕೊಳೆ ರೋಗ ತಡೆ ಸಿಂಪಡಣೆ" and card["geofence_m"] == 100
    png = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9"
           "awAAAABJRU5ErkJggg==")
    up = c.post("/v1/media", headers=lrp, json={"data_url": png, "lon": 75.0003, "lat": 14.2003})
    assert up.status_code == 201
    assert c.get(up.json()["url"]).status_code == 200
    mid = up.json()["id"]
    assert c.get(f"/media/{mid}").status_code == 403  # no signature: photo links are not guessable
    from madhyast_sat.media import signed_url
    assert c.get(signed_url(mid, ttl_s=-10)).status_code == 403  # expired
    assert c.get(up.json()["url"].replace("sig=", "sig=0")).status_code == 403  # tampered
    bad = c.post("/v1/media", headers=lrp, json={"data_url": "data:text/html;base64,PGI+"})
    assert bad.status_code == 422
    r = c.post(f"/v1/alerts/{a.id}/validations", headers=lrp, json={
        "outcome": "confirmed", "observed_at": datetime.now(UTC).isoformat(), "notes": "rot seen",
        "lon": 75.0003, "lat": 14.2003, "photos": [up.json()["id"]]})
    assert r.status_code == 201
    detail = c.get(f"/v1/alerts/{a.id}", headers=agro).json()
    assert detail["status"] == "verified" and detail["validations"][0]["geofence_ok"] is True
    shown = detail["validations"][0]["photos"]
    assert len(shown) == 1 and shown[0].startswith(f"/media/{mid}?exp=") and detail["pop_credit"] is True
    assert c.get(shown[0]).status_code == 200
    fv = c.get(f"/v1/farms/{a.farm_id}/farmer-view?lang=kn", headers=agro).json()
    assert fv["greeting"] == "ನಮಸ್ಕಾರ" and len(fv["labels"]) == 5
    for path in ("/v1/overview", "/v1/health", "/v1/exceptions", "/v1/coverage", "/v1/pipeline/overview",
                 f"/v1/farms/{a.farm_id}/plot", f"/v1/farms/{a.farm_id}/trend", "/v1/board",
                 "/v1/calibration/summary?programme=areca-shivamogga", "/v1/search?q=Far"):
        assert c.get(path, headers=agro).status_code == 200, path


def test_territory_scoping_and_field_officer_limits(db, world):
    """LRPs and FPO managers see only farms in their territory; out-of-scope ids answer 404."""
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app

    cell = db.get(WeatherCell, "C0.5_14.250_75.250")
    far = make_farm(db, 9, cell, path=({"level": 1, "level_name": "district", "name": "Shivamogga"},
                                       {"level": 2, "level_name": "taluk", "name": "Thirthahalli"}))
    user(db, "fpo-t", ["fpo_manager"], areas=["Thirthahalli"])
    db.commit()
    c = TestClient(create_app())

    def hdr(subject):
        return {"Authorization": f"Bearer {c.post('/v1/auth/dev-login', json={'subject': subject}).json()['token']}"}

    lrp, fpo = hdr("lrp-sagar"), hdr("fpo-t")
    own = world["farms"][0]
    assert c.get(f"/v1/farms/{own.id}", headers=lrp).status_code == 200
    assert c.get(f"/v1/farms/{far.id}", headers=lrp).status_code == 404
    assert c.get(f"/v1/farms/{far.id}/plot", headers=lrp).status_code == 403  # no Plot intelligence tab
    assert c.get(f"/v1/field/registrations/{far.external_id}", headers=lrp).status_code == 404
    listed = {f["external_id"] for f in c.get("/v1/farms", headers=lrp).json()["items"]}
    assert own.external_id in listed and far.external_id not in listed
    assert c.get("/v1/map/farms", headers=lrp).status_code == 403  # an LRP has no map tab
    mapped = {f["properties"]["external_id"] for f in c.get("/v1/map/farms?monitored_only=false",
                                                              headers=fpo).json()["features"]}
    assert mapped == {far.external_id}
    assert {f["external_id"] for f in c.get("/v1/farms", headers=fpo).json()["items"]} == {far.external_id}

    # bulk import and work items are office work
    assert c.post("/v1/farms/import", headers=lrp, json={"type": "FeatureCollection", "features": []}
                  ).status_code == 403
    r = c.post("/v1/work-items", headers=lrp, json={"item_type": "dq", "title": "fix pin", "farm_ids": [own.id]})
    assert r.status_code == 403


def test_live_rule_runs_refuse_old_dates(db, world):
    from madhyast_sat.jobs.handlers import h_evaluate

    out = h_evaluate(db, {"as_of": (date.today() - timedelta(days=400)).isoformat(), "trigger": "scene:1"})
    assert out["skipped"] and not db.scalar(select(RuleRun))


def test_pop_credit_needs_location_inside_geofence(db, world):
    from madhyast_sat import workflow

    run_evaluation(db, AS_OF, "test")
    a = db.scalar(select(Alert).where(Alert.rule_code == "R-KOL-02"))
    agro = user(db, "agro-g", ["agronomist"])
    workflow.transition(db, agro, a.id, "approve", "ok")
    workflow.transition(db, agro, a.id, "dispatch")
    workflow.add_validation(db, world["officer"], a.id, "confirmed", datetime.now(UTC), "seen", 75.02, 14.25, [])
    db.commit()
    db.refresh(a)
    assert a.status == "verified" and not (a.evidence or {}).get("pop_credit")
    assert a.events[-1].event == "pop_credit_withheld"


def test_escalation_notifies_fpo_manager_then_agronomy_lead(db, world):
    from madhyast_sat import workflow

    run_evaluation(db, AS_OF, "test")
    a = db.scalar(select(Alert).where(Alert.rule_code == "R-KOL-02"))
    agro = user(db, "agro-e", ["agronomist"])
    user(db, "fpo-sagar", ["fpo_manager"], areas=["Sagar"])
    user(db, "fpo-far", ["fpo_manager"], areas=["Thirthahalli"])
    workflow.transition(db, agro, a.id, "approve", "ok")
    workflow.transition(db, agro, a.id, "dispatch")
    a.due_at = datetime.now(UTC) - timedelta(days=1)
    db.commit()
    assert workflow.escalate_overdue(db)["to_fpo_manager"] == 1
    sent = db.scalars(select(Notification).where(Notification.template == "escalation_v1")).all()
    assert [n.payload["to_user"] for n in sent] == ["fpo-sagar"]  # only the manager covering the farm
    assert "notified: fpo-sagar" in a.events[-1].note
    a.due_at = datetime.now(UTC) - timedelta(days=3)
    assert workflow.escalate_overdue(db)["to_agronomy_lead"] == 1
    sent = db.scalars(select(Notification).where(Notification.template == "escalation_v1")).all()
    assert {n.payload["to_user"] for n in sent if n.payload["escalation_level"] == 2} == {"agro-e"}


def test_farm_health_ignores_unmonitored_ids(world, db):
    from madhyast_sat import insights

    assert insights.farm_health(db, None, [-1]) == []
    assert len(insights.farm_health(db, None, [world["farms"][0].id, -1])) == 1


def test_data_pull_status_and_process_pending(db, world):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app

    c = TestClient(create_app())
    adm = c.post("/v1/auth/dev-login", json={"subject": "lrp-sagar"}).json()
    assert c.get("/v1/pipeline/data-status", headers={"Authorization": f"Bearer {adm['token']}"}).status_code == 403
    user(db, "admin-p", ["admin"])
    db.commit()
    h = {"Authorization": f"Bearer {c.post('/v1/auth/dev-login', json={'subject': 'admin-p'}).json()['token']}"}
    d = c.get("/v1/pipeline/data-status", headers=h).json()
    assert d["by_collection"][0]["collection"] == "sentinel-2-l2a" and d["by_collection"][0]["scenes"] == 2
    assert d["by_month"] and d["pending_scenes"] == 2
    assert c.post("/v1/pipeline/process-pending", headers=h).json() == {"pending": 2, "queued": 2}
    assert c.post("/v1/pipeline/process-pending", headers=h).json()["queued"] == 0  # no duplicates
    bad = c.post("/v1/pipeline/ingest", headers=h, json={"start": "2026-05-01", "end": "2026-01-01"})
    assert bad.status_code == 422


def test_each_role_gets_only_its_own_tabs(db, world):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app
    from madhyast_sat.security import screens_for

    assert screens_for(["field_officer"]) == ["workflow"] and screens_for(["admin"]) == ["*"]
    assert "datapull" in screens_for(["analyst", "viewer"]) and "rules" not in screens_for(["viewer"])
    user(db, "view-t", ["viewer"])
    user(db, "dm-t", ["data_manager"])
    db.commit()
    c = TestClient(create_app())

    def login(sub):
        r = c.post("/v1/auth/dev-login", json={"subject": sub}).json()
        return {"Authorization": f"Bearer {r['token']}"}, r["user"]

    lrp, u = login("lrp-sagar")
    assert u["screens"] == ["workflow"]
    assert c.get("/v1/overview", headers=lrp).status_code == 403
    assert c.get("/v1/exceptions", headers=lrp).status_code == 403
    assert c.get("/v1/board", headers=lrp).status_code == 200
    viewer, _ = login("view-t")
    assert c.get("/v1/overview", headers=viewer).status_code == 200
    assert c.get("/v1/pipeline/overview", headers=viewer).status_code == 403
    assert c.get("/v1/rule-sets", headers=viewer).status_code == 403
    dm, _ = login("dm-t")
    assert c.get("/v1/coverage", headers=dm).status_code == 200
    assert c.get("/v1/exceptions", headers=dm).status_code == 403


def test_uat_access_code_guards_test_sign_in(db, world, monkeypatch):
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from madhyast_sat.api.app import create_app
    from madhyast_sat.config import get_settings

    monkeypatch.setattr(get_settings(), "uat_access_code", SecretStr("open-sesame"))
    c = TestClient(create_app())
    assert c.get("/v1/auth/dev-users").status_code == 403
    assert c.post("/v1/auth/dev-login", json={"subject": "lrp-sagar"}).status_code == 403
    assert c.get("/v1/auth/dev-users", headers={"X-UAT-Code": "wrong"}).status_code == 403
    assert c.get("/v1/auth/dev-users", headers={"X-UAT-Code": "open-sesame"}).status_code == 200


# ---------------------------------------------------------------- data pulls

def _fake_search(calls):
    """Stands in for the archive search: one new scene per chunk, linked to the pull."""
    def fake(session, profile, collection, area, start, end, max_cloud, *, pull_id=None, auto_process=True):
        calls.append((start, end, max_cloud, auto_process))
        sc = Scene(provider="test", collection=collection, item_id=f"P{pull_id}-{start}", pull_id=pull_id,
                   acquired_at=datetime.combine(end, datetime.min.time(), UTC),
                   footprint="SRID=4326;POLYGON((74 13,76 13,76 15,74 15,74 13))", assets={})
        session.add(sc)
        session.flush()
        return {"provider": "test", "found": 2, "new": 1, "failed_providers": [],
                "latest_image_at": sc.acquired_at.isoformat()}
    return fake


def test_pull_plan_chunks_and_guards(db, world):
    from madhyast_sat.ingest import pulls

    assert pulls.windows(date(2026, 1, 1), date(2026, 1, 31)) == [
        (date(2026, 1, 1), date(2026, 1, 15)), (date(2026, 1, 16), date(2026, 1, 30)),
        (date(2026, 1, 31), date(2026, 1, 31))]
    p = pulls.plan(db, "sentinel-2-l2a", None, date(2026, 7, 1), date(2026, 7, 20))
    shiv = next(r for r in p["regions"] if r["code"] == "shivamogga")
    assert shiv["farms"] == 3 and shiv["images_held"] == 2 and p["chunks"] == 2
    with pytest.raises(Invalid):
        pulls.plan(db, "sentinel-2-l2a", None, date(2024, 1, 1), date(2026, 1, 1))  # over 400 days
    with pytest.raises(Invalid):
        pulls.plan(db, "sentinel-2-l2a", None, date.today(), date.today() + timedelta(days=3))


def test_pull_lifecycle_watermark_cancel_and_retry(db, world, monkeypatch):
    from madhyast_sat.ingest import catalogue, pulls
    from madhyast_sat.jobs.worker import run_worker
    from madhyast_sat.models import DataPull, IngestWatermark

    calls = []
    monkeypatch.setattr(catalogue, "_ingest_area", _fake_search(calls))
    end = date.today() - timedelta(days=1)
    pull = pulls.create_pull(db, collection="sentinel-2-l2a", region_code="shivamogga", start=end - timedelta(days=20),
                             end=end, mode="range", trigger="manual", reason="test backfill", max_cloud=40,
                             auto_process=False)
    db.commit()
    assert pull.chunks_total == 2 and pull.status == "queued"
    with pytest.raises(Conflict):  # overlapping window while the first is active
        pulls.create_pull(db, collection="sentinel-2-l2a", region_code=None, start=end, end=end, mode="range",
                          trigger="manual", reason="dup")
    db.rollback()
    assert run_worker(drain=True, kinds=["pull_chunk"]) == 2
    db.expire_all()
    pull = db.get(DataPull, pull.id)
    assert pull.status == "completed" and pull.summary["new"] == 2 and pull.summary["found"] == 4
    assert {c[2] for c in calls} == {40} and not any(c[3] for c in calls)  # cloud override, no auto process
    assert db.scalar(select(Job).where(Job.kind == "evaluate_rules", Job.pull_id == pull.id)) is not None
    mark = db.get(IngestWatermark, ("sentinel-2-l2a", "shivamogga"))
    assert mark.covered_through == end and mark.last_pull_id == pull.id
    # catch-up starts from the watermark, minus the late-arrival overlap
    assert pulls.catch_up_window(db, "sentinel-2-l2a", "shivamogga")[0] == end - timedelta(days=pulls.LATE_ARRIVAL_DAYS)
    fresh = {(f["collection"], f["region"]): f for f in pulls.freshness(db)}
    assert fresh[("sentinel-2-l2a", "shivamogga")]["state"] == "fresh"

    # cancel: queued chunks are cancelled, nothing more runs
    p2 = pulls.create_pull(db, collection="sentinel-1-rtc", region_code=None, start=end - timedelta(days=40), end=end,
                           mode="range", trigger="manual", reason="radar check") if "sentinel-1-rtc" in \
        db.get(catalogue.Region, "shivamogga").collections else None
    if p2:
        db.commit()
        assert pulls.cancel(db, p2.id, None, "t")["jobs_cancelled"] == p2.chunks_total
        db.commit()
        assert run_worker(drain=True, kinds=["pull_chunk"]) == 0

    # a failed chunk makes the pull partial; retry re-queues only the failed chunk
    p3 = pulls.create_pull(db, collection="sentinel-2-l2a", region_code="shivamogga", start=end - timedelta(days=60),
                           end=end - timedelta(days=31), mode="range", trigger="manual", reason="older window",
                           auto_process=False)
    db.commit()
    first = db.scalars(select(Job).where(Job.pull_id == p3.id).order_by(Job.id)).first()
    first.max_attempts = 1
    db.commit()
    good = _fake_search(calls)

    def flaky(session, *a, **k):
        if a[3] == date.fromisoformat(first.payload["start"]):
            raise RuntimeError("archive timeout")
        return good(session, *a, **k)
    monkeypatch.setattr(catalogue, "_ingest_area", flaky)
    run_worker(drain=True, kinds=["pull_chunk"])
    db.expire_all()
    assert db.get(DataPull, p3.id).status == "partial"
    monkeypatch.setattr(catalogue, "_ingest_area", good)
    assert pulls.retry_failed(db, p3.id, None, "t")["jobs_requeued"] == 1
    db.commit()
    assert run_worker(drain=True, kinds=["pull_chunk"]) == 1
    db.expire_all()
    assert db.get(DataPull, p3.id).status == "completed"


def test_pull_api_needs_reason_and_scheduler_opens_catch_up(db, world, monkeypatch):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app
    from madhyast_sat.jobs.handlers import h_ingest
    from madhyast_sat.models import AuditLog, DataPull

    user(db, "admin-pl", ["admin"])
    db.commit()
    c = TestClient(create_app())
    h = {"Authorization": f"Bearer {c.post('/v1/auth/dev-login', json={'subject': 'admin-pl'}).json()['token']}"}
    end = (date.today() - timedelta(days=1)).isoformat()
    body = {"region": "shivamogga", "start": (date.today() - timedelta(days=10)).isoformat(), "end": end}
    pv = c.post("/v1/pulls/preview", headers=h, json=body).json()
    assert pv["chunks"] == 1 and pv["rules_will_run"]
    assert c.post("/v1/pulls", headers=h, json=body).status_code == 422  # no reason
    r = c.post("/v1/pulls", headers=h, json={**body, "reason": "after heavy rain"})
    assert r.status_code == 202, r.text
    pid = r.json()["id"]
    assert c.get(f"/v1/pulls/{pid}", headers=h).json()["detail"]["chunks"][0]["status"] == "queued"
    assert c.get("/v1/pulls", headers=h).json()[0]["reason"] == "after heavy rain"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "pull.create")).actor_label
    assert c.post(f"/v1/pulls/{pid}/cancel", headers=h).json()["status"] == "cancelled"
    assert c.post(f"/v1/pulls/{pid}/cancel", headers=h).status_code == 409
    assert c.get("/v1/pulls/freshness", headers=h).json()["items"]
    officer = c.post("/v1/auth/dev-login", json={"subject": "lrp-sagar"}).json()["token"]
    assert c.get("/v1/pulls", headers={"Authorization": f"Bearer {officer}"}).status_code == 403
    # the scheduler's ingest job now opens a catch-up pull
    res = h_ingest(db, {"collection": "sentinel-2-l2a"})
    assert db.get(DataPull, res["pull_id"]).trigger == "schedule"
    assert "skipped" in h_ingest(db, {"collection": "sentinel-2-l2a"})  # one at a time


# ---------------------------------------------------------------- boundary master & new regions

def _feature(name, x0, y0, x1, y1):
    ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    return json.dumps({"type": "Feature", "properties": {"shapeName": name},
                       "geometry": {"type": "Polygon", "coordinates": [ring]}})


def test_boundary_master_new_region_and_raw_values(db, world, tmp_path):
    from fastapi.testclient import TestClient

    from madhyast_sat import geomaster
    from madhyast_sat.api.app import create_app
    from madhyast_sat.models import Country, DataPull

    if not db.get(Country, "IN"):  # truncated between tests
        db.add(Country(code="IN", name="India"))
        db.commit()
    for level, rows in ((1, [_feature("Karnataka", 74, 12, 78, 18)]),
                        (2, [_feature("Hassan", 75.8, 12.8, 76.4, 13.4)]),
                        (3, [_feature("Alur", 75.9, 12.9, 76.0, 13.0), _feature("Belur", 76.0, 13.0, 76.1, 13.1)])):
        f = tmp_path / f"{level}.geojson"
        f.write_text('{\n"type": "FeatureCollection",\n"features": [\n' + ",\n".join(rows) + "\n]\n}\n")
        assert geomaster.load(db, "IN", level, f) == {"level": geomaster.LEVELS[level], "loaded": len(rows),
                                                      "without_parent": 0}
        db.commit()
    user(db, "admin-g", ["admin"])
    db.commit()
    c = TestClient(create_app())
    h = {"Authorization": f"Bearer {c.post('/v1/auth/dev-login', json={'subject': 'admin-g'}).json()['token']}"}
    [d] = c.get("/v1/geo/areas?country=IN&level=2&q=has", headers=h).json()
    assert d["parent"] == "Karnataka"
    villages = c.get(f"/v1/geo/areas?country=IN&level=3&parent_id={d['id']}", headers=h).json()
    geom = c.get("/v1/geo/boundary?" + "&".join(f"ids={v['id']}" for v in villages), headers=h).json()
    r = c.put("/v1/regions/hassan", headers=h,
              json={"name": "Hassan", "country": "IN", "geometry": geom, "timezone": "Asia/Kolkata"})
    assert r.status_code == 200, r.text
    pull = db.get(DataPull, r.json()["pull_ids"][0])
    assert pull.region_code == "hassan" and (pull.end_date - pull.start_date).days == 120
    assert c.get(f"/v1/pulls/{pull.id}/values", headers=h).json() == []


def test_outlook_volumes_and_buyer_api(db, world):
    from fastapi.testclient import TestClient

    from madhyast_sat import outlook
    from madhyast_sat.api.app import create_app

    # farm 0 lost canopy against last year, farm 1 is unchanged with a reported yield, farm 2 has an impossible yield
    for f, attrs in zip(world["farms"], [{}, {"yield_qtl": 30, "sale_type": "P"}, {"yield_qtl": 500}], strict=True):
        f.area_ha, f.attrs = 1.0, attrs
    for back, vals in ((365, (0.45, 0.40, 0.40)), (375, (0.45, 0.40, 0.41))):
        sc = Scene(provider="test", collection="sentinel-2-l2a", item_id=f"LY{back}",
                   acquired_at=datetime.combine(AS_OF - timedelta(days=back), datetime.min.time(), UTC),
                   footprint="SRID=4326;POLYGON((74 13,76 13,76 15,74 15,74 13))", assets={})
        db.add(sc)
        db.flush()
        for f, v in zip(world["farms"], vals, strict=True):
            add_obs(db, f, sc, AS_OF - timedelta(days=back), v)
    user(db, "buyer-view", ["viewer"])
    user(db, "fpo-far", ["fpo_manager"], areas=["Thirthahalli"])
    db.commit()
    out = outlook.outlook(db, as_of=AS_OF)
    a, b, c = (next(x for x in out["farms"] if x["farm_id"] == f.id) for f in world["farms"])
    assert a["normal"] == 20 and a["normal_source"] == "benchmark" and a["season_change"] < -0.2
    assert a["readiness"] != "secure" and a["change"] == -0.2 and a["expected"] == 16  # fall capped at 20%
    assert b["season_change"] == 0 and b["expected"] == round(30 * (1 + b["change"]), 2) and b["confidence"] == "high"
    assert b["normal_source"] == "reported" and b["low"] == round(b["expected"] * 0.85, 2)
    assert c["normal"] == 20 and c["normal_source"] == "reported_implausible"
    assert c["low"] == round(c["expected"] * 0.77, 2)  # one evidence gap widens the range
    assert [x["survey_yield"] for x in (a, b, c)] == [None, 30, 500]  # shown as reported, even when not used
    assert out["registered"] == [{"crop": "arecanut", "farms": 3, "normal": 70}]

    cl = TestClient(create_app())

    def get(sub):
        t = cl.post("/v1/auth/dev-login", json={"subject": sub}).json()["token"]
        return cl.get("/v1/outlook", headers={"Authorization": f"Bearer {t}"})

    r = get("buyer-view")
    assert r.status_code == 200 and len(r.json()["farms"]) == 3 and "Farmer 1" not in r.text  # no farmer names
    assert get("fpo-far").json()["farms"] == [] and get("lrp-sagar").status_code == 403


def test_outlook_rules():
    from madhyast_sat.outlook import estimate, harvest_window, readiness

    assert readiness("Healthy", True, True, 0.0) == "unconfirmed" == readiness("None", False, False, None)
    assert readiness("Act", False, True, 0.0) == "at_risk"
    assert readiness("Healthy", False, True, -0.12) == "inspect" == readiness("None", False, True, None)
    assert readiness("Healthy", False, True, None) == "secure"
    assert estimate(10, None, "unconfirmed", "None", 0)["expected"] is None
    assert estimate(100, 0.4, "secure", "Healthy", 0) == {"expected": 105.0, "low": 89.25, "high": 120.75,
                                                         "change": 0.05}
    assert estimate(100, -0.5, "at_risk", "Act", 0)["change"] == -0.35 and \
        estimate(100, None, "inspect", "None", 2)["expected"] == 100  # no comparison group is not stress
    cal = [{"name": "harvest", "start": "11-01", "end": "02-28"}]
    w = harvest_window(cal, date(2027, 1, 15))
    assert w["start"] == date(2026, 11, 1) and w["end"] == date(2027, 2, 28) and w["started"]
    assert harvest_window(cal, date(2026, 3, 1))["days_to_start"] == 245
    assert harvest_window([], date(2026, 3, 1)) is None


def test_share_site_takes_partner_users_only(db, world, monkeypatch):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app
    from madhyast_sat.config import get_settings
    from madhyast_sat.security import issue_local_token

    user(db, "partner-s", ["partner"])
    user(db, "admin-s", ["admin"])
    db.commit()
    monkeypatch.setenv("MSAT_SHARE_ONLY", "true")
    get_settings.cache_clear()
    try:
        c = TestClient(create_app())
        subjects = [u["subject"] for u in c.get("/v1/auth/dev-users").json()]
        assert "partner-s" in subjects and "admin-s" not in subjects
        assert c.post("/v1/auth/dev-login", json={"subject": "admin-s"}).status_code == 404
        old = {"Authorization": f"Bearer {issue_local_token('admin-s', 'Admin')}"}  # token issued by the main site
        assert c.get("/v1/outlook", headers=old).status_code == 403
        token = c.post("/v1/auth/dev-login", json={"subject": "partner-s"}).json()["token"]
        assert c.get("/v1/outlook", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    finally:
        get_settings.cache_clear()


def test_plot_picker_lists_every_farm_with_gis_level(db, world):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app
    from madhyast_sat.security import issue_local_token

    user(db, "partner-g", ["partner"])
    db.commit()
    c = TestClient(create_app())
    rows = c.get("/v1/plot-farms", headers={"Authorization": f"Bearer {issue_local_token('partner-g', 'P')}"}).json()
    farms = {f.id: f for f in db.scalars(select(Farm))}
    assert {r["farm_id"] for r in rows} == set(farms)
    for r in rows:
        f = farms[r["farm_id"]]
        assert r["gis"] == ("full" if f.boundary is not None else
                            "partial" if f.gps is not None or f.boundary_vertices else "none")


def test_partner_share_link_sees_only_plot_and_outlook(db, world):
    from fastapi.testclient import TestClient

    from madhyast_sat.api.app import create_app

    far = world["farms"][0]
    user(db, "partner-t", ["partner"])
    db.commit()
    c = TestClient(create_app())
    r = c.post("/v1/auth/dev-login", json={"subject": "partner-t"}).json()
    h = {"Authorization": f"Bearer {r['token']}"}
    assert r["user"]["screens"] == ["plot", "outlook"]
    assert c.get("/v1/outlook", headers=h).status_code == 200
    assert c.get("/v1/regions", headers=h).status_code == 200
    assert c.get(f"/v1/farms/{far.id}/plot", headers=h).status_code == 200
    assert c.get(f"/v1/farms/{far.id}", headers=h).status_code == 200
    assert c.get("/v1/health", headers=h).status_code == 200
    # everything else stays closed, including farmer lists, search and the farmer view
    for path in ("/v1/farms", f"/v1/farms/{far.id}/farmer-view", "/v1/search?q=ab", "/v1/board",
                 "/v1/overview", "/v1/exceptions", "/v1/coverage"):
        assert c.get(path, headers=h).status_code == 403, path
