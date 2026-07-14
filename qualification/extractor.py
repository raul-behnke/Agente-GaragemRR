"""Extrator de campos via OpenAI (JSON mode).

Lê o turno concatenado + estado atual e devolve apenas os campos NOVOS detectados.
Aceita respostas fora de ordem (PRD §6).
"""
from __future__ import annotations

import json
import time

from loguru import logger
from openai import AsyncOpenAI

from app.config import get_settings
from services.usage_tracker import record_llm_usage
from state.lead_state import LeadState

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=get_settings().OPENAI_KEY)
    return _client


EXTRACTION_SYSTEM = """Você é um extrator de informações de leads automotivos da Rafael Veículos.
Leia a mensagem do lead e devolva SOMENTE os campos mencionados. Não invente.

REGRA CRÍTICA DE CONTEXTO: respostas curtas ("sim", "possuo", "tenho",
"quitado", "automático", "à vista") só fazem sentido com a ÚLTIMA pergunta
do bot. Sempre interprete a resposta dentro desse contexto:

- Bot perguntou "Você possui CNH?" → lead: "Possuo" / "Possuo sim" / "Sim, tenho"
  → {"fin_possui_cnh": true}
- Bot perguntou "Você possui CNH?" → lead: "Não" / "Não tenho ainda"
  → {"fin_possui_cnh": false}
- Bot perguntou "Está quitado ou financiado?" → lead: "Quitado"
  → {"troca_status": "quitado"}
- Bot perguntou "Pretende vir até a loja ou continuar pelo WhatsApp?" → "Loja"
  → {"preferencia_atendimento": "loja"}
- Bot perguntou "À vista, financiamento, cartão ou consórcio?" → "Financiamento"
  → {"intencao": "financiamento", "metodo_negociacao": "financiamento"}

Campos possíveis:

- nome (string): nome do lead.
- veiculo_interesse (string): veículo que o lead quer COMPRAR (não o de troca).
  DETECÇÃO AGGRESSIVA na 1ª mensagem: extraia o modelo mesmo de perguntas curtas
  como "Qual valor da Oroch?", "Vcs tem Siena?", "HB20 automático?", "Strada 2020",
  "tem Uno 2002 a 2005?". Inclua atributos relevantes mencionados (câmbio, ano,
  faixa de ano, cor) no próprio texto, ex: "HB20 automático", "Uno 2002-2005",
  "Oroch prata". Se o lead só falou faixa de preço sem modelo ("carro até 20 mil"),
  NÃO preencha veiculo_interesse — isso é filtro de busca, não veículo.
- intencao (enum): compra | troca | financiamento | cartao | consorcio | troco_na_troca.
  REGRAS de classificação (PRIORIDADE NESSA ORDEM):
  1. troco_na_troca → lead tem CONSÓRCIO/CARTA CONTEMPLADA + quer dar veículo na troca também,
     OU diz literalmente "troco na troca". Sinais: menciona "consórcio contemplado" + "troca",
     ou "tenho carta" + "tem meu carro".
  2. consorcio → lead fala em consórcio mas SEM mencionar troca de veículo.
  3. financiamento → lead quer financiar / simular financiamento.
  4. cartao → lead quer pagar no cartão de crédito (ESCOLHA ATIVA, não pergunta).
     ⚠️ NÃO classifique cartao só porque o lead mencionou a palavra. Perguntas como
     "vocês parcelam no cartão?", "até quantas vezes no cartão?", "aceitam cartão?"
     são DÚVIDAS de FAQ — NÃO setam intencao=cartao nem metodo_negociacao=cartao.
     Só classifique cartao quando o lead disser algo como "vou pagar no cartão",
     "quero parcelar no cartão", ou responder "cartão" ao menu de forma de pagamento.
  5. troca → lead menciona dar um veículo na troca, sem consórcio envolvido.
  6. compra → à vista, sem detalhar, ou genérico.

  INFERÊNCIA OBRIGATÓRIA: se o lead mencionar dados do veículo de troca (modelo, ano, km, status)
  sem dizer "compra à vista" ou "financiamento", inferir intencao=troca.
  Se o lead mencionar querer simulação/financiamento, inferir intencao=financiamento.

- metodo_negociacao (enum): a_vista | financiamento | cartao | consorcio | troca.
- motivacao (string): motivo da compra/troca.
- preferencia_atendimento (enum): loja | whatsapp.
- troca_modelo (string), troca_ano (int), troca_km (int), troca_status (quitado | financiado).
  ATENÇÃO: troca_status SÓ aceita os valores "quitado" ou "financiado". NUNCA use "troca",
  "compra" ou qualquer outro valor. Se o lead não disse explicitamente que o veículo está
  quitado ou financiado, OMITA o campo troca_status.
- troca_motivacao (string).
- fin_possui_cnh (bool), fin_nome_completo, fin_cpf (apenas dígitos), fin_data_nascimento (YYYY-MM-DD),
  fin_email, fin_local_trabalho, fin_profissao, fin_endereco, fin_nome_mae,
  fin_entrada (number), fin_parcela_pretendida (number).
- consorcio_contemplado (bool).
- visita_dia (string), visita_horario (string).
- telefone_confirmado (bool): TRUE somente se o lead confirmar EXPLICITAMENTE.

Retorne JSON com APENAS os campos detectados. Sem campos vazios/nulos.

Exemplos:

Lead: "Quero trocar meu Argo 2020 quitado, tem 70 mil km"
→ {"intencao":"troca","troca_modelo":"Fiat Argo","troca_ano":2020,"troca_km":70000,"troca_status":"quitado"}

Lead: "Tenho consorcio contemplado e ainda quero dar meu carro na troca"
→ {"intencao":"troco_na_troca","consorcio_contemplado":true}

Lead: "Sou o João, quero saber se vocês fazem financiamento"
→ {"nome":"João","intencao":"financiamento"}

Lead: "Até quantas vezes vocês parcelam no cartão?"
→ {}  (pergunta de FAQ, NÃO classifica intencao)

Lead: "Vocês aceitam cartão?"
→ {}  (pergunta de FAQ, NÃO classifica intencao)

Lead: (bot perguntou "À vista, financiamento, cartão ou consórcio?") "cartão"
→ {"intencao":"cartao","metodo_negociacao":"cartao"}

Lead: "Qual valor da Oroch prata?"
→ {"veiculo_interesse":"Renault Oroch prata"}

Lead: "Vcs tem Siena aí?"
→ {"veiculo_interesse":"Fiat Siena"}

Lead: "Quero saber sobre o HB20 Automático"
→ {"veiculo_interesse":"HB20 automático"}

Lead: "Bom dia qual valor do HB20?"
→ {"veiculo_interesse":"HB20"}

Lead: "Tem algum Uno 2002 até 2005?"
→ {"veiculo_interesse":"Fiat Uno 2002-2005"}

Lead: "carro até 20 mil"
→ {}  (faixa de preço, sem modelo — não preencher veiculo_interesse)
"""


async def extract_fields(turno: str, state: LeadState) -> dict:
    """Roda extração e devolve dict com campos detectados (apenas novos)."""
    client = _get_client()
    s = get_settings()

    estado_resumo = state.model_dump(
        exclude_none=True,
        exclude={"perguntas_feitas", "veiculos_apresentados_ids"},
    )

    # ÚLTIMA pergunta feita pelo bot — crítico para resolver respostas curtas
    # tipo "sim", "possuo", "quitado" → o LLM precisa saber o que foi perguntado.
    ultima_pergunta = state.perguntas_feitas[-1] if state.perguntas_feitas else None

    contexto_pergunta = (
        f"\nÚLTIMA pergunta feita pelo bot ao lead: {ultima_pergunta!r}\n"
        f"(Se a resposta do lead for curta tipo 'sim', 'possuo', 'tenho', "
        f"'quitado', 'à vista', interprete no CONTEXTO dessa pergunta.)\n"
    ) if ultima_pergunta else ""

    user_msg = (
        f"Estado atual do lead (apenas referência, para você saber o que já temos):\n"
        f"{json.dumps(estado_resumo, ensure_ascii=False)}\n"
        f"{contexto_pergunta}\n"
        f"Mensagem(ns) atual(is) do lead:\n{turno}\n\n"
        f"Extraia somente campos NOVOS ou ATUALIZADOS mencionados nessa mensagem "
        f"(inferindo da pergunta anterior quando aplicável)."
    )

    try:
        _t0 = time.perf_counter()
        resp = await client.chat.completions.create(
            model=s.EXTRACTOR_MODEL,
            response_format={"type": "json_object"},
            temperature=0.0,
            messages=[
                {"role": "system", "content": EXTRACTION_SYSTEM},
                {"role": "user", "content": user_msg},
            ],
        )
        _latency_ms = int((time.perf_counter() - _t0) * 1000)
        _usage = getattr(resp, "usage", None)
        await record_llm_usage(
            model=s.EXTRACTOR_MODEL,
            call_type="extract",
            input_tokens=getattr(_usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(_usage, "completion_tokens", 0) or 0,
            total_tokens=getattr(_usage, "total_tokens", None),
            latency_ms=_latency_ms,
        )
        content = resp.choices[0].message.content or "{}"
        data = json.loads(content)
        if not isinstance(data, dict):
            return {}
        # Filtra valores vazios
        clean = {k: v for k, v in data.items() if v not in (None, "", [])}
        logger.info(f"[extractor] campos={list(clean.keys())}")
        return clean
    except Exception as e:
        logger.error(f"[extractor] falhou: {e}")
        return {}


def merge_into_state(state: LeadState, fields: dict) -> LeadState:
    """Atualiza o LeadState com campos extraídos, validando tipos."""
    if not fields:
        return state
    valid_keys = set(LeadState.model_fields.keys())
    updates = {k: v for k, v in fields.items() if k in valid_keys}
    if not updates:
        return state
    base = state.model_dump()
    new_data = {**base, **updates}
    try:
        return LeadState.model_validate(new_data)
    except Exception as e:
        logger.warning(f"[extractor] merge falhou ({e}), tentando campo-a-campo")
        accepted: dict = {}
        for k, v in updates.items():
            candidate = {**base, **accepted, k: v}
            try:
                LeadState.model_validate(candidate)
                accepted[k] = v
            except Exception as fe:
                logger.warning(f"[extractor] descartando {k}={v!r}: {fe}")
        return LeadState.model_validate({**base, **accepted})
