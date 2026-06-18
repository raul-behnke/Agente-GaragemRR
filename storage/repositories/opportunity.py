"""Persistência de OpportunityTracking (Fase 2/3)."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from storage.models import OpportunityTracking


async def upsert_opportunity(
    session: AsyncSession,
    *,
    opportunity_id: str,
    contact_id: str,
    pipeline_id: str | None = None,
    stage_id: str | None = None,
    status: str = "open",
    value_brl: float | None = None,
) -> None:
    row = await session.get(OpportunityTracking, opportunity_id)
    if row is None:
        session.add(
            OpportunityTracking(
                opportunity_id=opportunity_id,
                contact_id=contact_id,
                pipeline_id=pipeline_id,
                stage_id=stage_id,
                status=status,
                value_brl=value_brl,
            )
        )
    else:
        row.contact_id = contact_id
        if pipeline_id is not None:
            row.pipeline_id = pipeline_id
        if stage_id is not None:
            row.stage_id = stage_id
        if status:
            row.status = status
        if value_brl is not None:
            row.value_brl = value_brl
    await session.commit()
