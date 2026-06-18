"""Tabelas SQLite."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from storage.db import Base


class ConversationCursor(Base):
    """Cursor de última mensagem processada por contato."""

    __tablename__ = "conversation_cursor"

    contact_id: Mapped[str] = mapped_column(String, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String, nullable=False)
    last_message_id: Mapped[str] = mapped_column(String, nullable=False)
    last_message_date: Mapped[str] = mapped_column(String, nullable=False)  # ISO 8601
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class LeadStateRow(Base):
    """Estado de qualificação serializado por contato."""

    __tablename__ = "lead_state"

    contact_id: Mapped[str] = mapped_column(String, primary_key=True)
    state_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class WebhookEvent(Base):
    """Log de webhooks recebidos para auditoria."""

    __tablename__ = "webhook_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    contact_id: Mapped[str] = mapped_column(String, index=True)
    workflow_id: Mapped[str | None] = mapped_column(String, nullable=True)
    message_body: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(String)  # accepted | cancelled_previous | ignored


class MessageLog(Base):
    """Log completo de mensagens (inbound do cliente + outbound do agente)."""

    __tablename__ = "message_log"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    contact_id: Mapped[str] = mapped_column(String, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    direction: Mapped[str] = mapped_column(String)  # inbound | outbound
    body: Mapped[str] = mapped_column(Text, default="")
    attachments_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    ghl_message_id: Mapped[str | None] = mapped_column(String, nullable=True)
    ghl_date: Mapped[str | None] = mapped_column(String, nullable=True)  # dateAdded ISO

    __table_args__ = (
        Index("ix_message_log_contact_created", "contact_id", "created_at"),
    )


class LLMUsage(Base):
    """Telemetria de uso de LLM/Whisper por chamada (tokens + custo).

    Captura `resp.usage` dos 4 pontos OpenAI (intent/extract/agent) +
    duração de áudio (whisper). Base para métricas financeiras do Hub.
    """

    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    contact_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    model: Mapped[str] = mapped_column(String)
    call_type: Mapped[str] = mapped_column(String, index=True)  # intent | extract | agent | whisper
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    audio_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)  # só whisper (aprox.)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    cost_brl: Mapped[float] = mapped_column(Float, default=0.0)
    usd_brl_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    pricing_version: Mapped[str | None] = mapped_column(String, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        Index("ix_llm_usage_contact_created", "contact_id", "created_at"),
    )


class Pricing(Base):
    """Preços por modelo (USD). Seedada de config; legível pelo Hub."""

    __tablename__ = "pricing"

    model: Mapped[str] = mapped_column(String, primary_key=True)
    input_per_1k: Mapped[float] = mapped_column(Float, default=0.0)
    output_per_1k: Mapped[float] = mapped_column(Float, default=0.0)
    whisper_per_min: Mapped[float] = mapped_column(Float, default=0.0)
    usd_brl_rate: Mapped[float] = mapped_column(Float, default=0.0)
    pricing_version: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class AgentEvent(Base):
    """Eventos no ENVELOPE CANÔNICO v1 (CONTRATO §2). Fonte do /export/events (PULL)."""

    __tablename__ = "agent_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)  # cursor de paginação
    event_id: Mapped[str] = mapped_column(String, unique=True, index=True)  # uuid4 (idempotência)
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    client: Mapped[str] = mapped_column(String)
    agent: Mapped[str] = mapped_column(String)
    event_type: Mapped[str] = mapped_column(String, index=True)
    contact_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String, nullable=True)
    occurred_at: Mapped[str] = mapped_column(String)  # ISO8601 UTC
    payload: Mapped[str] = mapped_column(Text, default="{}")  # JSON
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OpportunityTracking(Base):
    """Oportunidade GHL persistida localmente — base de receita atribuível (Fase 2/3)."""

    __tablename__ = "opportunity_tracking"

    opportunity_id: Mapped[str] = mapped_column(String, primary_key=True)
    contact_id: Mapped[str] = mapped_column(String, index=True)
    pipeline_id: Mapped[str | None] = mapped_column(String, nullable=True)
    stage_id: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="open")  # open | won | lost
    value_brl: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class HubSyncState(Base):
    """Cursor de sincronização incremental por stream para o Hub (Fase 2)."""

    __tablename__ = "hub_sync_state"

    stream: Mapped[str] = mapped_column(String, primary_key=True)  # llm_usage | message_log | opportunity
    last_id: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class FollowUp(Base):
    """Follow-up de leads sem resposta (Fase 3)."""

    __tablename__ = "follow_up"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    contact_id: Mapped[str] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(String, default="started")  # started | finished | skipped
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
