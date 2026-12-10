"""Job kind -> handler. Every handler runs in its own transaction and must be safe to retry."""

from collections.abc import Callable
from datetime import date

from sqlalchemy.orm import Session

from .. import analytics
from ..errors import Conflict, Invalid
from ..ingest import pulls
from ..notify.dispatcher import dispatch
from ..processing.pipeline import backfill_farm, process_scene
from ..rules.runner import run_evaluation, run_expiry, too_old_for_live_run
from ..weather.nasa_power import refresh as refresh_weather


def _d(v: str | None) -> date | None:
    return date.fromisoformat(v) if v else None


def h_ingest(s: Session, p: dict) -> dict:
    """Scheduled search: opens a catch-up pull (from the watermark to today) unless one is already running."""
    try:
        pull = pulls.create_pull(s, collection=p.get("collection", "sentinel-2-l2a"), region_code=p.get("region"),
                                 start=None, end=None, mode="incremental", trigger="schedule",
                                 reason="scheduled catch-up")
    except (Conflict, Invalid) as e:
        return {"skipped": e.message}
    return {"pull_id": pull.id, "chunks": pull.chunks_total, "start": pull.start_date.isoformat(),
            "end": pull.end_date.isoformat()}


def h_pull_chunk(s: Session, p: dict) -> dict:
    return pulls.run_chunk(s, p)


def h_process(s: Session, p: dict) -> dict:
    return process_scene(s, int(p["scene_id"]), p.get("farm_ids"))


def h_backfill(s: Session, p: dict) -> dict:
    return backfill_farm(s, int(p["farm_id"]), int(p.get("days", 120)))


def h_weather(s: Session, p: dict) -> dict:
    return refresh_weather(s, int(p.get("days", 20)), _d(p.get("end")))


def h_evaluate(s: Session, p: dict) -> dict:
    as_of = _d(p.get("as_of")) or date.today()
    if too_old_for_live_run(as_of):  # e.g. a queued job for a historical scene: never raise work items for the past
        return {"skipped": f"as_of {as_of} is older than the live-run window; use simulate for history"}
    runs = run_evaluation(s, as_of, p.get("trigger", "job"), p.get("farm_ids"), p.get("programme"))
    return {"runs": [{"run_id": r.id, "rule_set_id": r.rule_set_id, "farms": r.farms_evaluated} for r in runs]}


def h_baselines(s: Session, p: dict) -> dict:
    return analytics.compute_baselines(s, int(p.get("years", 5)))


def h_expire(s: Session, p: dict) -> dict:
    return {"expired": run_expiry(s)}


def h_escalate(s: Session, p: dict) -> dict:
    from ..workflow import escalate_overdue

    return escalate_overdue(s)


def h_dispatch(s: Session, p: dict) -> dict:
    return dispatch(s)


HANDLERS: dict[str, Callable[[Session, dict], dict]] = {
    "ingest_scenes": h_ingest,
    "pull_chunk": h_pull_chunk,
    "process_scene": h_process,
    "backfill_farm": h_backfill,
    "fetch_weather": h_weather,
    "evaluate_rules": h_evaluate,
    "compute_baselines": h_baselines,
    "expire_alerts": h_expire,
    "dispatch_notifications": h_dispatch,
    "escalate_overdue": h_escalate,
}
