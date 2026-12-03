"""Live evaluation run and what-if simulation (backtest) of a rule set."""

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import Conflict
from ..logging import log
from ..models import Alert, Farm, FarmObservation, FieldValidation, RuleRun, RuleSet, ScoutingReport
from .evaluator import evaluate_rule
from .governance import get_live, get_programme, get_set, live_sets, load_doc
from .lifecycle import AlertWriter, expire_alerts
from .loader import build_contexts

# Live runs write board items, so they only make sense for recent data. Older dates go through simulate().
LIVE_RUN_MAX_AGE_DAYS = 30


def too_old_for_live_run(as_of: date) -> bool:
    return as_of < date.today() - timedelta(days=LIVE_RUN_MAX_AGE_DAYS)


def run_evaluation(
    session: Session, as_of: date, trigger: str, farm_ids: list[int] | None = None,
    programme_code: str | None = None,
) -> list[RuleRun]:
    """Evaluate every enabled programme's live rule set (or one programme) on its own farms."""
    sets = [get_live(session, programme_code)] if programme_code else live_sets(session)
    sets = [rs for rs in sets if rs is not None]
    if not sets:
        raise Conflict(f"no live rule set{' for ' + programme_code if programme_code else ''}")
    return [_run_one(session, rs, as_of, trigger, farm_ids) for rs in sets]


def _run_one(session: Session, rs: RuleSet, as_of: date, trigger: str, farm_ids: list[int] | None) -> RuleRun:
    doc = load_doc(rs)
    programme = get_programme(session, rs.programme_code)
    run = RuleRun(rule_set_id=rs.id, as_of=as_of, trigger=trigger)
    session.add(run)
    session.flush()

    contexts = build_contexts(session, as_of, doc.engine, farm_ids, programme=programme)
    rules = {r.code: r for r in doc.rules}
    writer = AlertWriter(session, rs.id, rs.label, rules, rs.programme_code, doc.engine.stale_after_days, as_of)
    writer.preload([c.farm_id for c in contexts])
    farms = {f.id: f for f in session.scalars(select(Farm).where(Farm.id.in_([c.farm_id for c in contexts])))}

    for ctx in contexts:
        for rule in doc.rules:
            writer.apply(farms[ctx.farm_id], evaluate_rule(rule, ctx, doc.engine))

    run.farms_evaluated = len(contexts)
    run.stats = {code: dict(c) for code, c in writer.stats.items()}
    run.finished_at = datetime.now(UTC)
    log.info("rule run finished", run_id=run.id, programme=rs.programme_code, rule_set=rs.label,
             as_of=as_of.isoformat(), farms=len(contexts), new=sum(c["new"] for c in writer.stats.values()))
    return run


def run_expiry(session: Session) -> int:
    rules = {rs.programme_code: {r.code: r for r in load_doc(rs).rules} for rs in live_sets(session)}
    return expire_alerts(session, rules)


def _evaluation_dates(session: Session, start: date, end: date, step_days: int) -> list[date]:
    obs_days = set(session.scalars(
        select(FarmObservation.obs_date).where(FarmObservation.obs_date.between(start, end)).distinct()
    ))
    weekly = {start + timedelta(days=i) for i in range(0, (end - start).days + 1, step_days)}
    return sorted(obs_days | weekly)


def _fires(session: Session, rs: RuleSet, start: date, end: date, farm_ids, step_days: int,
           programme=None) -> dict:
    doc = load_doc(rs)
    base = build_contexts(session, end, doc.engine, farm_ids, since=start,
                          programme=programme or get_programme(session, rs.programme_code))
    fires: dict[str, set[tuple[int, date]]] = defaultdict(set)
    statuses: dict[str, Counter] = defaultdict(Counter)
    for day in _evaluation_dates(session, start, end, step_days):
        for ctx in base:
            c = replace(ctx, as_of=day)
            for rule in doc.rules:
                o = evaluate_rule(rule, c, doc.engine)
                statuses[rule.code][o.status] += 1
                if o.fired:
                    fires[rule.code].add((ctx.farm_id, day))
    return {"fires": fires, "statuses": statuses, "rules": [r.code for r in doc.rules]}


def _score(fires: dict[str, set], truth: list[tuple[int, str, date, str]], window: int = 14) -> dict:
    """Compare simulated firings with field truth: (farm, rule, observed day, outcome)."""
    out: dict[str, dict] = {}
    by_rule: dict[str, list] = defaultdict(list)
    for fid, code, day, outcome in truth:
        by_rule[code].append((fid, day, outcome))
    for code in set(fires) | set(by_rule):
        hits = Counter()
        for fid, day, outcome in by_rule.get(code, []):
            found = any(f == fid and day - timedelta(days=window) <= d <= day for f, d in fires.get(code, ()))
            hits[(outcome, found)] += 1
        tp, fp = hits[("confirmed", True)] + 0.5 * hits[("partial", True)], hits[("not_found", True)]
        positives = sum(v for (o, _), v in hits.items() if o in ("confirmed", "partial", "scouted"))
        found_pos = sum(v for (o, f), v in hits.items() if f and o in ("confirmed", "partial", "scouted"))
        out[code] = {
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(found_pos / positives, 3) if positives else None,
            "truth_records": sum(hits.values()),
        }
    return out


def simulate(
    session: Session, rule_set_id: int, start: date, end: date, farm_ids: list[int] | None = None,
    step_days: int = 7,
) -> dict:
    """Backtest a (draft) rule set over history without writing alerts, side by side with the live set."""
    if (end - start).days > 366:
        raise Conflict("simulation window is limited to one year")
    candidate = get_set(session, rule_set_id)
    programme = get_programme(session, candidate.programme_code)
    live = get_live(session, candidate.programme_code)
    cand = _fires(session, candidate, start, end, farm_ids, step_days, programme)
    cur = _fires(session, live, start, end, farm_ids, step_days, programme) if live and live.id != candidate.id \
        else None

    truth = [
        (fid, code, observed.date(), outcome)
        for fid, code, observed, outcome in session.execute(
            select(Alert.farm_id, Alert.rule_code, FieldValidation.observed_at, FieldValidation.outcome)
            .join(Alert, Alert.id == FieldValidation.alert_id)
            .where(Alert.programme_code == candidate.programme_code,
                   FieldValidation.observed_at.between(start, end + timedelta(days=1)))
        )
    ] + [
        (fid, code, observed.date(), "scouted")
        for fid, code, observed in session.execute(
            select(ScoutingReport.farm_id, ScoutingReport.rule_code, ScoutingReport.observed_at)
            .where(ScoutingReport.observed_at.between(start, end + timedelta(days=1)))
        )
    ]
    cand_score = _score(cand["fires"], truth)
    cur_score = _score(cur["fires"], truth) if cur else {}

    rules = []
    for code in sorted(set(cand["rules"]) | set(cur["rules"] if cur else [])):
        cf = cand["fires"].get(code, set())
        lf = cur["fires"].get(code, set()) if cur else set()
        rules.append({
            "code": code,
            "candidate": {"firings": len(cf), "farms": len({f for f, _ in cf}),
                          "statuses": dict(cand["statuses"].get(code, {})), **cand_score.get(code, {})},
            "live": {"firings": len(lf), "farms": len({f for f, _ in lf}), **cur_score.get(code, {})} if cur else None,
            "only_candidate": len(cf - lf) if cur else None,
            "only_live": len(lf - cf) if cur else None,
        })
    return {"programme": candidate.programme_code, "rule_set": candidate.label,
            "compared_with": live.label if cur else None,
            "start": start.isoformat(), "end": end.isoformat(), "truth_records": len(truth), "rules": rules}
