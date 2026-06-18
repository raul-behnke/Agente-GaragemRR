"""Follow-up de leads sem resposta (Fase 3).

Para conversas abandonadas (status=abandoned) sem handoff, envia UMA
mensagem de retomada (se FOLLOWUP_ENABLED) e registra FollowUp +
eventos FOLLOWUP_STARTED / FOLLOWUP_FINISHED. Conservador: 1 follow-up
por contato (não reenvia se já existe registro).
"""
from __future__ import annotations

from datetime import datetime, timezone

from loguru import logger
from sqlalchemy import select

from app.config import get_settings
from services.events import FOLLOWUP_FINISHED, FOLLOWUP_STARTED, emit_event
from services.ghl_client import GHLClient
from state.lead_state import LeadState
from storage.db import SessionLocal
from storage.models import FollowUp, LeadStateRow

_TEMPLATE = (
    "Oi{nome}! Aqui é o Breno, da Rafael Veículos. "
    "Vi que nossa conversa ficou pela metade — ainda posso te ajudar com o "
    "{veiculo}? Se quiser, retomo de onde paramos. 🙂"
)


def _already_followed(session, contact_id: str):
    return session.execute(
        select(FollowUp).where(FollowUp.contact_id == contact_id)
    )


async def run_followups(*, limit: int = 50) -> dict:
    s = get_settings()
    started = sent = 0

    async with SessionLocal() as session:
        res = await session.execute(select(LeadStateRow).limit(limit))
        rows = list(res.scalars())

    for row in rows:
        try:
            state = LeadState.model_validate_json(row.state_json)
        except Exception:
            continue
        if state.status != "abandoned" or state.handoff_done:
            continue

        async with SessionLocal() as session:
            existing = (await _already_followed(session, state.contact_id)).scalar_one_or_none()
            if existing is not None:
                continue
            fu = FollowUp(contact_id=state.contact_id, status="started",
                          reason="conversa abandonada")
            session.add(fu)
            await session.commit()
            await session.refresh(fu)
            fu_id = fu.id

        started += 1
        await emit_event(FOLLOWUP_STARTED, contact_id=state.contact_id,
                         motivo="conversa abandonada", follow_up_id=fu_id)

        if not s.FOLLOWUP_ENABLED:
            logger.info(f"[followup] simulado (FOLLOWUP_ENABLED=False) contact={state.contact_id}")
            continue

        msg = _TEMPLATE.format(
            nome=f" {state.nome}" if state.nome else "",
            veiculo=state.veiculo_interesse or "que você procurava",
        )
        try:
            async with GHLClient() as ghl:
                await ghl.send_message(contact_id=state.contact_id, message=msg)
            sent += 1
            async with SessionLocal() as session:
                fu = await session.get(FollowUp, fu_id)
                if fu:
                    fu.status = "finished"
                    fu.finished_at = datetime.now(timezone.utc)
                    await session.commit()
            await emit_event(FOLLOWUP_FINISHED, contact_id=state.contact_id,
                             resultado="mensagem_enviada", follow_up_id=fu_id)
        except Exception as e:
            logger.error(f"[followup] envio falhou contact={state.contact_id}: {e}")

    logger.info(f"[followup] started={started} sent={sent} enabled={s.FOLLOWUP_ENABLED}")
    return {"started": started, "sent": sent, "enabled": s.FOLLOWUP_ENABLED}
