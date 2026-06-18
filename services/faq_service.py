"""Serviço de FAQ — Custom Value YAML do GHL.

Schema confirmado:
source: "FAQ Rafael Veiculos"
updatedAt: "..."
totalQuestions: 69
answeredQuestions: 69
responses:
  - id: "01"
    question: "Qual é o horário de atendimento da loja?"
    answer: "8:30 HRS AS 18:30 HRS"
  - ...

Notas:
- Respostas em CAPS LOCK; o agente deve reformular o tom (cordial) antes de enviar.
- Volume pequeno (69 itens) → fuzzy match (rapidfuzz) é suficiente.
"""
from __future__ import annotations

import time

import yaml
from loguru import logger
from pydantic import BaseModel
from rapidfuzz import fuzz, process

from app.config import get_settings
from services.ghl_client import GHLClient

CACHE_TTL_SECONDS = 600  # 10min
SCORE_THRESHOLD = 68     # token_set_ratio 0-100 — conservador, prefere fallback a falso positivo


class FAQItem(BaseModel):
    id: str
    question: str
    answer: str


class FAQMatch(BaseModel):
    encontrou: bool
    faq_id: str | None = None
    pergunta_oficial: str | None = None
    resposta_bruta: str | None = None         # texto do CV, possivelmente CAPS
    score: float = 0.0
    precisa_humano: bool = False
    candidatos: list[FAQItem] = []            # top-3 para o agente avaliar se quiser


class FAQService:
    def __init__(self) -> None:
        self._settings = get_settings()
        self._items: list[FAQItem] = []
        self._fetched_at: float = 0.0
        self._source: str | None = None
        self._updated_at: str | None = None

    async def reload(self) -> int:
        async with GHLClient() as ghl:
            cv = await ghl.get_custom_value(self._settings.CV_FAQ_ID)
        raw = cv.get("value", "")
        if not raw:
            logger.warning("[faq] custom value vazio")
            self._items = []
            self._fetched_at = time.time()
            return 0

        try:
            parsed = yaml.safe_load(raw)
        except yaml.YAMLError as e:
            logger.error(f"[faq] YAML inválido: {e}")
            self._items = []
            self._fetched_at = time.time()
            return 0

        self._source = parsed.get("source")
        self._updated_at = parsed.get("updatedAt")

        responses = parsed.get("responses") or []
        items: list[FAQItem] = []
        for raw_item in responses:
            try:
                items.append(FAQItem.model_validate(raw_item))
            except Exception as e:
                logger.warning(f"[faq] item inválido: {e}")

        self._items = items
        self._fetched_at = time.time()
        logger.info(
            f"[faq] reload OK total={len(items)} source={self._source!r} "
            f"updated_at={self._updated_at}"
        )
        return len(items)

    async def _ensure_fresh(self) -> None:
        if not self._items or (time.time() - self._fetched_at) > CACHE_TTL_SECONDS:
            await self.reload()

    async def list_all(self) -> list[FAQItem]:
        await self._ensure_fresh()
        return list(self._items)

    async def search(self, query: str, top_k: int = 3) -> FAQMatch:
        await self._ensure_fresh()
        if not query.strip() or not self._items:
            return FAQMatch(encontrou=False, precisa_humano=True)

        # Normaliza ambos (sem acentos) antes de comparar — melhora match com plurais e variações
        choices = {it.id: _strip_accents(it.question) for it in self._items}
        normalized_query = _strip_accents(query)
        matches = process.extract(
            normalized_query, choices, scorer=fuzz.token_set_ratio, limit=top_k
        )
        candidatos = [self._by_id(m[2]) for m in matches if self._by_id(m[2])]
        best_score = matches[0][1] if matches else 0

        if best_score < SCORE_THRESHOLD:
            logger.info(f"[faq] sem match query={query!r} best_score={best_score}")
            return FAQMatch(
                encontrou=False,
                score=best_score,
                precisa_humano=True,
                candidatos=candidatos,
            )

        item = self._by_id(matches[0][2])
        if item is None:
            return FAQMatch(encontrou=False, precisa_humano=True)

        logger.info(
            f"[faq] match query={query!r} id={item.id} "
            f"score={best_score:.0f} q={item.question!r}"
        )
        return FAQMatch(
            encontrou=True,
            faq_id=item.id,
            pergunta_oficial=item.question,
            resposta_bruta=item.answer,
            score=best_score,
            precisa_humano=False,
            candidatos=candidatos,
        )

    def _by_id(self, faq_id: str) -> FAQItem | None:
        return next((it for it in self._items if it.id == faq_id), None)


def _strip_accents(text: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


_singleton: FAQService | None = None


def get_faq() -> FAQService:
    global _singleton
    if _singleton is None:
        _singleton = FAQService()
    return _singleton
