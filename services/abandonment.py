"""Detecção de conversas abandonadas (Fase 3).

Conversa `active` sem handoff e sem atividade há mais de ABANDON_AFTER_HOURS
é marcada como `abandoned` (closed_at) e gera CONVERSATION_ABANDONED.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from loguru import logger
from sqlalchemy import select

from app.config import get_settings
from services.events import CONVERSATION_ABANDONED, emit_event, now_iso
from state.lead_state import LeadState
from storage.db import SessionLocal
from storage.models import LeadStateRow


def _parse_iso(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(v)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


async def scan_abandoned() -> dict:
    s = get_settings()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=s.ABANDON_AFTER_HOURS)
    marked = 0

    async with SessionLocal() as session:
        res = await session.execute(select(LeadStateRow))
        for row in res.scalars():
            try:
                state = LeadState.model_validate_json(row.state_json)
            except Exception:
                continue
            if state.status != "active" or state.handoff_done:
                continue
            last = _parse_iso(state.last_activity_at) or _parse_iso(state.started_at)
            if last is None or last > cutoff:
                continue
            state.status = "abandoned"
            state.closed_at = now_iso()
            row.state_json = state.model_dump_json()
            marked += 1
            await emit_event(CONVERSATION_ABANDONED, contact_id=state.contact_id,
                             motivo="timeout_sem_resposta",
                             last_activity_at=state.last_activity_at)
        await session.commit()

    logger.info(f"[abandonment] marcadas={marked} cutoff_h={s.ABANDON_AFTER_HOURS}")
    return {"abandoned": marked}
