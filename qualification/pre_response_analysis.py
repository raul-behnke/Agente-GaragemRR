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

    # Anti-loop (espelha amc question_planner): campos perguntados >=2x sem
    # resposta utilizável são PULADOS. Resolve os loops "intencao=None".
    pular = {
        c for c in set(new_state.campos_perguntados)
        if new_state.campos_perguntados.count(c) >= 2
    }

    # Próximo campo: o primeiro pendente que NÃO está na lista de pulados.
    proximo: CampoPendente | None = None
    pendentes: list[str] = []
    loop_exausto = False
    if not completo and not escala:
        tmp = new_state.model_copy(deep=True)
        max_iter = 20
        while max_iter > 0:
            p = proximo_campo(tmp)
            if not p:
                break
            if p.campo not in pular:
                pendentes.append(p.campo)
                if proximo is None:
                    proximo = p
            # marca como satisfeito (placeholder) p/ avançar a simulação,
            # seja porque já registramos, seja porque está pulado.
            setattr(tmp, p.campo, _placeholder_for(p.campo))
            max_iter -= 1
        # Tinha pendência real mas tudo caiu na lista de pulados → escala humana
        # em vez de ficar repetindo a mesma pergunta (mata o loop).
        if proximo is None and proximo_campo(new_state) is not None:
            loop_exausto = True

    deve_escalar = completo or escala or loop_exausto
    if loop_exausto and not motivo:
        motivo = "anti-loop: campo(s) perguntado(s) 2x sem resposta — escala humana"

    analysis = PreResponseAnalysis(
        state=new_state,
        campos_detectados=list(detected.keys()),
        campos_pendentes=pendentes,
        proxima_pergunta_permitida=proximo.pergunta_permitida if proximo else None,
        proximo_campo=proximo.campo if proximo else None,
        proximo_campo_eh_sensivel=proximo.eh_dado_sensivel if proximo else False,
        nao_repetir=list(new_state.perguntas_feitas),
        deve_escalar=deve_escalar,
        motivo_escalar=motivo or ("qualificação completa" if completo else None),
        qualificado_completo=completo,
    )

    logger.info(
        f"[pre_analysis] contact={new_state.contact_id} intencao={new_state.intencao} "
        f"detectados={analysis.campos_detectados} pendentes={pendentes[:3]} "
        f"pular={sorted(pular)} escala={analysis.deve_escalar}"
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
