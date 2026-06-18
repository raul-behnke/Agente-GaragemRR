"""Tools do agente Breno em formato Agno.

Agno suporta tools `async def` nativas. Extrai schema JSON do type hint + docstring.
"""
from __future__ import annotations

import json
from contextvars import ContextVar

from loguru import logger

from services.calendar_service import criar_agendamento, listar_horarios
from services.faq_service import get_faq
from services.inventory_service import VehicleFilters, get_inventory

# Resultado do último agendar_visita bem-sucedido no turno corrente.
# Orchestrator lê após run_agent pra sincronizar appointment_id no LeadState.
last_appointment_result: ContextVar[dict | None] = ContextVar(
    "last_appointment_result", default=None
)


async def consultar_estoque(
    marca: str | None = None,
    modelo: str | None = None,
    ano_minimo: int | None = None,
    ano_maximo: int | None = None,
    preco_minimo: float | None = None,
    preco_maximo: float | None = None,
    km_maximo: int | None = None,
    cambio: str | None = None,
    combustivel: str | None = None,
    tipo_veiculo: str | None = None,
    carroceria: str | None = None,
    cor: str | None = None,
    portas_minimas: int | None = None,
    opcional: str | None = None,
    texto_livre: str | None = None,
) -> str:
    """Busca veículos no estoque real da Rafael Veículos.

    USE SEMPRE que precisar afirmar disponibilidade, preço, ano, km ou apresentar
    opções ao lead. Sem chamada desta tool, NUNCA mencione dados de veículos.

    Args:
        marca: Marca (CHEVROLET, RENAULT, FIAT, HYUNDAI, etc).
        modelo: Modelo (ONIX, DUSTER, KICKS, HB20, etc).
        ano_minimo: Ano mínimo do modelo.
        ano_maximo: Ano máximo do modelo.
        preco_minimo: Preço mínimo em reais.
        preco_maximo: Preço máximo em reais.
        km_maximo: Quilometragem máxima.
        cambio: Manual | Automático | CVT | Automatizado.
        combustivel: Flex | Diesel | Gasolina.
        tipo_veiculo: Carro | Moto.
        carroceria: Hatch | Sedan | SUV | Picape | Minivan | Crossover.
        cor: Branco | Preto | Prata | Vermelho | etc.
        portas_minimas: Número mínimo de portas.
        opcional: Item opcional desejado (Airbag, Ar condicionado, etc).
        texto_livre: Busca livre em título/marca/modelo/versão.

    Returns:
        JSON com {encontrou_exato, encontrou_alternativas, resumo_busca,
        veiculos, alternativas, total_estoque_ativo}.
    """
    args = {k: v for k, v in locals().items() if v is not None}
    logger.info(f"[tool consultar_estoque] args={args}")
    inv = get_inventory()
    result = await inv.search(VehicleFilters(**args))
    return result.model_dump_json()


async def buscar_horarios_livres(data: str = "amanhã") -> str:
    """Lista horários livres na agenda da Rafael Veículos para uma data.

    USE quando o lead quiser AGENDAR uma visita à loja. Sempre liste horários
    REAIS antes de propor — nunca invente.

    Loja abre seg-sex 08:30-18:30 e sábados 08:30-12:30. Domingo fechado.

    Args:
        data: data desejada — aceita "hoje", "amanhã", nome do dia ("sexta"),
            ou data ("22/05", "2026-05-22"). Padrão: "amanhã".

    Returns:
        JSON com {data, total, slots:[{inicio_iso, label}]}.
        Cada label já está formatado pra exibir ao lead ("quinta (22/05) às 09:00").
    """
    logger.info(f"[tool buscar_horarios_livres] data={data!r}")
    slots = await listar_horarios(data)
    return json.dumps({
        "total": len(slots),
        "slots": [s.model_dump() for s in slots],
    }, ensure_ascii=False)


async def agendar_visita(inicio_iso: str, contact_id: str, nome: str, veiculo_interesse: str = "") -> str:
    """Cria o agendamento OFICIAL no calendário do Breno para a visita.

    USE APENAS após o lead confirmar explicitamente o horário escolhido.
    Antes, SEMPRE chamou buscar_horarios_livres.

    Args:
        inicio_iso: data e hora ISO completa, ex: "2026-05-22T09:00:00-03:00".
            Use exatamente o inicio_iso retornado por buscar_horarios_livres.
        contact_id: ID do contato (vem do contexto do sistema).
        nome: nome do lead.
        veiculo_interesse: modelo do veículo (opcional, ajuda no título do evento).

    Returns:
        JSON com {ok, appointment_id, inicio_iso, label, endereco} ou {ok:false, erro}.
        Só confirme ao lead se ok=true. Use o label retornado pra confirmar
        ("Pronto, agendei pra você {label}").
    """
    logger.info(f"[tool agendar_visita] inicio={inicio_iso} contact={contact_id}")
    result = await criar_agendamento(
        contact_id=contact_id,
        nome=nome,
        inicio_iso=inicio_iso,
        veiculo_interesse=veiculo_interesse or None,
    )
    if result.get("ok"):
        last_appointment_result.set(result)
    return json.dumps(result, ensure_ascii=False)


async def consultar_faq(pergunta: str) -> str:
    """Busca resposta oficial no FAQ da Rafael Veículos (69 perguntas).

    Cobre: horários, localização, agendamento, garantia, financiamento,
    documentação, transferência, entrega, troca, consórcio, cartão, pós-venda.

    USE ANTES de responder qualquer pergunta institucional. Se score baixo
    (precisa_humano=true), encaminhe ao consultor humano.

    Args:
        pergunta: Pergunta do lead, reformulada para busca clara.

    Returns:
        JSON com {encontrou, faq_id, pergunta_oficial, resposta_bruta, score,
        precisa_humano, candidatos}. resposta_bruta vem em CAPS LOCK — reformule
        no tom cordial da loja antes de enviar ao lead.
    """
    logger.info(f"[tool consultar_faq] pergunta={pergunta!r}")
    result = await get_faq().search(pergunta)
    return result.model_dump_json()
