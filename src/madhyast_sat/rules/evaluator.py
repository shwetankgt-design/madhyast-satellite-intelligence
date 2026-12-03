"""Evaluates a rule against a FarmContext with three-valued logic (True / False / None = unknown) and
returns a trace that explains every leaf: value, threshold and why. The trace is stored as alert evidence."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from ..calendar import stages_on
from . import dsl
from .context import FarmContext
from .metrics import METRICS, NO_DATA_AGE, Env, compare


@dataclass
class Trace:
    kind: str
    result: bool | None
    label: str = ""
    detail: dict[str, Any] = field(default_factory=dict)
    children: list[Trace] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RuleOutcome:
    code: str
    status: str  # fired | not_fired | unknown | out_of_scope | disabled
    confidence: str = "high"
    used_fallback: bool = False
    clear: bool | None = None
    trace: Trace | None = None
    reason: str = ""

    @property
    def fired(self) -> bool:
        return self.status == "fired"


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".")
    return str(v)


def _leaf(c: Any, env: Env) -> Trace:
    fn = METRICS[c.metric]
    params = c.model_dump(exclude={"op", "value", "label", "persist", "metric"})
    label = c.label or f"{c.metric}({', '.join(f'{k}={v}' for k, v in params.items())})"
    offsets = range(c.persist or 1)
    results, values, details = [], [], []
    for off in offsets:
        v, d = fn(c, env, off)
        results.append(compare(v, c.op, c.value))
        values.append(v)
        details.append(d)
    if any(r is False for r in results):
        res: bool | None = False
    elif all(r is True for r in results):
        res = True
    else:
        res = None
    detail = {"metric": c.metric, "params": params, "op": c.op, "threshold": c.value, "value": values[0], **details[0]}
    if c.persist:
        detail["persist"] = {"required": c.persist, "values": values, "results": results}
    mark = {True: "met", False: "not met", None: "unknown"}[res]
    reason = details[0].get("reason")
    shown = _fmt(values[0]) if values[0] is not None else "n/a"
    if c.metric == "data.age_days" and values[0] == NO_DATA_AGE:
        shown = "no clear image on record"
    suffix = f", {reason})" if reason and res is None else ")"
    detail["text"] = f"{label}: {shown} {c.op} {_fmt(c.value)} ({mark}{suffix}"
    return Trace("condition", res, label, detail)


def evaluate_node(node: Any, env: Env) -> Trace:
    if isinstance(node, dsl.AllNode):
        kids = [evaluate_node(n, env) for n in node.all]
        rs = [k.result for k in kids]
        res = False if False in rs else (True if all(r is True for r in rs) else None)
        return Trace("all", res, children=kids)
    if isinstance(node, dsl.AnyNode):
        kids = [evaluate_node(n, env) for n in node.any]
        rs = [k.result for k in kids]
        res = True if True in rs else (False if all(r is False for r in rs) else None)
        return Trace("any", res, children=kids)
    if isinstance(node, dsl.NotNode):
        kid = evaluate_node(node.not_, env)
        return Trace("not", None if kid.result is None else not kid.result, children=[kid])
    return _leaf(node, env)


def _referenced_collections(node: Any, ctx: FarmContext) -> set[str]:
    return {
        ctx.index_collection[c.index]
        for c in dsl.iter_conditions(node)
        if getattr(c, "index", None) and c.index in ctx.index_collection
    }


def _data_age(ctx: FarmContext, collections: set[str], env: Env) -> int | None:
    days = [
        p.day
        for index, pts in ctx.series.items()
        if ctx.index_collection.get(index) in collections
        for p in pts
        if p.day <= ctx.as_of and p.valid_fraction >= env.min_valid_fraction
    ]
    return (ctx.as_of - max(days)).days if days else None


def canopy_threshold(ctx: FarmContext, engine: dsl.EngineSettings) -> float | None:
    if engine.use_crop_canopy_threshold and ctx.attrs.get("crop_canopy_ndvi_min") is not None:
        return ctx.attrs["crop_canopy_ndvi_min"]
    return engine.min_canopy_ndvi


def evaluate_rule(rule: dsl.RuleDef, ctx: FarmContext, engine: dsl.EngineSettings) -> RuleOutcome:
    if not rule.enabled:
        return RuleOutcome(rule.code, "disabled")
    sc = rule.scope
    env = Env(ctx, engine, sc.min_valid_fraction)

    if sc.crops and ctx.attrs.get("crop") not in sc.crops:
        return RuleOutcome(rule.code, "out_of_scope", reason=f"crop {ctx.attrs.get('crop')} not in scope")
    if sc.regions and ctx.attrs.get("region") not in sc.regions:
        return RuleOutcome(rule.code, "out_of_scope", reason=f"region {ctx.attrs.get('region')} not in scope")
    if sc.areas and not set(sc.areas) & set(ctx.attrs.get("admin_names") or []):
        return RuleOutcome(rule.code, "out_of_scope", reason="admin area not in scope")
    if sc.months and ctx.as_of.month not in sc.months:
        return RuleOutcome(rule.code, "out_of_scope", reason=f"runs in months {sc.months}")
    if sc.stages:
        if not ctx.calendar:
            return RuleOutcome(rule.code, "unknown", reason="rule is stage-based but no crop calendar is configured")
        if not set(sc.stages) & set(stages_on(ctx.calendar, ctx.as_of)):
            return RuleOutcome(rule.code, "out_of_scope", reason=f"runs in stages {sc.stages}")
    if ctx.attrs.get("tier") not in sc.tiers:
        return RuleOutcome(rule.code, "out_of_scope", reason=f"farm tier {ctx.attrs.get('tier')} not in scope")
    canopy, threshold = ctx.attrs.get("canopy_ndvi"), canopy_threshold(ctx, engine)
    if rule.category != "data_quality" and threshold is not None and canopy is not None and canopy < threshold:
        return RuleOutcome(rule.code, "out_of_scope",
                           reason=f"mapped location does not show {ctx.attrs.get('crop') or 'crop'} canopy "
                                  f"(median NDVI {canopy:.2f} < {threshold:.2f})")
    if sc.require is not None:
        req = evaluate_node(sc.require, env)
        if req.result is not True:
            return RuleOutcome(rule.code, "out_of_scope", trace=req, reason="pre-condition not met")

    clear = evaluate_node(rule.lifecycle.clear_when, env).result if rule.lifecycle.clear_when else None
    collections = _referenced_collections(rule.when, ctx)
    age = _data_age(ctx, collections, env) if collections else 0

    if collections and (age is None or age > sc.max_data_age_days):
        fb = rule.fallback
        if fb and (age is None or age >= fb.after_data_age_days):
            t = evaluate_node(fb.when, env)
            t.detail["fallback"] = {"data_age_days": age, "note": fb.note}
            status = {True: "fired", False: "not_fired", None: "unknown"}[t.result]
            return RuleOutcome(rule.code, status, fb.confidence, True, clear, t, "evaluated on fallback signal")
        return RuleOutcome(
            rule.code, "unknown", clear=clear, reason=f"data too old ({age if age is not None else 'none'} days)"
        )

    t = evaluate_node(rule.when, env)
    status = {True: "fired", False: "not_fired", None: "unknown"}[t.result]
    return RuleOutcome(rule.code, status, "high", False, clear, t)


def summarize(trace: Trace) -> list[str]:
    """Flat list of human-readable leaf explanations."""
    if trace.kind == "condition":
        return [trace.detail.get("text", trace.label)]
    out: list[str] = []
    for k in trace.children:
        out.extend(summarize(k))
    return out
