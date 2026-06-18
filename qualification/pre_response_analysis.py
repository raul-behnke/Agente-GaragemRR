"""Pre-response analysis — PRD §7.

Recebe turno + estado atual → devolve estrutura que orienta o agente.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from qualification.extractor import extract_fields, merge_into_state
from qualification.flows import (
    CampoPendente,
    deve_escalar_imediato,
    proximo_campo,
    qualificacao_completa,
)
from state.lead_state import LeadState


@dataclass
class PreResponseAnalysis:
    state: LeadState
    campos_detectados: list[str]
    campos_pendentes: list[str]
    proxima_pergunta_permitida: str | None
    proximo_campo: str | None
    proximo_campo_eh_sensivel: bool
    nao_repetir: list[str]
    deve_escalar: bool
    motivo_escalar: str | None
    qualificado_completo: bool


async def analyze(turno: str, state: LeadState) -> PreResponseAnalysis:
    detected = await extract_fields(turno, state)
    new_state = merge_into_state(state, detected)

    completo = qualificacao_completa(new_state)
    escala, motivo = deve_escalar_imediato(new_state)
    proximo: CampoPendente | None = None if (completo or escala) else proximo_campo(new_state)

    # Lista de campos pendentes (descritivos)
    pendentes: list[str] = []
    if not completo and not escala:
        # simula a sequência rodando uma cópia até esgotar
        tmp = new_state.model_copy(deep=True)
        max_iter = 20
        while max_iter > 0:
            p = proximo_campo(tmp)
            if not p:
                break
            pendentes.append(p.campo)
            # marca como satisfeito com placeholder coerente
            setattr(tmp, p.campo, _placeholder_for(p.campo))
            max_iter -= 1

    analysis = PreResponseAnalysis(
        state=new_state,
        campos_detectados=list(detected.keys()),
        campos_pendentes=pendentes,
        proxima_pergunta_permitida=proximo.pergunta_permitida if proximo else None,
        proximo_campo=proximo.campo if proximo else None,
        proximo_campo_eh_sensivel=proximo.eh_dado_sensivel if proximo else False,
        nao_repetir=list(new_state.perguntas_feitas),
        deve_escalar=completo or escala,
        motivo_escalar=motivo or ("qualificação completa" if completo else None),
        qualificado_completo=completo,
    )

    logger.info(
        f"[pre_analysis] contact={new_state.contact_id} intencao={new_state.intencao} "
        f"detectados={analysis.campos_detectados} pendentes={pendentes[:3]} "
        f"escala={analysis.deve_escalar}"
    )
    return analysis


def _placeholder_for(campo: str) -> Any:
    if campo in {
        "fin_possui_cnh", "telefone_confirmado", "consorcio_contemplado",
    }:
        return True
    if campo in {
        "troca_ano", "troca_km", "fin_entrada", "fin_parcela_pretendida",
    }:
        return 1
    return "_"
