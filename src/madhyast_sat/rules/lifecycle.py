"""Turns rule outcomes into alerts.

fired      -> new alert, or update the open one (occurrences, evidence, escalation)
             suppressed if the same farm+rule closed within the cooldown
not fired  -> counts towards auto-clear (hysteresis: N consecutive clear evaluations)
unknown    -> no change (never clear an alert because data is missing)"""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import OPEN_ALERT_STATUSES, Alert, AlertEvent, AppUser, Farm, Farmer, Notification
from .dsl import RuleDef
from .evaluator import RuleOutcome, summarize

ENGINE = "Rule engine"
_PRIORITY_UP = {"low": "medium", "medium": "high", "high": "high"}
_CHANNEL_MAP = {"lrp_app": "webhook", "webhook": "webhook", "whatsapp_lrp": "whatsapp",
                "whatsapp_farmer": "whatsapp", "log": "log"}


def _evidence(outcome: RuleOutcome, rule: RuleDef, set_label: str) -> dict:
    return {
        "rule_set": set_label,
        "rule": rule.code,
        "confidence": outcome.confidence,
        "used_fallback": outcome.used_fallback,
        "summary": summarize(outcome.trace) if outcome.trace else [],
        "trace": outcome.trace.to_dict() if outcome.trace else None,
    }


def _obs_date(outcome: RuleOutcome):
    from datetime import date

    def walk(t):
        if t is None:
            return None
        if t.kind == "condition" and t.detail.get("obs_date"):
            return t.detail["obs_date"]
        for k in t.children:
            v = walk(k)
            if v:
                return v
        return None

    v = walk(outcome.trace)
    return date.fromisoformat(v) if v else None


class AlertWriter:
    def __init__(self, session: Session, rule_set_id: int, set_label: str, rules: dict[str, RuleDef],
                 programme_code: str, stale_days: int = 12, as_of=None):
        self.s = session
        self.stale_days = stale_days
        self.as_of = as_of  # evaluation date: data age is measured from here, not from the wall clock
        self.programme_code = programme_code
        self.rule_set_id = rule_set_id
        self.set_label = set_label
        self.rules = rules
        self.now = datetime.now(UTC)
        self.stats: dict[str, Counter] = defaultdict(Counter)
        self.settings = get_settings()
        self._open: dict[tuple[int, str], Alert] = {}
        self._recent_closed: dict[tuple[int, str], datetime] = {}
        self._officers: list[AppUser] = []
        self._load_counts: Counter = Counter()

    def preload(self, farm_ids: list[int]) -> None:
        for a in self.s.scalars(
            select(Alert).where(Alert.farm_id.in_(farm_ids), Alert.programme_code == self.programme_code,
                                Alert.status.in_(OPEN_ALERT_STATUSES))
        ):
            self._open[(a.farm_id, a.rule_code)] = a
        horizon = self.now - timedelta(days=max((r.lifecycle.cooldown_days for r in self.rules.values()), default=0))
        for fid, code, closed in self.s.execute(
            select(Alert.farm_id, Alert.rule_code, func.max(Alert.closed_at))
            .where(Alert.farm_id.in_(farm_ids), Alert.programme_code == self.programme_code,
                   Alert.closed_at >= horizon)
            .group_by(Alert.farm_id, Alert.rule_code)
        ):
            self._recent_closed[(fid, code)] = closed
        self._officers = list(self.s.scalars(
            select(AppUser).where(AppUser.active, AppUser.roles.any("field_officer"))
        ))
        for uid, n in self.s.execute(
            select(Alert.assignee_id, func.count()).where(Alert.status.in_(OPEN_ALERT_STATUSES),
                                                          Alert.assignee_id.is_not(None))
            .group_by(Alert.assignee_id)
        ):
            self._load_counts[uid] = n

    def _assignee(self, farm: Farm) -> AppUser | None:
        """Most specific territory match (village > taluk > district > region), then least-loaded."""
        names = [a["name"] for a in farm.admin_path or []]
        scored = [(territory_score(u, farm.region_code, names), u) for u in self._officers]
        scored = [(sc, u) for sc, u in scored if sc > 0]
        if not scored:
            return None
        top = max(sc for sc, _ in scored)
        cands = [u for sc, u in scored if sc == top]
        u = min(cands, key=lambda x: (self._load_counts[x.id], x.id))
        self._load_counts[u.id] += 1
        return u

    def _event(self, alert: Alert, event: str, note: str, frm=None, to=None, data=None) -> None:
        alert.events.append(AlertEvent(actor_label=ENGINE, event=event, from_status=frm, to_status=to, note=note,
                                       data=data or {}))

    def apply(self, farm: Farm, outcome: RuleOutcome) -> None:
        rule = self.rules[outcome.code]
        st = self.stats[rule.code]
        st[outcome.status] += 1
        if outcome.used_fallback:
            st["fallback"] += 1
        key = (farm.id, rule.code)
        open_alert = self._open.get(key)

        if outcome.fired:
            if open_alert:
                self._update(open_alert, rule, outcome, st)
            elif (closed := self._recent_closed.get(key)) and closed >= self.now - timedelta(
                days=rule.lifecycle.cooldown_days
            ):
                st["suppressed"] += 1
            else:
                self._create(farm, rule, outcome, st)
            return

        # A verified item carries a field outcome waiting for an agronomist to close it: never auto-clear it.
        if open_alert and open_alert.status != "verified" and outcome.status in ("not_fired", "unknown"):
            cleared = outcome.clear if rule.lifecycle.clear_when else (outcome.status == "not_fired")
            if cleared:
                open_alert.clear_streak += 1
                if open_alert.clear_streak >= rule.lifecycle.clear_after_evaluations:
                    frm = open_alert.status
                    open_alert.status, open_alert.closed_at = "cleared", self.now
                    open_alert.close_reason = f"condition cleared on {open_alert.clear_streak} evaluations"
                    self._event(open_alert, "auto_cleared", open_alert.close_reason, frm, "cleared")
                    del self._open[key]
                    st["cleared"] += 1

    def _update(self, a: Alert, rule: RuleDef, outcome: RuleOutcome, st: Counter) -> None:
        a.occurrences += 1
        a.last_seen_at = self.now
        a.clear_streak = 0
        a.obs_date = _obs_date(outcome) or a.obs_date
        if outcome.confidence == "high" or a.confidence != "high":
            a.confidence = outcome.confidence
            a.evidence = _evidence(outcome, rule, self.set_label)
        st["updated"] += 1
        esc = rule.lifecycle.escalate_after_occurrences
        if esc and a.occurrences >= esc and a.priority != "high":
            old, a.priority = a.priority, _PRIORITY_UP[a.priority]
            self._event(a, "escalated", f"seen {a.occurrences} times; priority {old} -> {a.priority}")
            st["escalated"] += 1

    def _create(self, farm: Farm, rule: RuleDef, outcome: RuleOutcome, st: Counter) -> None:
        """New board item. FR-AI-01: high priority, low confidence or stale data waits for agronomist approval;
        everything else is auto-approved and dispatched to the LRP covering the farm."""
        act = rule.action
        obs = _obs_date(outcome)
        age = ((self.as_of or self.now.date()) - obs).days if obs else None
        stale = age is not None and age > self.stale_days
        needs_approval = act.priority == "high" or outcome.confidence != "high" or stale
        evidence = _evidence(outcome, rule, self.set_label)
        evidence.update({"channels": list(act.channels), "template": act.template,
                         "translations": {k: v.model_dump() for k, v in act.translations.items()}})
        a = Alert(
            farm_id=farm.id, programme_code=self.programme_code, rule_code=rule.code, rule_set_id=self.rule_set_id,
            item_type="dq" if rule.category == "data_quality" else "crop", category=rule.category,
            severity=rule.severity, priority=act.priority, confidence=outcome.confidence, status="new",
            title=("Scout first: " if stale else "") + act.title, advice=act.advice, obs_date=obs,
            data_age_days=age, stale=stale, requires_approval=needs_approval,
            first_fired_at=self.now, last_seen_at=self.now, evidence=evidence,
            due_at=self.now + timedelta(days=act.due_days),
        )
        why = "; ".join(evidence["summary"][:3])
        self._event(a, "created", f"{rule.code} ({self.set_label}): {why}", None, "new")
        self.s.add(a)
        self.s.flush()
        self._open[(farm.id, rule.code)] = a
        st["new"] += 1
        if needs_approval:
            reason = "stale data, scout first" if stale else ("high priority" if act.priority == "high"
                                                             else f"{outcome.confidence} confidence")
            self._event(a, "awaiting_approval", f"needs agronomist approval ({reason})")
            return
        a.status = "approved"
        self._event(a, "auto_approved", "within the approved package of practices, normal priority", "new", "approved")
        assignee = self._assignee(farm)
        if assignee:
            dispatch(self.s, a, farm, assignee, ENGINE)
            st["dispatched"] += 1


def dispatch(session: Session, a: Alert, farm: Farm | None, assignee: AppUser, actor_label: str,
             actor_id: int | None = None) -> None:
    """Approved -> In field: assign the LRP and send the task card (outbox)."""
    frm = a.status
    a.assignee_id, a.status = assignee.id, "in_field"
    a.events.append(AlertEvent(actor_id=actor_id, actor_label=actor_label, event="dispatched", from_status=frm,
                               to_status="in_field", note=f"task card sent to {assignee.name or assignee.subject}"))
    notify_dispatch(session, a, farm, assignee)


def notify_dispatch(session: Session, a: Alert, farm: Farm | None, assignee: AppUser | None) -> None:
    settings = get_settings()
    enabled = set(settings.notify_channels_enabled)
    ev = a.evidence or {}
    payload = {"alert_id": a.id, "programme": a.programme_code, "farm": farm.external_id if farm else None,
               "area": a.area_name, "crop": farm.crop_code if farm else None, "rule": a.rule_code, "title": a.title,
               "advice": a.advice, "priority": a.priority, "confidence": a.confidence, "stale": a.stale,
               "due": a.due_at.date().isoformat() if a.due_at else None, "translations": ev.get("translations", {})}
    for ch in ev.get("channels") or ["lrp_app"]:
        channel = _CHANNEL_MAP[ch]
        recipient = None
        if ch == "whatsapp_lrp":
            recipient = assignee.phone if assignee else None
        elif ch == "whatsapp_farmer":
            farmer = session.get(Farmer, farm.farmer_id) if farm else None
            recipient = farmer.phone if farmer and farmer.consent_status == "granted" and not a.stale else None
        elif ch in ("lrp_app", "webhook"):
            recipient = settings.webhook_url
        elif ch == "log":
            recipient = "stdout"
        status = "pending" if channel in enabled and recipient else "skipped"
        session.add(Notification(alert_id=a.id, channel=channel, recipient=recipient or "-",
                                 template=ev.get("template", "crop_alert_v1"), payload=payload, status=status,
                                 last_error=None if status == "pending" else
                                 ("channel disabled" if channel not in enabled else "no recipient or consent")))


def escalation_recipients(session: Session, role: str, region_code: str | None, area_names: list[str]) -> list[AppUser]:
    """Active users of a role whose territory covers the place, most specific match only. A user with no territory
    set covers everywhere (e.g. a single agronomy lead for the programme)."""
    users = list(session.scalars(select(AppUser).where(AppUser.active, AppUser.roles.any(role)).order_by(AppUser.id)))
    scored = [(territory_score(u, region_code, area_names), u) for u in users]
    covering = [(sc, u) for sc, u in scored if sc > 0]
    if covering:
        top = max(sc for sc, _ in covering)
        return [u for sc, u in covering if sc == top]
    return [u for u in users if not (u.territory or {}).get("areas") and not (u.territory or {}).get("regions")]


def notify_escalation(session: Session, a: Alert, farm: Farm | None, users: list[AppUser], level: int) -> None:
    """Outbox rows telling the FPO manager (level 1) or agronomy lead (level 2) about overdue field work.
    WhatsApp when the user has a phone number, otherwise the organisation's webhook (its own app or e-mail relay)."""
    settings = get_settings()
    enabled = set(settings.notify_channels_enabled)
    payload = {"alert_id": a.id, "programme": a.programme_code, "farm": farm.external_id if farm else None,
               "area": a.area_name, "rule": a.rule_code, "title": f"Overdue: {a.title}", "priority": a.priority,
               "due": a.due_at.date().isoformat() if a.due_at else None, "escalation_level": level,
               "advice": f"Field work assigned on the board is past its due date (level {level} escalation).",
               "assignee_id": a.assignee_id}
    for u in users:
        channel, recipient = ("whatsapp", u.phone) if u.phone else ("webhook", settings.webhook_url)
        status = "pending" if channel in enabled and recipient else "skipped"
        session.add(Notification(alert_id=a.id, channel=channel, recipient=recipient or "-",
                                 template="escalation_v1", payload={**payload, "to_user": u.subject}, status=status,
                                 last_error=None if status == "pending" else
                                 ("channel disabled" if channel not in enabled else "no recipient")))


def territory_score(user: AppUser, region_code: str | None, area_names: list[str]) -> int:
    """How specifically a field officer's territory covers a place. area_names run broad -> specific
    (district, taluk, village), so a village match beats a taluk match, which beats a district match."""
    t = user.territory or {}
    areas = set(t.get("areas", []))
    best = max((i + 2 for i, n in enumerate(area_names) if n in areas), default=0)
    if not best and region_code and region_code in t.get("regions", []):
        best = 1
    return best


def pick_officer(session: Session, region_code: str | None, area_names) -> AppUser | None:
    """Most specific territory match first, then the least-loaded officer."""
    names = list(area_names)
    officers = [(territory_score(u, region_code, names), u)
                for u in session.scalars(select(AppUser).where(AppUser.active, AppUser.roles.any("field_officer")))]
    officers = [(sc, u) for sc, u in officers if sc > 0]
    if not officers:
        return None
    top = max(sc for sc, _ in officers)
    cands = [u for sc, u in officers if sc == top]
    loads = dict(session.execute(
        select(Alert.assignee_id, func.count()).where(Alert.status.in_(OPEN_ALERT_STATUSES),
                                                      Alert.assignee_id.in_([u.id for u in cands]))
        .group_by(Alert.assignee_id)).all())
    return min(cands, key=lambda u: (loads.get(u.id, 0), u.id))


def expire_alerts(session: Session, rules: dict[str, dict[str, RuleDef]], default_days: int = 30) -> int:
    """rules: programme_code -> rule_code -> rule (live sets)."""
    now = datetime.now(UTC)
    n = 0
    # Only items nobody has acted on yet expire; work in the field is finished by people, not by a timer.
    for a in session.scalars(select(Alert).where(Alert.status.in_(("new", "in_review", "approved")))):
        if (a.evidence or {}).get("manual"):
            continue
        r = rules.get(a.programme_code, {}).get(a.rule_code)
        days = r.lifecycle.expire_after_days if r else default_days
        if a.last_seen_at < now - timedelta(days=days):
            frm = a.status
            a.status, a.closed_at, a.close_reason = "expired", now, f"not seen for {days} days"
            a.events.append(AlertEvent(actor_label=ENGINE, event="expired", from_status=frm, to_status="expired",
                                       note=a.close_reason))
            n += 1
    return n
