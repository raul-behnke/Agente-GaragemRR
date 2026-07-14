"""Serviço de handoff — registra efeitos comerciais no GHL."""
from __future__ import annotations

from loguru import logger
from pydantic import BaseModel

from app.config import get_settings
from services.ghl_client import GHLClient

# Tags padronizadas do agente
TAG_AGENTE_IA = "agent-ia"
TAG_LEAD_QUALIFICADO = "lead-qualificado"
TAG_AGUARDANDO_VENDEDOR = "aguardando-vendedor"
TAG_INTERESSE_FINANCIAMENTO = "interesse-financiamento"
TAG_INTERESSE_TROCA = "interesse-troca"
TAG_TROCO_NA_TROCA_PRIORITARIO = "troco-na-troca-prioritario"
TAG_AGENDAMENTO_SOLICITADO = "agendamento-solicitado"

REQUIRED_TAGS = [
    TAG_AGENTE_IA,
    TAG_LEAD_QUALIFICADO,
    TAG_AGUARDANDO_VENDEDOR,
    TAG_INTERESSE_FINANCIAMENTO,
    TAG_INTERESSE_TROCA,
    TAG_TROCO_NA_TROCA_PRIORITARIO,
    TAG_AGENDAMENTO_SOLICITADO,
]


class HandoffResult(BaseModel):
    contact_id: str
    tags_applied: list[str]
    note_id: str | None = None
    opportunity_id: str | None = None
    opportunity_stage: str | None = None
    seller_user_id: str | None = None
    tag_removed: bool = False


async def ensure_required_tags() -> dict[str, str]:
    """Idempotente: garante que as 7 tags do agente existem na location.
    Retorna mapa {nome: id}.
    """
    async with GHLClient() as ghl:
        existing = await ghl.list_location_tags()
        existing_by_name = {t["name"].lower(): t for t in existing}
        result: dict[str, str] = {}
        for name in REQUIRED_TAGS:
            t = existing_by_name.get(name.lower())
            if t:
                result[name] = t["id"]
                continue
            try:
                created = await ghl.create_location_tag(name)
                tag_obj = created.get("tag", created)
                result[name] = tag_obj.get("id", "")
                logger.info(f"[handoff] tag criada: {name}")
            except Exception as e:
                logger.error(f"[handoff] falha ao criar tag {name}: {e}")
    return result


async def aplicar_tags(contact_id: str, tags: list[str]) -> None:
    if not tags:
        return
    async with GHLClient() as ghl:
        await ghl.add_tags(contact_id, tags)
    logger.info(f"[handoff] tags aplicadas contact={contact_id} tags={tags}")


async def registrar_nota(contact_id: str, body: str) -> str | None:
    async with GHLClient() as ghl:
        result = await ghl.create_note(contact_id, body)
    note = result.get("note", result)
    note_id = note.get("id") if isinstance(note, dict) else None
    logger.info(f"[handoff] nota criada contact={contact_id} note_id={note_id}")
    return note_id


async def escalar_para_vendedor(
    *,
    contact_id: str,
    contact_name: str | None,
    motivo: str,
    intencao: str | None,
    nota_resumo: str,
    prioridade_alta: bool = False,
) -> HandoffResult:
    """Cria nota, oportunidade e remove a tag que ativa o agente.

    A remoção da tag é deliberadamente o último passo: enquanto a nota ou a
    oportunidade não forem registradas, o agente continua habilitado e o
    contexto não fica sem responsável.
    """
    s = get_settings()

    tags = [TAG_LEAD_QUALIFICADO, TAG_AGUARDANDO_VENDEDOR]
    if intencao == "troca":
        tags.append(TAG_INTERESSE_TROCA)
    elif intencao == "financiamento":
        tags.append(TAG_INTERESSE_FINANCIAMENTO)
    elif intencao == "troco_na_troca":
        tags.append(TAG_TROCO_NA_TROCA_PRIORITARIO)
    if prioridade_alta:
        tags.append(TAG_TROCO_NA_TROCA_PRIORITARIO)

    tags = list(dict.fromkeys(tags))  # dedup mantendo ordem

    note_id = await registrar_nota(contact_id, nota_resumo)

    await aplicar_tags(contact_id, tags)

    opp_id: str | None = None
    async with GHLClient() as ghl:
        try:
            payload = {
                "locationId": s.LOCATION_ID,
                "pipelineId": s.PIPELINE_ID_VENDAS,
                "pipelineStageId": s.STAGE_EM_NEGOCIACAO,
                "status": "open",
                "contactId": contact_id,
                "name": f"{contact_name or 'Lead'} — atendido pelo agente Breno",
                "assignedTo": s.DEFAULT_SELLER_USER_ID,
            }
            res = await ghl.upsert_opportunity(payload)
            opp = res.get("opportunity", res)
            opp_id = opp.get("id") if isinstance(opp, dict) else None
            logger.info(f"[handoff] opportunity upsert contact={contact_id} opp={opp_id}")
        except Exception as e:
            logger.error(f"[handoff] upsert_opportunity falhou contact={contact_id}: {e}")

    tag_removed = False
    try:
        async with GHLClient() as ghl:
            await ghl.remove_tags(contact_id, [TAG_AGENTE_IA])
        tag_removed = True
        logger.info(f"[handoff] tag {TAG_AGENTE_IA} removida contact={contact_id}")
    except Exception as e:
        logger.error(f"[handoff] remoção da tag {TAG_AGENTE_IA} falhou contact={contact_id}: {e}")

    return HandoffResult(
        contact_id=contact_id,
        tags_applied=tags,
        note_id=note_id,
        opportunity_id=opp_id,
        opportunity_stage=s.STAGE_EM_NEGOCIACAO,
        seller_user_id=s.DEFAULT_SELLER_USER_ID,
        tag_removed=tag_removed,
    )


def montar_nota_resumo(
    *,
    nome: str | None,
    telefone: str | None,
    veiculo_interesse: str | None,
    intencao: str | None,
    dados_extras: dict,
    preferencia: str | None,
    agendamento: str | None,
    motivo: str,
    ultima_mensagem: str | None,
    prioridade_alta: bool = False,
) -> str:
    intencao_map = {
        "compra": "01-Compra",
        "troca": "02-Troca",
        "financiamento": "03-Simulação de Financiamento",
        "cartao": "04-Cartão de Crédito",
        "consorcio": "05-Consórcio",
        "troco_na_troca": "06-Troco na Troca",
    }
    extras_lines = []
    for k, v in dados_extras.items():
        if v in (None, "", []):
            continue
        extras_lines.append(f"- {k}: {v}")
    extras_block = "\n".join(extras_lines) if extras_lines else "- (sem dados específicos)"

    return (
        "[BOT BRENO] Resumo do atendimento\n\n"
        f"Nome: {nome or '-'}\n"
        f"Telefone: {telefone or '-'}\n"
        f"Veículo de interesse: {veiculo_interesse or '-'}\n"
        f"Intenção: {intencao_map.get(intencao or '', intencao or '-')}\n\n"
        "Dados coletados:\n"
        f"{extras_block}\n\n"
        f"Preferência: {preferencia or 'não declarada'}\n"
        f"Agendamento: {agendamento or 'não solicitado'}\n"
        f"Prioridade: {'ALTA' if prioridade_alta else 'NORMAL'}\n\n"
        f"Motivo do handoff: {motivo}\n"
        f"Última mensagem do lead: {ultima_mensagem!r}\n"
    )
