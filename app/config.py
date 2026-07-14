"""Settings — carrega .env via pydantic-settings."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # GoHighLevel
    PIT_TOKEN: str
    LOCATION_ID: str
    GHL_BASE_URL: str = "https://services.leadconnectorhq.com"
    GHL_API_VERSION: str = "2021-04-15"

    # Custom Values
    CV_ESTOQUE_ID: str
    CV_FAQ_ID: str

    # Pipeline / Stages
    PIPELINE_ID_VENDAS: str
    STAGE_NOVO_CONTATO: str
    STAGE_EM_NEGOCIACAO: str
    STAGE_EM_PREPARACAO: str | None = None
    STAGE_SEM_RETORNO: str | None = None
    STAGE_VENDA_CONCLUIDA: str | None = None

    DEFAULT_SELLER_USER_ID: str
    CALENDAR_ID_BRENO: str | None = None

    # OpenAI
    OPENAI_KEY: str
    # Agente conversacional. gpt-4o-mini não segue as regras de cadência com
    # confiabilidade (repete pergunta, afirma preço/ano/km sem tool, enfileira
    # perguntas) → ~18% das sessões batiam guardrail. gpt-4o obedece o prompt.
    OPENAI_MODEL: str = "gpt-4o"
    # Modelo dedicado p/ extração de campos + classificação de intenção.
    # gpt-4o-mini erra a classificação intencao (troca/venda) → loops. gpt-4o
    # acerta. Agente conversacional segue no OPENAI_MODEL (custo controlado).
    EXTRACTOR_MODEL: str = "gpt-4o"

    # Telemetria de custo (USD). Defaults = preços gpt-4o + whisper-1 (2024/2025).
    # Ajustáveis por .env; também persistidos na tabela `pricing` para o Hub.
    OPENAI_PRICE_INPUT_PER_1K: float = 0.0025    # gpt-4o input  $2.50 / 1M
    OPENAI_PRICE_OUTPUT_PER_1K: float = 0.0100   # gpt-4o output $10.00 / 1M
    WHISPER_PRICE_PER_MIN: float = 0.006         # whisper-1 $0.006 / minuto
    # Estimativa de duração de áudio quando não há parser (WhatsApp opus ~12.8 kbps).
    WHISPER_APPROX_BYTES_PER_SEC: int = 1600
    # Custo em BRL (CONTRATO CANÔNICO §1/§4): cost_brl = cost_usd * usd_brl_rate.
    USD_BRL_RATE: float = 5.40
    PRICING_VERSION: str = "2026-06-17"

    # Export PULL para o ZOI Performance Hub (CONTRATO §5) — segredo HMAC.
    EXPORT_SECRET: str | None = None
    EXPORT_MAX_LIMIT: int = 5000

    # LGPD — chave Fernet (base64) para mascarar/criptografar PII antes de exportar.
    # Se ausente, PII sensível é MASCARADA (não exportada em claro). Nunca logar.
    PII_ENCRYPTION_KEY: str | None = None

    # Canal
    DEFAULT_MESSAGE_TYPE: str = "SMS"
    CONVERSATION_PROVIDER_ID: str | None = None
    WHATSAPP_GATEWAY_APP_ID: str | None = None

    # Tag obrigatória p/ ativar o bot (vazio = aceita todos)
    GHL_REQUIRED_TAG: str | None = None

    # Server / DB
    APP_PORT: int = 8000
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/agent.db"
    DATA_DIR: Path = ROOT / "data"

    # Comportamento do agente
    GRACE_SECONDS: float = 2.0
    MAX_RESTART_WINDOW: float = 30.0

    # Ngrok
    NGROK_AUTHTOKEN: str | None = None
    NGROK_DOMAIN: str | None = None

    # ZOI Performance Hub — coletor de telemetria (Fase 2)
    HUB_COLLECTOR_URL: str | None = None   # ex: https://hub.zoi.com.br/ingest
    HUB_TOKEN: str | None = None           # bearer do coletor
    HUB_SYNC_INTERVAL_SECONDS: int = 300   # 0 = desativa loop automático
    HUB_SYNC_BATCH: int = 500

    # Reconciliação de receita / abandono / follow-up (Fase 3)
    REVENUE_RECONCILE_INTERVAL_SECONDS: int = 0   # 0 = só sob demanda
    ABANDON_AFTER_HOURS: float = 24.0             # sem resposta + sem handoff => abandonada
    ABANDON_SCAN_INTERVAL_SECONDS: int = 0        # 0 = só sob demanda
    FOLLOWUP_ENABLED: bool = False                # envio ativo de follow-up


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.DATA_DIR.mkdir(parents=True, exist_ok=True)
    (s.DATA_DIR / "logs").mkdir(parents=True, exist_ok=True)
    (s.DATA_DIR / "webhook_dumps").mkdir(parents=True, exist_ok=True)
    return s
