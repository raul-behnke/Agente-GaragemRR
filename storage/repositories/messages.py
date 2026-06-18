"""Repositório de log de mensagens (inbound + outbound)."""
from __future__ import annotations

import json
from typing import Sequence

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from storage.db import SessionLocal
from storage.models import MessageLog


async def log_message(
    session: AsyncSession,
    *,
    contact_id: str,
    conversation_id: str | None,
    direction: str,
    body: str,
    attachments: Sequence[str] | None = None,
    ghl_message_id: str | None = None,
    ghl_date: str | None = None,
) -> None:
    session.add(
        MessageLog(
            contact_id=contact_id,
            conversation_id=conversation_id,
            direction=direction,
            body=body or "",
            attachments_json=json.dumps(list(attachments)) if attachments else None,
            ghl_message_id=ghl_message_id,
            ghl_date=ghl_date,
        )
    )
    await session.commit()


async def log_message_autonomous(**kwargs) -> None:
    """Versão que abre sessão própria — usar fora de blocos `async with SessionLocal()`."""
    async with SessionLocal() as session:
        await log_message(session, **kwargs)


async def list_contacts(session: AsyncSession, limit: int = 100) -> list[dict]:
    res = await session.execute(
        select(MessageLog.contact_id).group_by(MessageLog.contact_id)
    )
    contacts = [r[0] for r in res.all()]
    out = []
    for cid in contacts[:limit]:
        last = await session.execute(
            select(MessageLog)
            .where(MessageLog.contact_id == cid)
            .order_by(desc(MessageLog.created_at))
            .limit(1)
        )
        row = last.scalar_one_or_none()
        if row:
            out.append(
                {
                    "contact_id": cid,
                    "last_at": row.created_at.isoformat(),
                    "last_direction": row.direction,
                    "last_body": (row.body or "")[:200],
                }
            )
    out.sort(key=lambda x: x["last_at"], reverse=True)
    return out


async def get_conversation(
    session: AsyncSession, contact_id: str, limit: int = 500
) -> list[dict]:
    res = await session.execute(
        select(MessageLog)
        .where(MessageLog.contact_id == contact_id)
        .order_by(MessageLog.created_at.asc())
        .limit(limit)
    )
    rows = res.scalars().all()
    return [
        {
            "id": r.id,
            "created_at": r.created_at.isoformat(),
            "direction": r.direction,
            "body": r.body,
            "attachments": json.loads(r.attachments_json) if r.attachments_json else None,
            "ghl_message_id": r.ghl_message_id,
            "ghl_date": r.ghl_date,
            "conversation_id": r.conversation_id,
        }
        for r in rows
    ]
