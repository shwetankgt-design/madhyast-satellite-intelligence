"""Sends pending notifications from the outbox. Each channel is an adapter; failures retry up to 5 times."""

import hashlib
import hmac
import json
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..logging import log
from ..models import Notification

MAX_ATTEMPTS = 5


class ChannelError(RuntimeError):
    pass


def _send_log(n: Notification) -> str:
    log.info("notification", channel="log", template=n.template, payload=n.payload)
    return f"log-{n.id}"


def _send_webhook(n: Notification) -> str:
    s = get_settings()
    body = json.dumps({"id": n.id, "template": n.template, "data": n.payload}, separators=(",", ":"))
    headers = {"Content-Type": "application/json", "Idempotency-Key": f"madhyast-notification-{n.id}"}
    if s.webhook_secret:
        sig = hmac.new(s.webhook_secret.get_secret_value().encode(), body.encode(), hashlib.sha256).hexdigest()
        headers["X-Madhyast-Signature"] = f"sha256={sig}"
    r = httpx.post(n.recipient, content=body, headers=headers, timeout=20)
    if r.status_code >= 300:
        raise ChannelError(f"webhook HTTP {r.status_code}")
    return r.headers.get("X-Request-Id", f"webhook-{n.id}")


def _send_whatsapp(n: Notification) -> str:
    """Meta WhatsApp Cloud API, pre-approved template with body parameters: title, farm, advice, due date."""
    s = get_settings()
    if not (s.whatsapp_phone_number_id and s.whatsapp_access_token):
        raise ChannelError("WhatsApp is not configured")
    p = n.payload
    params = [p.get("title", ""), p.get("farm", ""), p.get("advice", "")[:900], p.get("due") or "-"]
    r = httpx.post(
        f"https://graph.facebook.com/{s.whatsapp_api_version}/{s.whatsapp_phone_number_id}/messages",
        headers={"Authorization": f"Bearer {s.whatsapp_access_token.get_secret_value()}"},
        json={"messaging_product": "whatsapp", "to": n.recipient, "type": "template",
              "template": {"name": n.template, "language": {"code": "en"},
                           "components": [{"type": "body",
                                           "parameters": [{"type": "text", "text": str(x)} for x in params]}]}},
        timeout=20,
    )
    if r.status_code >= 300:
        raise ChannelError(f"WhatsApp HTTP {r.status_code}: {r.text[:200]}")
    return r.json()["messages"][0]["id"]


CHANNELS = {"log": _send_log, "webhook": _send_webhook, "whatsapp": _send_whatsapp}


def dispatch(session: Session, batch: int = 200) -> dict:
    sent = failed = 0
    rows = session.scalars(
        select(Notification).where(Notification.status == "pending").order_by(Notification.id).limit(batch)
        .with_for_update(skip_locked=True)
    ).all()
    for n in rows:
        n.attempts += 1
        try:
            n.provider_message_id = CHANNELS[n.channel](n)
            n.status, n.sent_at, n.last_error = "sent", datetime.now(UTC), None
            sent += 1
        except (ChannelError, httpx.HTTPError, KeyError) as e:
            n.last_error = str(e)[:2000]
            if n.attempts >= MAX_ATTEMPTS:
                n.status = "failed"
            failed += 1
    return {"sent": sent, "failed": failed}
