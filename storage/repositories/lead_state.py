"""Persistência do LeadState em SQLite."""
from __future__ import annotations

import json

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from state.lead_state import LeadState
from storage.models import LeadStateRow


async def load_state(session: AsyncSession, contact_id: str) -> LeadState | None:
    res = await session.execute(
        select(LeadStateRow).where(LeadStateRow.contact_id == contact_id)
    )
    row = res.scalar_one_or_none()
    if row is None:
        return None
    try:
        return LeadState.model_validate_json(row.state_json)
    except Exception as e:
        logger.error(f"[load_state] JSON inválido contact={contact_id}: {e}; sanitizando")
        try:
            raw = json.loads(row.state_json)
            if not isinstance(raw, dict):
                raw = {}
        except Exception:
            raw = {}
        clean = {"contact_id": contact_id}
        for k, v in raw.items():
            if k == "contact_id":
                continue
            try:
                LeadState.model_validate({**clean, k: v})
                clean[k] = v
            except Exception:
                logger.warning(f"[load_state] descartando {k}={v!r}")
        state = LeadState.model_validate(clean)
        row.state_json = state.model_dump_json()
        await session.commit()
        return state


async def save_state(session: AsyncSession, state: LeadState) -> None:
    # Revalida antes de persistir (defesa em profundidade).
    state = LeadState.model_validate(state.model_dump())
    res = await session.execute(
        select(LeadStateRow).where(LeadStateRow.contact_id == state.contact_id)
    )
    row = res.scalar_one_or_none()
    payload = state.model_dump_json()
    if row is None:
        session.add(LeadStateRow(contact_id=state.contact_id, state_json=payload))
    else:
        row.state_json = payload
    await session.commit()
