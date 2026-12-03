"""Rule engine configuration: catalogue, rule sets, drafts, review, activation, simulation, try-a-rule."""

from fastapi import APIRouter, Depends
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...errors import Invalid, NotFound
from ...models import Farm, IndexDefinition, RuleRun, RuleSet
from ...rules import governance
from ...rules.dsl import EngineSettings, RuleDef, json_schema
from ...rules.evaluator import evaluate_rule, summarize
from ...rules.loader import BUILTIN_ATTRS, build_contexts, known_attrs
from ...rules.metrics import METRIC_DOCS
from ...rules.runner import simulate
from ...security import Principal, get_session, require
from .. import schemas, serializers

router = APIRouter(tags=["rules"])


@router.get("/rules/catalogue")
def catalogue(session: Session = Depends(get_session), _: Principal = Depends(require("rules:read"))):
    """Everything a rule builder UI needs: metrics, operators, farm attributes, indices, JSON Schema."""
    indices = session.scalars(select(IndexDefinition).where(IndexDefinition.enabled)).all()
    return {
        "metrics": METRIC_DOCS,
        "operators": ["<", "<=", ">", ">=", "==", "!=", "between", "in", "not_in"],
        "farm_attributes": sorted(known_attrs(session) - {"admin_names"}),
        "builtin_attributes": sorted(BUILTIN_ATTRS),
        "custom_attributes": "any key of the farm record's attrs, referenced as custom.<key>",
        "indices": [{"code": i.code, "name": i.name, "collection": i.collection} for i in indices],
        "engine_defaults": EngineSettings().model_dump(),
        "rule_schema": json_schema(),
    }


@router.get("/rule-sets")
def list_sets(status: str | None = None, programme: str | None = None, session: Session = Depends(get_session),
              _: Principal = Depends(require("rules:read"))):
    q = select(RuleSet).order_by(RuleSet.id.desc())
    if status:
        q = q.where(RuleSet.status == status)
    if programme:
        q = q.where(RuleSet.programme_code == programme)
    return [serializers.rule_set(rs, full=False) for rs in session.scalars(q)]


@router.get("/rule-sets/live")
def live_set(programme: str, session: Session = Depends(get_session), _: Principal = Depends(require("rules:read"))):
    rs = governance.get_live(session, programme)
    if not rs:
        raise NotFound(f"no live rule set for programme {programme}")
    return serializers.rule_set(rs)


@router.get("/rule-sets/{set_id}")
def get_set(set_id: int, session: Session = Depends(get_session), _: Principal = Depends(require("rules:read"))):
    rs = governance.get_set(session, set_id)
    return serializers.rule_set(rs, governance.validation_errors(session, rs) if rs.status == "draft" else None)


@router.get("/rule-sets/{set_id}/diff")
def diff(set_id: int, against: int | None = None, session: Session = Depends(get_session),
         _: Principal = Depends(require("rules:read"))):
    rs = governance.get_set(session, set_id)
    other = governance.get_set(session, against) if against else (
        governance.get_set(session, rs.parent_id) if rs.parent_id else governance.get_live(session, rs.programme_code))
    a = {r.code: r.definition for r in rs.rules}
    b = {r.code: r.definition for r in other.rules} if other else {}
    return {
        "set": rs.label, "against": other.label if other else None,
        "added": sorted(set(a) - set(b)), "removed": sorted(set(b) - set(a)),
        "changed": [{"code": c, "before": b[c], "after": a[c]} for c in sorted(set(a) & set(b)) if a[c] != b[c]],
        "engine_changed": (rs.engine != other.engine) if other else True,
    }


@router.post("/rule-sets", status_code=201)
def create(body: schemas.CreateRuleSet, session: Session = Depends(get_session),
           p: Principal = Depends(require("rules:write"))):
    return serializers.rule_set(governance.create_draft(session, p, body.programme, body.label, body.from_id,
                                                        body.change_note, body.template))


@router.put("/rule-sets/{set_id}/rules/{code}")
def upsert_rule(set_id: int, code: str, rule: dict, session: Session = Depends(get_session),
                p: Principal = Depends(require("rules:write"))):
    if rule.get("code", code) != code:
        raise Invalid("rule code in body does not match the URL")
    r = governance.upsert_rule(session, p, set_id, {**rule, "code": code})
    return r.definition


@router.delete("/rule-sets/{set_id}/rules/{code}", status_code=204)
def delete_rule(set_id: int, code: str, session: Session = Depends(get_session),
                p: Principal = Depends(require("rules:write"))):
    governance.delete_rule(session, p, set_id, code)


@router.put("/rule-sets/{set_id}/engine")
def update_engine(set_id: int, engine: dict, session: Session = Depends(get_session),
                  p: Principal = Depends(require("rules:write"))):
    return governance.update_engine(session, p, set_id, engine).engine


@router.post("/rule-sets/{set_id}/validate")
def validate(set_id: int, session: Session = Depends(get_session), _: Principal = Depends(require("rules:read"))):
    errors = governance.validation_errors(session, governance.get_set(session, set_id))
    return {"valid": not errors, "errors": errors}


@router.post("/rule-sets/{set_id}/simulate")
def simulate_set(set_id: int, body: schemas.SimulateBody, session: Session = Depends(get_session),
                 _: Principal = Depends(require("rules:simulate"))):
    if body.end < body.start:
        raise Invalid("end is before start")
    return simulate(session, set_id, body.start, body.end, body.farm_ids, body.step_days)


@router.post("/rule-sets/{set_id}/submit")
def submit(set_id: int, body: schemas.SubmitBody, session: Session = Depends(get_session),
           p: Principal = Depends(require("rules:write"))):
    return serializers.rule_set(governance.submit(session, p, set_id, body.change_note), full=False)


@router.post("/rule-sets/{set_id}/reviews")
def review(set_id: int, body: schemas.Review, session: Session = Depends(get_session),
           p: Principal = Depends(require("rules:approve"))):
    return serializers.rule_set(governance.review(session, p, set_id, body.decision, body.comment), full=False)


@router.post("/rule-sets/{set_id}/activate")
def activate(set_id: int, session: Session = Depends(get_session), p: Principal = Depends(require("rules:activate"))):
    return serializers.rule_set(governance.activate(session, p, set_id), full=False)


@router.post("/rules/test")
def test_rule(body: schemas.TestRuleBody, session: Session = Depends(get_session),
              _: Principal = Depends(require("rules:simulate"))):
    """Evaluate one rule definition against one farm on one date and return the full explanation."""
    try:
        rule = RuleDef.model_validate(body.rule)
    except ValidationError as e:
        raise Invalid("rule definition is invalid", details=e.errors(include_url=False)) from e
    farm = session.get(Farm, body.farm_id)
    if not farm:
        raise NotFound(f"farm {body.farm_id} not found")
    if body.rule_set_id:
        rs = governance.get_set(session, body.rule_set_id)
    else:  # engine settings of the live set of the first programme covering this farm
        rs = next((governance.get_live(session, p.code)
                   for p in governance.programmes_for_farm(session, farm.region_code, farm.crop_code)
                   if governance.get_live(session, p.code)), None)
    engine = governance.load_doc(rs).engine if rs else EngineSettings()
    ctxs = build_contexts(session, body.as_of, engine, [body.farm_id])
    if not ctxs:
        raise Invalid("farm is not monitored (no valid boundary or trusted GPS pin)")
    o = evaluate_rule(rule, ctxs[0], engine)
    return {"status": o.status, "confidence": o.confidence, "used_fallback": o.used_fallback, "reason": o.reason,
            "summary": summarize(o.trace) if o.trace else [], "trace": o.trace.to_dict() if o.trace else None}


@router.get("/rule-runs")
def runs(limit: int = 50, session: Session = Depends(get_session), _: Principal = Depends(require("rules:read"))):
    rows = session.scalars(select(RuleRun).order_by(RuleRun.id.desc()).limit(min(limit, 500)))
    return [{"id": r.id, "rule_set_id": r.rule_set_id, "as_of": r.as_of, "trigger": r.trigger,
             "started_at": r.started_at, "finished_at": r.finished_at, "farms_evaluated": r.farms_evaluated,
             "stats": r.stats} for r in rows]
