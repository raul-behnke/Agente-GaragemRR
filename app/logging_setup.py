"""Configuração loguru."""
from __future__ import annotations

import sys

from loguru import logger

from app.config import get_settings


def setup_logging() -> None:
    settings = get_settings()
    logger.remove()
    logger.add(
        sys.stdout,
        level="INFO",
        format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <level>{level: <7}</level> | <cyan>{name}:{function}:{line}</cyan> | {message}",
    )
    logger.add(
        settings.DATA_DIR / "logs" / "app.log",
        level="DEBUG",
        rotation="10 MB",
        retention=5,
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <7} | {name}:{function}:{line} | {message}",
    )
    # Sink JSON estruturado para ingestão pelo ZOI Performance Hub (Fase 2).
    logger.add(
        settings.DATA_DIR / "logs" / "app.jsonl",
        level="INFO",
        rotation="20 MB",
        retention=7,
        serialize=True,
    )
