"""Postgres work queue. Claim with FOR UPDATE SKIP LOCKED so any number of workers can run safely.
Failed jobs retry with exponential backoff, then go to 'dead' for an operator to inspect."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Job


def enqueue(
    session: Session,
    kind: str,
    payload: dict | None = None,
    *,
    dedupe_key: str | None = None,
    delay_s: int = 0,
    priority: int = 0,
    max_attempts: int = 5,
    pull_id: int | None = None,
) -> int | None:
    """Returns the job id, or None when an identical job (same dedupe_key) is already queued or running."""
    stmt = (
        insert(Job)
        .values(kind=kind, payload=payload or {}, dedupe_key=dedupe_key, priority=priority, max_attempts=max_attempts,
                pull_id=pull_id,
                run_after=datetime.now(UTC) + timedelta(seconds=delay_s))
        .on_conflict_do_nothing(
            index_elements=["dedupe_key"],
            index_where=text("status in ('queued','running') and dedupe_key is not null"),
        )
        .returning(Job.id)
    )
    return session.execute(stmt).scalar()


def claim(session: Session, worker_id: str, kinds: list[str] | None = None) -> Job | None:
    now = datetime.now(UTC)
    q = (
        select(Job.id)
        .where(Job.status == "queued", Job.run_after <= now)
        .order_by(Job.priority.desc(), Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if kinds:
        q = q.where(Job.kind.in_(kinds))
    job_id = session.scalar(q)
    if job_id is None:
        return None
    session.execute(
        update(Job).where(Job.id == job_id)
        .values(status="running", locked_by=worker_id, locked_at=now, attempts=Job.attempts + 1)
    )
    session.commit()
    return session.get(Job, job_id, populate_existing=True)


def complete(session: Session, job: Job, result: dict | None = None) -> None:
    job.status, job.result, job.finished_at, job.last_error = "succeeded", result, datetime.now(UTC), None
    session.commit()


def fail(session: Session, job: Job, error: str) -> None:
    job.last_error = error[:4000]
    if job.attempts >= job.max_attempts:
        job.status, job.finished_at = "dead", datetime.now(UTC)
    else:
        job.status = "queued"
        job.run_after = datetime.now(UTC) + timedelta(seconds=min(60 * 2 ** (job.attempts - 1), 3600))
    job.locked_by = job.locked_at = None
    session.commit()


def reclaim_stale(session: Session) -> int:
    """Requeue jobs whose worker died (container killed, timeout)."""
    cutoff = datetime.now(UTC) - timedelta(seconds=get_settings().job_visibility_timeout_s)
    stale = (Job.status == "running", Job.locked_at < cutoff)
    # A job that keeps killing its worker (out of memory, timeout) must not loop forever.
    dead = session.execute(
        update(Job).where(*stale, Job.attempts >= Job.max_attempts)
        .values(status="dead", locked_by=None, locked_at=None, finished_at=datetime.now(UTC),
                last_error="worker lost on the last attempt (visibility timeout)")
    )
    res = session.execute(
        update(Job).where(*stale)
        .values(status="queued", locked_by=None, locked_at=None, last_error="reclaimed after visibility timeout")
    )
    session.commit()
    return (res.rowcount or 0) + (dead.rowcount or 0)
