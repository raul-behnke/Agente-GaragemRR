"""SQLite engine + init."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_settings = get_settings()
engine = create_async_engine(_settings.DATABASE_URL, echo=False, future=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def init_db() -> None:
    # Import models to register on Base.metadata
    from storage import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    await _seed_pricing()


async def _seed_pricing() -> None:
    """Garante (idempotente) uma linha de preço para o modelo atual."""
    from storage.models import Pricing

    s = _settings
    async with SessionLocal() as session:
        existing = await session.get(Pricing, s.OPENAI_MODEL)
        if existing is None:
            session.add(
                Pricing(
                    model=s.OPENAI_MODEL,
                    input_per_1k=s.OPENAI_PRICE_INPUT_PER_1K,
                    output_per_1k=s.OPENAI_PRICE_OUTPUT_PER_1K,
                    whisper_per_min=s.WHISPER_PRICE_PER_MIN,
                    usd_brl_rate=s.USD_BRL_RATE,
                    pricing_version=s.PRICING_VERSION,
                )
            )
            await session.commit()
