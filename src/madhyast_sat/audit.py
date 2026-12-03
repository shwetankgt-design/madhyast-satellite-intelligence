"""Append-only audit trail for every change made by a person or the system."""

import structlog
from sqlalchemy.orm import Session

from .models import AuditLog


def record(
    session: Session,
    action: str,
    entity: str,
    entity_id: object,
    *,
    actor_id: int | None = None,
    actor_label: str = "system",
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    session.add(
        AuditLog(
            actor_id=actor_id,
            actor_label=actor_label,
            action=action,
            entity=entity,
            entity_id=str(entity_id),
            before=before,
            after=after,
            request_id=request_id,
        )
    )
