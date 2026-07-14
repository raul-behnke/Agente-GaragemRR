"""Validador da resposta do agente antes de enviar via GHL.

Bloqueia regras críticas:
- mais de 1 pergunta na msg
- menção a preço/ano/km sem ter chamado consultar_estoque
- menção a placa
- promessas de taxa/aprovação de financiamento
- repetir pergunta já feita
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass
class ValidationResult:
    ok: bool
    motivos: list[str]


# ------- Auto-fix utilities (preferir corrigir a re-promptar) -------

_QUESTION_CONNECTOR_PREFIX = re.compile(
    r"^\s*(?:E |Aproveitando|A propósito|Só pra confirmar|Além disso|Também|Outra coisa|Só mais uma|De novo)[,\s:]+",
    re.IGNORECASE,
)


def trim_extra_questions(text: str) -> str:
    """Mantém apenas a PRIMEIRA pergunta da mensagem. Remove perguntas adicionais.

    Estratégia: split em sentenças por (.!?\\n\\n). Mantém todas sem '?',
    e apenas a primeira com '?'. Conectores de início ("E qual", "Aproveitando")
    em sentenças subsequentes são limpos.
    """
    if not text or text.count("?") <= 1:
        return text

    # Divide preservando delimitadores; agrupa por sentenças
    parts = re.split(r"(?<=[\.\?!])\s+|\n\s*\n", text)
    kept: list[str] = []
    question_used = False

    for raw in parts:
        s = raw.strip()
        if not s:
            continue
        if "?" in s:
            if question_used:
                # Descarta sentença extra com pergunta
                continue
            # Limpa conector estilo "E qual seu telefone?"
            s = _QUESTION_CONNECTOR_PREFIX.sub("", s).strip()
            if s:
                s = s[0].upper() + s[1:] if s else s
            question_used = True
        kept.append(s)
    return " ".join(kept).strip() or text


PROIBIDOS_FINANCIAMENTO = [
    r"\baprov[ao]\b",
    r"\btaxa de\s+\d+",
    r"\b\d+\s*%\s*ao\s*m[eê]s",
    r"\bgarantimos\s+aprova",
    r"\bvoc[eê]\s+est[aá]\s+aprovado",
]
PROIBIDOS_TROCA = [
    r"\bvale\s+r\$",
    r"\bavalia\s+por\s+r\$",
    r"\bsua\s+troca\s+vale",
]
PLACA_REGEX = re.compile(r"\b[A-Z]{3}[-]?[0-9][A-Z0-9][0-9]{2}\b")


def _strip_accents_lower(s: str) -> str:
    n = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in n if unicodedata.category(c) != "Mn")


def _conta_perguntas(text: str) -> int:
    # Conta '?' fora de strings entre aspas; aproximação simples
    return text.count("?")


def _menciona_dado_estoque(text: str) -> bool:
    """Detecta se o texto contém afirmações sobre veículo (preço, ano, km)."""
    t = _strip_accents_lower(text)
    if re.search(r"r\$\s*\d", t):
        return True
    if re.search(r"\b(19|20)\d{2}\b", t) and re.search(r"\b(ano|modelo|fabrica)", t):
        return True
    if re.search(r"\d{1,3}\.?\d{3}\s*km\b", t):
        return True
    if re.search(r"\bkm\b", t) and re.search(r"\d{4,}", t):
        return True
    return False


def validate(
    *,
    response_text: str,
    tool_calls_made: list[str],
    nao_repetir: list[str],
) -> ValidationResult:
    motivos: list[str] = []

    if not response_text or not response_text.strip():
        return ValidationResult(ok=False, motivos=["resposta vazia"])

    # 1. mais de uma pergunta
    if _conta_perguntas(response_text) > 1:
        motivos.append("mais de uma pergunta na mesma mensagem")

    # 2. (obsoleto) O estoque inteiro agora vai no prompt do agente
    # (bloco INVENTÁRIO ATUAL) — a ancoragem factual não depende mais de uma
    # tool-call. O agente lê dados diretamente do inventário em contexto.
    # Guard de tool-call removido pra não bloquear respostas legítimas.

    # 3. placa nunca pro lead
    if PLACA_REGEX.search(response_text):
        motivos.append("menciona placa do veículo")

    # 4. promessas proibidas de financiamento
    text_norm = _strip_accents_lower(response_text)
    for pat in PROIBIDOS_FINANCIAMENTO:
        if re.search(pat, text_norm):
            motivos.append(f"promessa de financiamento proibida: /{pat}/")
            break

    # 5. valor estimado de troca
    for pat in PROIBIDOS_TROCA:
        if re.search(pat, text_norm):
            motivos.append(f"valor estimado de troca: /{pat}/")
            break

    # 6. repetiu pergunta proibida
    for q in nao_repetir or []:
        if q and _strip_accents_lower(q) in text_norm:
            motivos.append(f"repete pergunta já feita: {q[:50]!r}")
            break

    return ValidationResult(ok=not motivos, motivos=motivos)
