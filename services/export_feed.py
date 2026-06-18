"""Feed de export PULL para o ZOI Performance Hub (CONTRATO §5).

O Hub PUXA via `GET /export/events?since=<cursor>&secret=<hmac>`.
Retorna eventos no ENVELOPE CANÔNICO + `next_cursor` (id incremental).
Idempotência garantida por `event_id` (uuid4) — Hub deduplica.
"""
from __future__ import annotations

import hashlib
import hmac
import json

from sqlalchemy import select

from app.config import get_settings
from storage.db import SessionLocal
from storage.models import AgentEvent


def expected_secret(since: int) -> str | None:
    """HMAC-SHA256(EXPORT_SECRET, str(since)). None se segredo não configurado."""
    s = get_settings()
    if not s.EXPORT_SECRET:
        return None
    return hmac.new(
        s.EXPORT_SECRET.encode("utf-8"), str(since).encode("utf-8"), hashlib.sha256
    ).hexdigest()


def verify_secret(since: int, provided: str | None) -> bool:
    exp = expected_secret(since)
    if exp is None or not provided:
        return False
    return hmac.compare_digest(exp, provided)


def _to_envelope(r: AgentEvent) -> dict:
    try:
        payload = json.loads(r.payload) if r.payload else {}
    except Exception:
        payload = {}
    return {
        "event_id": r.event_id,
        "schema_version": r.schema_version,
        "event_type": r.event_type,
        "client": r.client,
        "agent": r.agent,
        "contact_id": r.contact_id,
        "conversation_id": r.conversation_id,
        "occurred_at": r.occurred_at,
        "payload": payload,
    }


async def export_events(*, since: int, limit: int) -> dict:
    """Eventos com id > since, ordenados, no envelope canônico."""
    s = get_settings()
    limit = max(1, min(limit, s.EXPORT_MAX_LIMIT))
    async with SessionLocal() as session:
        res = await session.execute(
            select(AgentEvent)
            .where(AgentEvent.id > since)
            .order_by(AgentEvent.id)
            .limit(limit)
        )
        rows = list(res.scalars())
    events = [_to_envelope(r) for r in rows]
    next_cursor = rows[-1].id if rows else since
    return {"events": events, "next_cursor": next_cursor}
