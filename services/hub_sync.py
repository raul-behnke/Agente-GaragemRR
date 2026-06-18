"""Sincronização incremental para o ZOI Performance Hub (Fase 2).

SQLite é local na VPS — sem acesso remoto. Este job lê os streams
(llm_usage, message_log, opportunity_tracking) por cursor incremental
(`hub_sync_state.last_id`) e faz POST autenticado ao coletor do Hub.

LGPD: message_log é exportado SEM corpo (`body`) — só metadados/contagem.
Nenhum campo de PII bruta sai daqui.
"""
from __future__ import annotations

import httpx
from loguru import logger
from sqlalchemy import select

from app.config import get_settings
from storage.db import SessionLocal
from storage.models import HubSyncState, LLMUsage, MessageLog, OpportunityTracking


async def _get_cursor(session, stream: str) -> int:
    row = await session.get(HubSyncState, stream)
    return row.last_id if row else 0


async def _set_cursor(session, stream: str, last_id: int) -> None:
    row = await session.get(HubSyncState, stream)
    if row is None:
        session.add(HubSyncState(stream=stream, last_id=last_id))
    else:
        row.last_id = last_id
    await session.commit()


def _serialize_llm(r: LLMUsage) -> dict:
    return {
        "id": r.id, "created_at": r.created_at.isoformat() if r.created_at else None,
        "contact_id": r.contact_id, "conversation_id": r.conversation_id,
        "model": r.model, "call_type": r.call_type,
        "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
        "total_tokens": r.total_tokens, "audio_seconds": r.audio_seconds,
        "cost_usd": r.cost_usd, "latency_ms": r.latency_ms,
    }


def _serialize_msg(r: MessageLog) -> dict:
    # SEM body (LGPD) — apenas metadados e tamanho.
    return {
        "id": r.id, "created_at": r.created_at.isoformat() if r.created_at else None,
        "contact_id": r.contact_id, "conversation_id": r.conversation_id,
        "direction": r.direction, "body_len": len(r.body or ""),
        "has_attachments": bool(r.attachments_json),
        "ghl_message_id": r.ghl_message_id, "ghl_date": r.ghl_date,
    }


def _serialize_opp(r: OpportunityTracking) -> dict:
    return {
        "opportunity_id": r.opportunity_id, "contact_id": r.contact_id,
        "pipeline_id": r.pipeline_id, "stage_id": r.stage_id,
        "status": r.status, "value_brl": r.value_brl,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


_STREAMS = [
    ("llm_usage", LLMUsage, _serialize_llm),
    ("message_log", MessageLog, _serialize_msg),
]


async def _post_hub(url: str, token: str | None, stream: str, items: list[dict]) -> bool:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                url, headers=headers,
                json={"stream": stream, "items": items, "source": "garagem-rr"},
            )
            resp.raise_for_status()
        return True
    except Exception as e:
        logger.error(f"[hub_sync] POST falhou stream={stream}: {e}")
        return False


async def sync_once() -> dict:
    """Roda uma rodada de sync. Retorna contagem por stream."""
    s = get_settings()
    if not s.HUB_COLLECTOR_URL:
        logger.warning("[hub_sync] HUB_COLLECTOR_URL ausente — sync desativado")
        return {"skipped": True}

    sent: dict[str, int] = {}
    async with SessionLocal() as session:
        # Streams com PK inteira autoincremental
        for stream, model, serializer in _STREAMS:
            cursor = await _get_cursor(session, stream)
            res = await session.execute(
                select(model).where(model.id > cursor).order_by(model.id).limit(s.HUB_SYNC_BATCH)
            )
            rows = list(res.scalars())
            if not rows:
                sent[stream] = 0
                continue
            items = [serializer(r) for r in rows]
            if await _post_hub(s.HUB_COLLECTOR_URL, s.HUB_TOKEN, stream, items):
                await _set_cursor(session, stream, rows[-1].id)
                sent[stream] = len(items)
            else:
                sent[stream] = 0

        # Oportunidades: PK string → envia tudo (volume baixo)
        res = await session.execute(select(OpportunityTracking))
        opps = [_serialize_opp(r) for r in res.scalars()]
        if opps and await _post_hub(s.HUB_COLLECTOR_URL, s.HUB_TOKEN, "opportunity", opps):
            sent["opportunity"] = len(opps)
        else:
            sent["opportunity"] = 0

    logger.info(f"[hub_sync] enviado {sent}")
    return sent
