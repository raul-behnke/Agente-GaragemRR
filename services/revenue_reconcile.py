"""Reconciliação de receita atribuível à IA (Fase 3).

Consulta as oportunidades do pipeline no GHL; as que estão no stage
STAGE_VENDA_CONCLUIDA e foram criadas pelo agente (rastreadas em
opportunity_tracking) são marcadas como `won` + valor, gerando o evento
SALE_ATTRIBUTED — métrica de receita atribuível para o Hub.
"""
from __future__ import annotations

from loguru import logger
from sqlalchemy import select

from app.config import get_settings
from services.events import OPPORTUNITY_UPDATED, emit_event
from services.ghl_client import GHLClient
from storage.db import SessionLocal
from storage.models import OpportunityTracking


def _opp_value(opp: dict) -> float | None:
    for k in ("monetaryValue", "value", "amount"):
        v = opp.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    return None


async def reconcile_revenue() -> dict:
    s = get_settings()
    if not s.STAGE_VENDA_CONCLUIDA:
        logger.warning("[revenue] STAGE_VENDA_CONCLUIDA não configurado — pulando")
        return {"skipped": True}

    won = 0
    total = 0.0
    async with GHLClient() as ghl:
        opps = await ghl.search_opportunities(pipeline_id=s.PIPELINE_ID_VENDAS)

    # Indexa oportunidades do GHL por id
    by_id = {o.get("id"): o for o in opps if o.get("id")}

    async with SessionLocal() as session:
        res = await session.execute(select(OpportunityTracking))
        for row in res.scalars():
            ghl_opp = by_id.get(row.opportunity_id)
            if not ghl_opp:
                continue
            stage = ghl_opp.get("pipelineStageId") or ghl_opp.get("stageId")
            if stage == s.STAGE_VENDA_CONCLUIDA and row.status != "won":
                value = _opp_value(ghl_opp)
                row.status = "won"
                row.stage_id = stage
                if value is not None:
                    row.value_brl = value
                    total += value
                won += 1
                await emit_event(OPPORTUNITY_UPDATED, contact_id=row.contact_id,
                                 opportunity_id=row.opportunity_id, stage_id=stage,
                                 status="won", value_brl=value)
        await session.commit()

    logger.info(f"[revenue] reconciliadas won={won} total_brl={total}")
    return {"won": won, "total_brl": total}
