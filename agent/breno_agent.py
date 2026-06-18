"""Breno — agente Agno (provider OpenAI) com tools async.

Em vez de loop manual de function-calling, delegamos pro Agno Agent
que gerencia tool invocation, history-to-context e session persistence.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from agno.agent import Agent
from agno.db.sqlite import SqliteDb
from agno.models.openai import OpenAIChat
from loguru import logger

from agent.tools import (
    agendar_visita,
    buscar_horarios_livres,
    consultar_estoque,
    consultar_faq,
)
from app.config import get_settings
from qualification.pre_response_analysis import PreResponseAnalysis
from services.usage_tracker import record_llm_usage


def _extract_agno_tokens(response) -> tuple[int, int, int | None]:
    """Best-effort: tokens de RunResponse.metrics do Agno (formato varia por versão)."""
    m = getattr(response, "metrics", None)
    if m is None:
        return 0, 0, None

    def _num(val) -> int:
        if isinstance(val, (list, tuple)):
            return sum(int(x or 0) for x in val)
        try:
            return int(val or 0)
        except (TypeError, ValueError):
            return 0

    def _get(name):
        if isinstance(m, dict):
            return m.get(name)
        return getattr(m, name, None)

    inp = _num(_get("input_tokens"))
    out = _num(_get("output_tokens"))
    tot = _get("total_tokens")
    tot = _num(tot) if tot is not None else None
    return inp, out, tot

ROOT = Path(__file__).resolve().parent.parent
SYSTEM_PROMPT = (ROOT / "agent" / "prompts" / "system_prompt.md").read_text()

# DB de sessão do Agno (separado do nosso agent.db — Agno gerencia tabelas próprias)
_AGNO_DB_PATH = str(ROOT / "data" / "agno_sessions.db")
_agno_db = SqliteDb(db_file=_AGNO_DB_PATH)


@dataclass
class AgentRun:
    response_text: str
    tool_calls: list[dict] = field(default_factory=list)


def _create_agent(*, session_id: str, contact_id: str) -> Agent:
    s = get_settings()
    return Agent(
        name="Breno",
        model=OpenAIChat(id=s.OPENAI_MODEL, api_key=s.OPENAI_KEY),
        description=SYSTEM_PROMPT,
        instructions=[],  # instruções já estão no description (markdown completo)
        tools=[consultar_estoque, consultar_faq, buscar_horarios_livres, agendar_visita],
        db=_agno_db,
        session_id=session_id,
        user_id=contact_id,
        add_history_to_context=True,
        num_history_runs=8,
        markdown=False,
        add_datetime_to_context=True,
    )


def build_context(
    analysis: PreResponseAnalysis,
    turno: str,
    historico: list[dict],
    system_injections: list[str] | None = None,
) -> str:
    """Monta o input do turno com estado + decisão do backend + injections."""
    state = analysis.state
    estado_dict = state.model_dump(
        exclude_none=True,
        exclude={"perguntas_feitas", "veiculos_apresentados_ids"},
    )

    historico_resumido = "\n".join(
        f"  [{m.get('direction')}] {m.get('body', '')[:120]}"
        for m in historico[-6:]
    ) or "  (sem histórico recente)"

    nao_repetir = "\n".join(f"- {q}" for q in analysis.nao_repetir) or "- (nenhuma)"

    inj_block = ""
    if system_injections:
        inj_block = (
            "\n# Notas operacionais do SISTEMA (decisões já tomadas — apenas reaja)\n"
            + "\n".join(f"- {i}" for i in system_injections)
        )

    return f"""[NOTAS INVISÍVEIS DO SISTEMA]

# Identificadores (use exatamente esses nas tools)
- contact_id: {state.contact_id}
- nome_lead: {state.nome or '-'}
- veiculo_interesse: {state.veiculo_interesse or '-'}

# Estado atual do lead
{json.dumps(estado_dict, ensure_ascii=False, indent=2)}

# Histórico recente
{historico_resumido}

# Perguntas que VOCÊ já fez (NÃO REPITA)
{nao_repetir}

# Decisão do backend
- Próximo campo pendente: {analysis.proximo_campo or '(nenhum)'}
- Próxima pergunta permitida: {analysis.proxima_pergunta_permitida or '(nenhuma — escalar)'}
- Deve escalar agora? {analysis.deve_escalar}
- Motivo escalar: {analysis.motivo_escalar or '-'}
- Qualificação completa? {analysis.qualificado_completo}
{inj_block}

# O que fazer agora
1. Se o lead fez uma pergunta, RESPONDA primeiro (use consultar_faq ou consultar_estoque).
2. Se o SISTEMA já enviou fotos (ver notas), comente brevemente e siga — NÃO chame tool de fotos.
3. Se `deve_escalar=true`, encerre com mensagem de handoff.
4. Senão, faça a `próxima pergunta permitida` (pode adaptar tom, mantenha essência).
5. Nunca invente dados de veículo. Use somente o que voltar das tools.

[MENSAGEM ATUAL DO LEAD]
{turno}
"""


async def run_agent(
    *,
    analysis: PreResponseAnalysis,
    turno: str,
    historico: list[dict],
    system_injections: list[str] | None = None,
) -> AgentRun:
    """Roda o Agno Agent e devolve resposta + log de tool_calls."""
    session_id = analysis.state.contact_id
    contact_id = analysis.state.contact_id

    agent = _create_agent(session_id=session_id, contact_id=contact_id)
    input_text = build_context(analysis, turno, historico, system_injections)

    s = get_settings()
    try:
        _t0 = time.perf_counter()
        response = await agent.arun(input=input_text)
        _latency_ms = int((time.perf_counter() - _t0) * 1000)
    except Exception as e:
        logger.error(f"[agent] erro Agno: {e}")
        return AgentRun(
            response_text="Tive uma instabilidade aqui. Pode mandar de novo num instante?"
        )

    _in, _out, _tot = _extract_agno_tokens(response)
    await record_llm_usage(
        model=s.OPENAI_MODEL,
        call_type="agent",
        input_tokens=_in,
        output_tokens=_out,
        total_tokens=_tot,
        latency_ms=_latency_ms,
    )

    text = (response.content or "").strip()

    # Extrai tool_calls do response (auditoria)
    tool_calls_log: list[dict] = []
    try:
        messages = getattr(response, "messages", None) or []
        for msg in messages:
            tcs = getattr(msg, "tool_calls", None) or []
            for tc in tcs:
                fn = getattr(tc, "function", None) or tc.get("function", {})
                tool_calls_log.append({
                    "name": getattr(fn, "name", None) or fn.get("name", ""),
                    "args": getattr(fn, "arguments", None) or fn.get("arguments", ""),
                })
    except Exception:
        pass

    logger.info(
        f"[agent] resposta chars={len(text)} tool_calls={len(tool_calls_log)} "
        f"tools={[tc['name'] for tc in tool_calls_log]}"
    )
    return AgentRun(response_text=text, tool_calls=tool_calls_log)
