"""Rule set lifecycle: draft -> in_review -> approved -> live -> retired. Each programme (regions x crops) has its
own rule sets and exactly one live set, so a change for coffee in Brazil never waits on arecanut in India.

- Only drafts are editable. Editing a live set means cloning it into a new draft.
- The author and the submitter cannot approve. N distinct approvers are required (default 2).
- One rejection sends the set back to draft and clears approvals.
- Activation is atomic: the previous live set is retired in the same transaction.
- Rollback re-activates a retired set that was approved before."""

import copy
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..config import get_settings
from ..errors import Conflict, Forbidden, Invalid, NotFound
from ..models import Crop, CropCalendar, IndexDefinition, Programme, Region, RuleSet, RuleSetApproval, RuleSetRule
from ..security import Principal
from .dsl import EngineSettings, RuleDef, RuleSetDoc, semantic_errors
from .loader import known_attrs
from .templates import TEMPLATES


def _now() -> datetime:
    return datetime.now(UTC)


def get_set(session: Session, set_id: int, *, lock: bool = False) -> RuleSet:
    q = select(RuleSet).where(RuleSet.id == set_id)
    if lock:
        q = q.with_for_update()
    rs = session.scalar(q)
    if rs is None:
        raise NotFound(f"rule set {set_id} not found")
    return rs


def get_programme(session: Session, code: str) -> Programme:
    p = session.get(Programme, code)
    if p is None:
        raise NotFound(f"programme {code} not found")
    return p


def get_live(session: Session, programme_code: str) -> RuleSet | None:
    return session.scalar(select(RuleSet).where(RuleSet.status == "live", RuleSet.programme_code == programme_code))


def programmes_for_farm(session: Session, region_code: str | None, crop_code: str | None) -> list[Programme]:
    return [p for p in session.scalars(select(Programme).where(Programme.enabled))
            if (not p.regions or region_code in p.regions) and (not p.crops or crop_code in p.crops)]


def live_sets(session: Session) -> list[RuleSet]:
    return list(session.scalars(
        select(RuleSet).join(Programme, Programme.code == RuleSet.programme_code)
        .where(RuleSet.status == "live", Programme.enabled).order_by(RuleSet.programme_code)))


def load_doc(rs: RuleSet) -> RuleSetDoc:
    return RuleSetDoc.model_validate({"engine": rs.engine or {}, "rules": [r.definition for r in rs.rules]})


def to_stored(rule: RuleDef) -> dict:
    """Fully materialised JSON: every default written out and explicit nulls kept (null = "off"), so a later change
    to a code default can never alter an approved rule."""
    return rule.model_dump(mode="json", by_alias=True)


def snapshot(rs: RuleSet) -> dict:
    return {"programme": rs.programme_code, "label": rs.label, "status": rs.status, "engine": rs.engine,
            "rules": {r.code: r.definition for r in rs.rules}}


def validation_errors(session: Session, rs: RuleSet) -> list[str]:
    try:
        doc = load_doc(rs)
    except ValidationError as e:
        return [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]
    indices = set(session.scalars(select(IndexDefinition.code).where(IndexDefinition.enabled)))
    prog = session.get(Programme, rs.programme_code)
    cal_q = select(CropCalendar.stages)
    if prog and prog.crops:
        cal_q = cal_q.where(CropCalendar.crop_code.in_(prog.crops))
    stages = {st["name"] for cal in session.scalars(cal_q) for st in cal}
    errors = semantic_errors(doc, indices, known_attrs(session),
                             known_crops=set(session.scalars(select(Crop.code))),
                             known_regions=set(session.scalars(select(Region.code))),
                             known_stages=stages)
    if not doc.rules:
        errors.append("rule set has no rules")
    return errors


def _require_draft(rs: RuleSet) -> None:
    if rs.status != "draft":
        raise Conflict(f"rule set {rs.label} is {rs.status}; only drafts can be edited")


def create_draft(session: Session, actor: Principal, programme_code: str, label: str, from_id: int | None,
                 note: str, template: str | None = None) -> RuleSet:
    """New draft for a programme. Source, in order: an explicit set (any programme), a starter template, the
    programme's live set, or empty."""
    get_programme(session, programme_code)
    if session.scalar(select(RuleSet.id).where(RuleSet.programme_code == programme_code, RuleSet.label == label)):
        raise Conflict(f"label {label} already exists in programme {programme_code}")
    if template and template not in TEMPLATES:
        raise Invalid(f"unknown template {template}; available: {sorted(TEMPLATES)}")
    source = get_set(session, from_id) if from_id else (None if template else get_live(session, programme_code))
    rs = RuleSet(programme_code=programme_code, label=label, status="draft", change_note=note,
                 created_by=actor.user_id, parent_id=source.id if source else None,
                 engine=copy.deepcopy(source.engine) if source else EngineSettings().model_dump(),
                 description=source.description if source else "")
    if source:  # deep copy: nested JSON must never be shared with the source set
        rs.rules = [RuleSetRule(code=r.code, definition=copy.deepcopy(r.definition), updated_by=actor.user_id)
                    for r in source.rules]
    elif template:
        doc = RuleSetDoc.model_validate(TEMPLATES[template]["rule_set"])
        rs.engine = doc.engine.model_dump()
        rs.description = TEMPLATES[template]["description"]
        rs.rules = [RuleSetRule(code=r.code, definition=to_stored(r), updated_by=actor.user_id) for r in doc.rules]
    session.add(rs)
    session.flush()
    audit.record(session, "rule_set.create", "rule_set", rs.id, actor_id=actor.user_id, actor_label=actor.label,
                 after={"programme": programme_code, "label": label,
                        "from": source.label if source else template})
    return rs


def upsert_rule(session: Session, actor: Principal, set_id: int, definition: dict) -> RuleSetRule:
    rs = get_set(session, set_id, lock=True)
    _require_draft(rs)
    try:
        rule = RuleDef.model_validate(definition)
    except ValidationError as e:
        raise Invalid("rule definition is invalid", details=e.errors(include_url=False)) from e
    stored = to_stored(rule)
    existing = next((r for r in rs.rules if r.code == rule.code), None)
    before = existing.definition if existing else None
    if existing:
        existing.definition = stored
        existing.updated_by = actor.user_id
    else:
        existing = RuleSetRule(code=rule.code, definition=stored, updated_by=actor.user_id)
        rs.rules.append(existing)
    session.flush()
    audit.record(session, "rule.upsert", "rule_set", f"{rs.id}:{rule.code}", actor_id=actor.user_id,
                 actor_label=actor.label, before=before, after=stored)
    return existing


def delete_rule(session: Session, actor: Principal, set_id: int, code: str) -> None:
    rs = get_set(session, set_id, lock=True)
    _require_draft(rs)
    rule = next((r for r in rs.rules if r.code == code), None)
    if not rule:
        raise NotFound(f"rule {code} not in {rs.label}")
    rs.rules.remove(rule)
    audit.record(session, "rule.delete", "rule_set", f"{rs.id}:{code}", actor_id=actor.user_id,
                 actor_label=actor.label, before=rule.definition)


def update_engine(session: Session, actor: Principal, set_id: int, engine: dict) -> RuleSet:
    rs = get_set(session, set_id, lock=True)
    _require_draft(rs)
    try:
        new = EngineSettings.model_validate(engine).model_dump()
    except ValidationError as e:
        raise Invalid("engine settings are invalid", details=e.errors(include_url=False)) from e
    audit.record(session, "rule_set.engine", "rule_set", rs.id, actor_id=actor.user_id, actor_label=actor.label,
                 before=rs.engine, after=new)
    rs.engine = new
    return rs


def submit(session: Session, actor: Principal, set_id: int, note: str = "") -> RuleSet:
    rs = get_set(session, set_id, lock=True)
    _require_draft(rs)
    errors = validation_errors(session, rs)
    if errors:
        raise Invalid("rule set has validation errors", details=errors)
    rs.status, rs.submitted_by, rs.submitted_at = "in_review", actor.user_id, _now()
    if note:
        rs.change_note = note
    rs.approvals.clear()
    audit.record(session, "rule_set.submit", "rule_set", rs.id, actor_id=actor.user_id, actor_label=actor.label,
                 after=snapshot(rs))
    return rs


def review(session: Session, actor: Principal, set_id: int, decision: str, comment: str) -> RuleSet:
    rs = get_set(session, set_id, lock=True)
    if rs.status != "in_review":
        raise Conflict(f"rule set {rs.label} is {rs.status}, not in review")
    if actor.user_id in (rs.created_by, rs.submitted_by):
        raise Forbidden("the author or submitter of a rule set cannot review it")
    if any(a.approver_id == actor.user_id for a in rs.approvals):
        raise Conflict("you have already reviewed this rule set")
    if decision == "reject" and not comment.strip():
        raise Invalid("a rejection needs a comment")
    rs.approvals.append(RuleSetApproval(approver_id=actor.user_id, decision=decision, comment=comment))
    session.flush()
    if decision == "reject":
        rs.status = "draft"  # reviews are cleared on the next submit; the audit log keeps them
    elif sum(a.decision == "approve" for a in rs.approvals) >= get_settings().rule_approvals_required:
        rs.status = "approved"
    audit.record(session, f"rule_set.{decision}", "rule_set", rs.id, actor_id=actor.user_id,
                 actor_label=actor.label, after={"status": rs.status, "comment": comment})
    return rs


def activate(session: Session, actor: Principal, set_id: int) -> RuleSet:
    rs = get_set(session, set_id, lock=True)
    if rs.status == "retired" and rs.activated_at is None:
        raise Conflict("this set was never live; it cannot be used for rollback")
    if rs.status not in ("approved", "retired"):
        raise Conflict(f"rule set {rs.label} is {rs.status}; it must be approved first")
    current = session.scalar(select(RuleSet).where(RuleSet.status == "live",
                                                   RuleSet.programme_code == rs.programme_code).with_for_update())
    if current and current.id != rs.id:
        current.status, current.retired_at = "retired", _now()
        session.flush()
    action = "rule_set.rollback" if rs.status == "retired" else "rule_set.activate"
    rs.status, rs.activated_by, rs.activated_at, rs.retired_at = "live", actor.user_id, _now(), None
    session.flush()
    audit.record(session, action, "rule_set", rs.id, actor_id=actor.user_id, actor_label=actor.label,
                 before={"programme": rs.programme_code, "live": current.label if current else None},
                 after={"programme": rs.programme_code, "live": rs.label})
    return rs
