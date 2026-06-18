"""Eventos no ENVELOPE CANÔNICO v1 (CONTRATO_EVENTOS_CANONICO.md §2/§3).

Cada evento é persistido em `agent_events` (fonte do PULL `GET /export/events`)
com `event_id` uuid4 (idempotência) + logado como linha JSON em `app.jsonl`.

Identidade da frota (CONTRATO §2):
    client = "garagemrr"   ·   agent = "breno-garagemrr"   ·   schema_version = 1
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from loguru import logger

from storage.db import SessionLocal
from storage.models import AgentEvent

SCHEMA_VERSION = 1
CLIENT = "garagemrr"
AGENT = "breno-garagemrr"

# Vocabulário canônico (CONTRATO §3)
CONVERSATION_STARTED = "CONVERSATION_STARTED"
CONVERSATION_COMPLETED = "CONVERSATION_COMPLETED"
CONVERSATION_ABANDONED = "CONVERSATION_ABANDONED"
HANDOFF_CREATED = "HANDOFF_CREATED"
APPOINTMENT_CREATED = "APPOINTMENT_CREATED"
LLM_CALL = "LLM_CALL"
WHISPER_TRANSCRIPTION = "WHISPER_TRANSCRIPTION"
OPPORTUNITY_CREATED = "OPPORTUNITY_CREATED"
OPPORTUNITY_UPDATED = "OPPORTUNITY_UPDATED"  # (era SALE_ATTRIBUTED — renomeado na v2)
FOLLOWUP_STARTED = "FOLLOWUP_STARTED"
FOLLOWUP_FINISHED = "FOLLOWUP_FINISHED"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_envelope(
    event_type: str,
    *,
    contact_id: str | None,
    conversation_id: str | None = None,
    occurred_at: str | None = None,
    payload: dict | None = None,
) -> dict:
    """Monta o envelope canônico (sem persistir). conversation_id faz fallback p/ contact_id."""
    return {
        "event_id": str(uuid.uuid4()),
        "schema_version": SCHEMA_VERSION,
        "event_type": event_type,
        "client": CLIENT,
        "agent": AGENT,
        "contact_id": contact_id,
        "conversation_id": conversation_id or contact_id,
        "occurred_at": occurred_at or now_iso(),
        "payload": payload or {},
    }


async def emit_event(
    event_type: str,
    *,
    contact_id: str | None,
    conversation_id: str | None = None,
    occurred_at: str | None = None,
    **payload,
) -> None:
    """Persiste evento canônico em agent_events + loga JSON. Best-effort."""
    env = build_envelope(
        event_type,
        contact_id=contact_id,
        conversation_id=conversation_id,
        occurred_at=occurred_at,
        payload=payload,
    )
    try:
        async with SessionLocal() as session:
            session.add(
                AgentEvent(
                    event_id=env["event_id"],
                    schema_version=env["schema_version"],
                    client=env["client"],
                    agent=env["agent"],
                    event_type=env["event_type"],
                    contact_id=env["contact_id"],
                    conversation_id=env["conversation_id"],
                    occurred_at=env["occurred_at"],
                    payload=json.dumps(env["payload"], ensure_ascii=False),
                )
            )
            await session.commit()
    except Exception as e:  # pragma: no cover - telemetria nunca quebra o fluxo
        logger.warning(f"[event] persist falhou {event_type}: {e}")
    try:
        logger.bind(**env).info(f"[event] {event_type} contact={contact_id}")
    except Exception:  # pragma: no cover
        pass
