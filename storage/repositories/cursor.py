"""Repositório do cursor de conversa."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from storage.models import ConversationCursor


async def get_cursor(session: AsyncSession, contact_id: str) -> ConversationCursor | None:
    res = await session.execute(
        select(ConversationCursor).where(ConversationCursor.contact_id == contact_id)
    )
    return res.scalar_one_or_none()


async def upsert_cursor(
    session: AsyncSession,
    *,
    contact_id: str,
    conversation_id: str,
    last_message_id: str,
    last_message_date: str,
) -> None:
    existing = await get_cursor(session, contact_id)
    if existing is None:
        session.add(
            ConversationCursor(
                contact_id=contact_id,
                conversation_id=conversation_id,
                last_message_id=last_message_id,
                last_message_date=last_message_date,
            )
        )
    else:
        existing.conversation_id = conversation_id
        existing.last_message_id = last_message_id
        existing.last_message_date = last_message_date
    await session.commit()
