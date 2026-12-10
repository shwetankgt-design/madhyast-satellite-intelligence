"""Worker loop. `drain=True` exits when the queue is empty (Cloud Run Jobs); otherwise it polls forever."""

import os
import signal
import socket
import time
import traceback
from datetime import UTC, datetime

from croniter import croniter
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import new_session
from ..logging import log
from ..models import PULL_ACTIVE, DataPull, Schedule
from .handlers import HANDLERS
from .queue import claim, complete, enqueue, fail, reclaim_stale

_stop = False
RECLAIM_EVERY_S = 60


def _on_signal(*_):
    global _stop
    _stop = True


def run_worker(drain: bool = False, kinds: list[str] | None = None, max_jobs: int | None = None) -> int:
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    done = 0
    session = new_session()
    last_reclaim = 0.0
    try:
        while not _stop and (max_jobs is None or done < max_jobs):
            if time.monotonic() - last_reclaim > RECLAIM_EVERY_S:  # also catches jobs of workers that died later
                reclaim_stale(session)
                for pid in session.scalars(select(DataPull.id).where(DataPull.status.in_(PULL_ACTIVE))).all():
                    _refresh_pull(pid)  # a reclaimed job may have been the pull's last one
                last_reclaim = time.monotonic()
            job = claim(session, worker_id, kinds)
            if job is None:
                if drain:
                    break
                time.sleep(get_settings().worker_poll_interval_s)
                continue
            started = time.monotonic()
            log.info("job started", job_id=job.id, kind=job.kind, attempt=job.attempts)
            work = new_session()
            try:
                result = HANDLERS[job.kind](work, job.payload)
                work.commit()
                complete(session, job, result)
                log.info("job succeeded", job_id=job.id, kind=job.kind, seconds=round(time.monotonic() - started, 1))
            except Exception as e:
                work.rollback()
                fail(session, job, f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=8)}")
                log.error("job failed", job_id=job.id, kind=job.kind, error=str(e), status=job.status)
            finally:
                work.close()
            if job.pull_id:
                _refresh_pull(job.pull_id)
            done += 1
    finally:
        session.close()
    return done


def _refresh_pull(pull_id: int) -> None:
    """Roll the pull's status and counts forward. Never let bookkeeping take the worker down."""
    from ..ingest.pulls import refresh

    s = new_session()
    try:
        refresh(s, pull_id)
        s.commit()
    except Exception as e:  # noqa: BLE001
        s.rollback()
        log.error("pull refresh failed", pull_id=pull_id, error=str(e))
    finally:
        s.close()


def scheduler_tick(session: Session, now: datetime | None = None) -> list[str]:
    """Enqueue every schedule that is due. Idempotent: the dedupe key is schedule name + slot time."""
    now = now or datetime.now(UTC)
    fired = []
    for sch in session.scalars(select(Schedule).where(Schedule.enabled).with_for_update(skip_locked=True)):
        if sch.next_run_at is None:
            sch.next_run_at = croniter(sch.cron, now).get_next(datetime)
            continue
        if sch.next_run_at <= now:
            slot = sch.next_run_at
            enqueue(session, sch.job_kind, dict(sch.payload), dedupe_key=f"schedule:{sch.name}:{slot.isoformat()}")
            sch.last_run_at = now
            sch.next_run_at = croniter(sch.cron, now).get_next(datetime)
            fired.append(sch.name)
    return fired
