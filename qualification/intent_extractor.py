"""Intent extractor — LLM separado que roda ANTES do agente.

Espelha o padrão amc-agno: o orquestrador detecta intenções específicas
(pedir fotos, querer humano, perguntar sobre veículo) fora do agente,
e injeta o resultado no contexto. O agente não decide envio de fotos.
"""
from __future__ import annotations

import json
import re
import time

from loguru import logger
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.config import get_settings
from services.usage_tracker import record_llm_usage

# Marcadores DETERMINÍSTICOS de ruído de sistema (não é msg real do lead).
# Só confiamos em is_noise=true do LLM se a msg casar com um destes — evita
# falso positivo que mata respostas curtas reais ("Sim", "Pode", "Quitado").
_NOISE_PATTERNS = [
    re.compile(r"opportunity\s+created", re.I),
    re.compile(r"sent\s+from\s+another\s+device", re.I),
    re.compile(r"forwarded.*message", re.I),
    re.compile(r"file:\s*undefined", re.I),
    re.compile(r"name\s+file:\s*undefined", re.I),
    re.compile(r"https?://chat\.whatsapp\.com/\S+", re.I),
]
_HUMAN_REQUEST_RE = re.compile(
    r"\b(quer[oia]?\s+(?:falar|conversar)\s+com\s+(?:um\s+)?(?:humano|pessoa|vendedor|consultor|atendente)|"
    r"(?:passa|pode\s+passar)\s+para\s+(?:(?:um|o)\s+)?(?:humano|vendedor|consultor|atendente)|"
    r"me\s+liga|podem\s+me\s+ligar|quero\s+uma\s+liga[cç][aã]o|"
    r"chama\s+(?:o\s+)?(?:vendedor|consultor|gerente))\b",
    re.I,
)


def _is_system_noise(turno: str) -> bool:
    t = (turno or "").strip()
    if not t:
        return True
    # Mensagem que é SÓ um link (sem texto do lead) → ruído.
    if re.fullmatch(r"https?://\S+", t):
        return True
    return any(p.search(t) for p in _NOISE_PATTERNS)


def _is_human_request(turno: str) -> bool:
    return bool(_HUMAN_REQUEST_RE.search(turno or ""))


class TurnIntent(BaseModel):
    is_asking_for_photos: bool = Field(default=False)
    is_accepting_info: bool = Field(default=False)
    is_asking_for_vehicle: bool = Field(default=False)
    wants_human: bool = Field(default=False)
    visit_intent: bool = Field(default=False)
    vehicle_query: str | None = None
    # NOVOS — triagem de mensagens não-cliente / ruído de sistema / spam
    is_noise: bool = Field(default=False)
    is_external_offer: bool = Field(default=False)
    is_mp_credit: bool = Field(default=False)
    is_operational_question: bool = Field(default=False)
    # TRUE se o veículo ofertado/mencionado é MOTO (loja só trabalha carro).
    is_moto: bool = Field(default=False)


_INTENT_SYSTEM = """Classifique a INTENÇÃO da mensagem do lead numa revenda de veículos.

Retorne JSON estrito com os campos:

- is_asking_for_photos (bool): TRUE se o lead pede para RECEBER fotos do estoque
  ("tem fotos?", "manda foto", "quero ver", "como é por dentro").
  FALSE se ele está OFERECENDO mandar fotos do carro DELE (troca).

- is_accepting_info (bool): TRUE se está aceitando receber info ("pode sim",
  "claro", "manda", "quero saber", "show").

- is_asking_for_vehicle (bool): TRUE se está pedindo opções/buscando veículo
  ("tem suv?", "tem algo barato?", "mostra opções", "tem mais?").

- wants_human (bool): TRUE se quer falar com humano/gerente/vendedor explicitamente.

- visit_intent (bool): TRUE se sinaliza visita à loja ("qual endereço?",
  "horário?", "vou aí", "posso ir sábado?").

- vehicle_query (string ou null): modelo/marca/categoria mencionados pelo lead
  no turno atual. Ex: "Renegade", "SUV automática", "Argo" → use null se não houve.

- is_noise (bool): TRUE se a mensagem é RUÍDO DE SISTEMA / não é mensagem real
  do cliente. Sinais: "Opportunity created", "Sent from another device",
  "reply ... message: respondido", "forwarded type message: document name file: undefined",
  textos só com link de grupo WhatsApp ("chat.whatsapp.com/..."), msg totalmente vazia.

- is_external_offer (bool): TRUE se o lead está OFERECENDO vender/anunciar algo
  pra loja (não comprar). Sinais: "tô com um/uma X pra vender", "vocês interessa?",
  "tenho um carro/moto pra revender", "quero anunciar".

- is_moto (bool): TRUE se o veículo que o lead oferece/menciona é MOTO/motocicleta
  (Falcon, CG, Fan, Biz, Factor, Bros, Twister, XRE, PCX, etc). Rafael Veículos só
  trabalha com CARROS — moto é fora do escopo. FALSE se for carro ou indefinido.

- is_mp_credit (bool): TRUE se o lead menciona crédito aprovado / pré-aprovado
  do Mercado Pago ou Mercado Livre. Sinais: "crédito aprovado no Mercado Pago",
  "tenho aprovação do MP", "financiar pelo Mercado Pago".

- is_operational_question (bool): TRUE quando o lead faz uma pergunta sobre
  política/processo da loja que precisa de fonte oficial (ex.: garantia,
  documentação, formas de pagamento, financiamento, entrega, endereço,
  horários, test drive). FALSE para pedido de veículo, resposta de funil,
  simulação explícita de financiamento ou pergunta de preço/estoque.

Exemplos:
- "tem fotos?" → {"is_asking_for_photos":true}
- "manda fotos do Renegade" → {"is_asking_for_photos":true,"vehicle_query":"Renegade"}
- "vou te enviar foto do meu carro" → {"is_asking_for_photos":false}
- "pode sim" → {"is_accepting_info":true}
- "tem alguma suv?" → {"is_asking_for_vehicle":true,"vehicle_query":"suv"}
- "Opportunity created" → {"is_noise":true}
- "Sent from another device" → {"is_noise":true}
- "https://chat.whatsapp.com/J1Z6zDuAWwpIcxCvyrEcTy" → {"is_noise":true}
- "Tô com uma Falcon pra vender, vocês interessa?" → {"is_external_offer":true,"is_moto":true}
- "Quero vender meu Gol 2012, vocês compram?" → {"is_external_offer":true,"is_moto":false}
- "Tenho crédito aprovado no Mercado Pago pra financiar" → {"is_mp_credit":true}
- "Vocês financiam esse veículo?" → {"is_operational_question":true}
- "Quero fazer uma simulação" → {"is_operational_question":false}
"""


_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=get_settings().OPENAI_KEY)
    return _client


async def extract_intent(turno: str) -> TurnIntent:
    if not turno.strip():
        return TurnIntent()

    deterministic_human = _is_human_request(turno)

    s = get_settings()
    client = _get_client()
    try:
        _t0 = time.perf_counter()
        resp = await client.chat.completions.create(
            model=s.EXTRACTOR_MODEL,
            response_format={"type": "json_object"},
            temperature=0.0,
            messages=[
                {"role": "system", "content": _INTENT_SYSTEM},
                {"role": "user", "content": turno},
            ],
        )
        _latency_ms = int((time.perf_counter() - _t0) * 1000)
        _usage = getattr(resp, "usage", None)
        await record_llm_usage(
            model=s.EXTRACTOR_MODEL,
            call_type="intent",
            input_tokens=getattr(_usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(_usage, "completion_tokens", 0) or 0,
            total_tokens=getattr(_usage, "total_tokens", None),
            latency_ms=_latency_ms,
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        intent = TurnIntent.model_validate(data)
        # Pedido de humano é uma regra de segurança: o regex cobre variações
        # óbvias mesmo quando o classificador LLM estiver conservador.
        intent.wants_human = intent.wants_human or deterministic_human
        # Gate determinístico: descarta is_noise falso-positivo em resposta real curta.
        if intent.is_noise and not _is_system_noise(turno):
            logger.info(f"[intent] is_noise descartado (resposta real) turno={turno[:40]!r}")
            intent.is_noise = False
        logger.info(
            f"[intent] fotos={intent.is_asking_for_photos} "
            f"veiculo={intent.is_asking_for_vehicle} "
            f"humano={intent.wants_human} visita={intent.visit_intent} "
            f"noise={intent.is_noise} ext_offer={intent.is_external_offer} "
            f"moto={intent.is_moto} "
            f"mp_credit={intent.is_mp_credit} query={intent.vehicle_query!r}"
            f" faq_question={intent.is_operational_question}"
        )
        return intent
    except Exception as e:
        logger.error(f"[intent] falhou: {e}")
        return TurnIntent(wants_human=deterministic_human)
