"""Telemetria de uso de LLM/Whisper — captura tokens e calcula custo (USD).

Foco #1 do PLANO_ADEQUACAO_TELEMETRIA. Os 4 pontos OpenAI chamam
`record_llm_usage(...)`. O contexto do turno (contact_id/conversation_id)
é propagado via contextvars setados no orquestrador — assim os call sites
não precisam mudar de assinatura.
"""
from __future__ import annotations

import math
from contextvars import ContextVar

from loguru import logger

from app.config import get_settings
from services import events
from storage.db import SessionLocal
from storage.models import LLMUsage, Pricing

# Contexto do turno (setado em app/orchestrator.py no início de cada processamento)
_contact_id_var: ContextVar[str | None] = ContextVar("usage_contact_id", default=None)
_conversation_id_var: ContextVar[str | None] = ContextVar("usage_conversation_id", default=None)

# Cache simples de preços por modelo (evita query por chamada)
# (input_per_1k, output_per_1k, whisper_per_min, usd_brl_rate, pricing_version)
_pricing_cache: dict[str, tuple[float, float, float, float, str]] = {}


def set_turn_context(contact_id: str | None, conversation_id: str | None) -> None:
    """Define o contexto do turno atual. Idempotente, chamado pelo orquestrador."""
    _contact_id_var.set(contact_id)
    _conversation_id_var.set(conversation_id)


async def _get_pricing(model: str) -> tuple[float, float, float, float, str]:
    """(input_per_1k, output_per_1k, whisper_per_min, usd_brl_rate, pricing_version)."""
    if model in _pricing_cache:
        return _pricing_cache[model]
    s = get_settings()
    fallback = (
        s.OPENAI_PRICE_INPUT_PER_1K,
        s.OPENAI_PRICE_OUTPUT_PER_1K,
        s.WHISPER_PRICE_PER_MIN,
        s.USD_BRL_RATE,
        s.PRICING_VERSION,
    )
    try:
        async with SessionLocal() as session:
            row = await session.get(Pricing, model)
        if row is not None:
            fallback = (
                row.input_per_1k,
                row.output_per_1k,
                row.whisper_per_min,
                row.usd_brl_rate or s.USD_BRL_RATE,
                row.pricing_version or s.PRICING_VERSION,
            )
    except Exception as e:  # pragma: no cover - telemetria nunca quebra o fluxo
        logger.warning(f"[usage] pricing lookup falhou model={model}: {e}")
    _pricing_cache[model] = fallback
    return fallback


def _calc_cost(
    *,
    input_per_1k: float,
    output_per_1k: float,
    whisper_per_min: float,
    input_tokens: int,
    output_tokens: int,
    audio_seconds: float | None,
) -> float:
    if audio_seconds is not None:
        return math.ceil(audio_seconds / 60.0) * whisper_per_min if audio_seconds > 0 else 0.0
    return (input_tokens / 1000.0) * input_per_1k + (output_tokens / 1000.0) * output_per_1k


async def record_llm_usage(
    *,
    model: str,
    call_type: str,  # intent | extract | agent | whisper
    input_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: int | None = None,
    audio_seconds: float | None = None,
    audio_seconds_estimated: bool = False,
    latency_ms: int | None = None,
) -> None:
    """Grava llm_usage (cost_usd+cost_brl) e emite evento canônico. Best-effort."""
    contact_id = _contact_id_var.get()
    conversation_id = _conversation_id_var.get()
    try:
        in_p, out_p, whis_p, rate, pversion = await _get_pricing(model)
        cost_usd = _calc_cost(
            input_per_1k=in_p,
            output_per_1k=out_p,
            whisper_per_min=whis_p,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            audio_seconds=audio_seconds,
        )
        cost_brl = cost_usd * rate
        total = total_tokens if total_tokens is not None else (input_tokens + output_tokens)
        async with SessionLocal() as session:
            session.add(
                LLMUsage(
                    contact_id=contact_id,
                    conversation_id=conversation_id,
                    model=model,
                    call_type=call_type,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total,
                    audio_seconds=audio_seconds,
                    cost_usd=round(cost_usd, 6),
                    cost_brl=round(cost_brl, 6),
                    usd_brl_rate=rate,
                    pricing_version=pversion,
                    latency_ms=latency_ms,
                )
            )
            await session.commit()

        # Evento canônico (CONTRATO §3.1 / §3.2)
        if audio_seconds is not None:
            await events.emit_event(
                events.WHISPER_TRANSCRIPTION,
                contact_id=contact_id,
                conversation_id=conversation_id,
                model=model,
                audio_seconds=audio_seconds,
                audio_seconds_estimated=audio_seconds_estimated,
                cost_brl=round(cost_brl, 6),
                cost_usd=round(cost_usd, 6),
                usd_brl_rate=rate,
                pricing_version=pversion,
                latency_ms=latency_ms,
            )
        else:
            await events.emit_event(
                events.LLM_CALL,
                contact_id=contact_id,
                conversation_id=conversation_id,
                component=call_type,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total,
                cost_brl=round(cost_brl, 6),
                cost_usd=round(cost_usd, 6),
                usd_brl_rate=rate,
                pricing_version=pversion,
                latency_ms=latency_ms,
            )
        logger.info(
            f"[usage] {call_type} model={model} in={input_tokens} out={output_tokens} "
            f"audio_s={audio_seconds} cost_usd={cost_usd:.6f} cost_brl={cost_brl:.6f} lat_ms={latency_ms}"
        )
    except Exception as e:  # pragma: no cover - telemetria nunca quebra o fluxo
        logger.warning(f"[usage] falha ao registrar uso ({call_type}): {e}")
