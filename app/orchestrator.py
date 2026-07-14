"""Orquestrador — cancel & restart + pipeline completo."""
from __future__ import annotations

import asyncio
import json
import re
import time

from loguru import logger

from agent.breno_agent import AgentRun, run_agent
from agent.tools import last_appointment_result, last_faq_result
from app.config import get_settings
from qualification.intent_extractor import extract_intent
from qualification.pre_response_analysis import analyze
from services.ghl_client import GHLClient, GHLClientError
from services.events import (
    APPOINTMENT_CREATED,
    CONVERSATION_STARTED,
    HANDOFF_CREATED,
    OPPORTUNITY_CREATED,
    emit_event,
    now_iso,
)
from services.handoff_service import escalar_para_vendedor, montar_nota_resumo
from services.faq_service import get_faq
from services.usage_tracker import set_turn_context
from storage.repositories.opportunity import upsert_opportunity as upsert_opp_tracking
from services.inventory_service import (
    get_vehicle_photo_urls_by_id,
    resolve_vehicle_for_photos,
)
from services.listing_parser import extrair_veiculo_da_mensagem
from services.transcription import (
    AUDIO_EXTENSIONS,
    is_voice_note,
    transcrever_audio,
)
from state.lead_state import LeadState
from storage.db import SessionLocal
from storage.repositories.cursor import get_cursor, upsert_cursor
from storage.repositories.lead_state import load_state, save_state
from storage.repositories.messages import log_message
from validators.response_validator import trim_extra_questions, validate

_settings = get_settings()

# Pergunta direta de preço/valor do lead — usada p/ garantir que o handoff
# não engula a pergunta (responde antes de escalar).
_PRICE_Q_RE = re.compile(
    r"\b(quanto|qual\s+(o\s+)?(valor|pre[çc]o)|pre[çc]o|valor|quanto\s+custa|"
    r"quanto\s+(sai|fica|tá|ta))\b",
    re.IGNORECASE,
)
_RENTAL_RE = re.compile(r"\b(alug(?:uel|ar)|loca(?:ção|cao|r)|di[aá]ria|rent[- ]a[- ]car)\b", re.I)
_TEST_DRIVE_RE = re.compile(r"\b(test[- ]?drive|teste[- ]?drive|testar\s+(?:o\s+)?carro|dirigir\s+(?:o\s+)?carro)\b", re.I)


async def _faq_has_answer(query: str) -> bool:
    """Retorna True somente quando o FAQ consegue responder oficialmente."""
    try:
        result = await get_faq().search(query)
        return bool(result.encontrou and result.resposta_bruta)
    except Exception as exc:
        logger.warning(f"[orchestrator] FAQ indisponível no preflight: {exc}")
        return False


async def _preflight_handoff_reason(turno: str, intent) -> str | None:
    """Decide handoffs que não devem passar pelo LLM conversacional."""
    text = (turno or "").strip()
    if intent.wants_human:
        return "Lead solicitou atendimento humano."

    if _RENTAL_RE.search(text) and not await _faq_has_answer(text):
        return "Lead solicitou aluguel de veículo. Assunto fora do FAQ/escopo do agente. Atendimento humano necessário."

    if _TEST_DRIVE_RE.search(text) and not await _faq_has_answer("test drive"):
        return "Lead solicitou test drive, mas o assunto não está explicitamente disponível no FAQ. Atendimento humano necessário."

    if intent.is_operational_question and not await _faq_has_answer(text):
        return "Lead solicitou uma informação que não está disponível no FAQ. Atendimento humano necessário."

    return None

active_tasks: dict[str, asyncio.Task] = {}
first_seen: dict[str, float] = {}


def schedule_processing(contact_id: str, *, contact_meta: dict | None = None) -> None:
    prev = active_tasks.get(contact_id)
    if prev is not None and not prev.done():
        logger.info(f"[orchestrator] cancelando task anterior contact={contact_id}")
        prev.cancel()

    first_seen.setdefault(contact_id, time.time())
    forced = (time.time() - first_seen[contact_id]) > _settings.MAX_RESTART_WINDOW

    task = asyncio.create_task(
        _process_contact(contact_id, forced=forced, contact_meta=contact_meta or {})
    )
    active_tasks[contact_id] = task


async def _process_contact(
    contact_id: str, *, forced: bool = False, contact_meta: dict | None = None
) -> None:
    contact_meta = contact_meta or {}
    try:
        if not forced:
            await asyncio.sleep(_settings.GRACE_SECONDS)

        async with GHLClient() as ghl:
            convs = await ghl.search_conversations(contact_id)
            if not convs:
                logger.warning(f"[orchestrator] sem conversa contact={contact_id}")
                return
            conv = convs[0]
            conversation_id = conv["id"]
            set_turn_context(contact_id, conversation_id)

            msgs = await ghl.get_messages(conversation_id, limit=30)

            async with SessionLocal() as session:
                cursor = await get_cursor(session, contact_id)
                cursor_date = cursor.last_message_date if cursor else ""

                new_inbound = [
                    m for m in msgs
                    if m.get("direction") == "inbound"
                    and (m.get("dateAdded") or "") > cursor_date
                ]
                if not new_inbound:
                    logger.info(f"[orchestrator] nada novo contact={contact_id}")
                    return
                new_inbound.sort(key=lambda m: m.get("dateAdded") or "")

                # Resolve voice notes -> transcrição via Whisper
                await _resolve_voice_notes(new_inbound, msgs)

                # Log inbound (cliente)
                for m in new_inbound:
                    try:
                        await log_message(
                            session,
                            contact_id=contact_id,
                            conversation_id=conversation_id,
                            direction="inbound",
                            body=m.get("body") or "",
                            ghl_message_id=m.get("id"),
                            ghl_date=m.get("dateAdded"),
                        )
                    except Exception as e:
                        logger.warning(f"[orchestrator] log_message inbound falhou: {e}")

                turno = "\n".join(m.get("body", "") for m in new_inbound if m.get("body"))
                logger.info(
                    f"[orchestrator] turno contact={contact_id} "
                    f"msgs={len(new_inbound)} chars={len(turno)} body={turno[:120]!r}"
                )

                # Estado
                state = await load_state(session, contact_id)
                if state is None:
                    state = LeadState(
                        contact_id=contact_id,
                        nome=contact_meta.get("full_name") or contact_meta.get("first_name"),
                        telefone=contact_meta.get("phone"),
                    )

                # === Lead já escalado: consultor humano assumiu, bot não responde mais ===
                # Sem isso o LLM recebe um turno sem pergunta pendente (funil
                # zerado) e improvisa filler genérico (ex.: em inglês). Loga o
                # inbound e sai — sem rodar o agente, sem enviar resposta.
                if state.status == "handed_off":
                    logger.info(
                        f"[orchestrator] lead já handed_off — ignorando novo turno "
                        f"contact={contact_id}"
                    )
                    await upsert_cursor(
                        session,
                        contact_id=contact_id,
                        conversation_id=conversation_id,
                        last_message_id=new_inbound[-1].get("id", ""),
                        last_message_date=new_inbound[-1].get("dateAdded", ""),
                    )
                    await save_state(session, state)
                    return

                # === Turno vazio sem áudio pendente: evento sem conteúdo ===
                # Mensagens tipo reação/story do Instagram (message.type=18,
                # body="") chegam como inbound "novo" e sem isso rodam o LLM
                # à toa (custo) sem nunca ter o que responder. Só avança
                # cursor e sai — espera a próxima msg real do lead.
                if not turno.strip():
                    logger.info(
                        f"[orchestrator] turno vazio (sem áudio pendente) — "
                        f"pulando contact={contact_id}"
                    )
                    await upsert_cursor(
                        session,
                        contact_id=contact_id,
                        conversation_id=conversation_id,
                        last_message_id=new_inbound[-1].get("id", ""),
                        last_message_date=new_inbound[-1].get("dateAdded", ""),
                    )
                    await save_state(session, state)
                    return

                # === Áudio não transcrito: pede reenvio (determinístico) ===
                # Sem isso o LLM recebe turno vazio e alucina "não recebi sua
                # mensagem". Responde pedindo reenvio e não roda o agente.
                if _turno_audio_unresolved(turno):
                    logger.warning(
                        f"[orchestrator] turno só áudio não-resolvido — pede reenvio "
                        f"contact={contact_id}"
                    )
                    await asyncio.shield(
                        _commit_turn(
                            ghl=ghl,
                            session=session,
                            contact_id=contact_id,
                            conversation_id=conversation_id,
                            resposta=_AUDIO_RESEND_MSG,
                            last_msg=new_inbound[-1],
                            state=state,
                            attachments=[],
                        )
                    )
                    return

                # === PRÉ-FILTRO: link de anúncio ML/OLX ===
                # Se a 1ª msg vem com link, extrai veículo do slug e pré-popula
                # `veiculo_interesse` para o extractor não fazer a pergunta redundante.
                if not state.veiculo_interesse:
                    veiculo_link = extrair_veiculo_da_mensagem(turno)
                    if veiculo_link:
                        state.veiculo_interesse = veiculo_link
                        logger.info(
                            f"[orchestrator] veiculo_interesse pré-populado via link: "
                            f"{veiculo_link!r}"
                        )

                # === TRIAGEM precoce: ruído de sistema / oferta externa ===
                # Roda intent_extractor já aqui pra cortar curto. Mantém também
                # a chamada original mais abaixo (extract_intent é leve / mesma resp).
                early_intent = await extract_intent(turno)

                # Ruído de sistema ("Opportunity created", etc) — não responde,
                # só avança cursor e sai. Espera próxima msg real do lead.
                if early_intent.is_noise:
                    logger.info(
                        f"[orchestrator] msg ruído de sistema — pulando turno contact={contact_id}"
                    )
                    await upsert_cursor(
                        session,
                        contact_id=contact_id,
                        conversation_id=conversation_id,
                        last_message_id=new_inbound[-1].get("id", ""),
                        last_message_date=new_inbound[-1].get("dateAdded", ""),
                    )
                    await save_state(session, state)
                    return

                # Pre-response analysis
                analysis = await analyze(turno, state)
                immediate_handoff_reason = await _preflight_handoff_reason(
                    turno, early_intent
                )
                if immediate_handoff_reason:
                    analysis.deve_escalar = True
                    analysis.motivo_escalar = immediate_handoff_reason
                    logger.info(
                        f"[orchestrator] handoff imediato contact={contact_id} "
                        f"motivo={immediate_handoff_reason!r}"
                    )

                # Oferta externa — MOTO está fora de escopo (loja só carro):
                # recusa cordial + encerra.
                if early_intent.is_external_offer and early_intent.is_moto:
                    logger.info(
                        f"[orchestrator] oferta externa MOTO — recusa + encerra contact={contact_id}"
                    )
                    recusa = (
                        "Olá! Agradeço o contato, mas trabalhamos somente com "
                        "carros — motos estão fora do nosso escopo. Qualquer "
                        "coisa, fico à disposição."
                    )
                    analysis.deve_escalar = False
                    await asyncio.shield(
                        _commit_turn(
                            ghl=ghl,
                            session=session,
                            contact_id=contact_id,
                            conversation_id=conversation_id,
                            resposta=recusa,
                            last_msg=new_inbound[-1],
                            state=analysis.state,
                            attachments=[],
                        )
                    )
                    return

                # Oferta externa de CARRO ("apenas vender") — política: tratar
                # como TROCA. Oferece avaliação presencial e entra no funil de
                # troca em vez de descartar o lead.
                if early_intent.is_external_offer:
                    logger.info(
                        f"[orchestrator] oferta externa CARRO — tratando como troca contact={contact_id}"
                    )
                    if analysis.state.intencao not in ("troca", "troco_na_troca"):
                        analysis.state.intencao = "troca"
                    from qualification.flows import (
                        proximo_campo as _prox,
                        qualificacao_completa as _qc,
                    )
                    _completo = _qc(analysis.state)
                    _p = None if _completo else _prox(analysis.state)
                    analysis.qualificado_completo = _completo
                    analysis.deve_escalar = _completo
                    analysis.proximo_campo = _p.campo if _p else None
                    analysis.proxima_pergunta_permitida = _p.pergunta_permitida if _p else None
                    analysis.proximo_campo_eh_sensivel = _p.eh_dado_sensivel if _p else False

                # Histórico recente (últimas 8 msgs em ordem cronológica)
                hist_sorted = sorted(msgs, key=lambda m: m.get("dateAdded") or "")
                historico = hist_sorted[-8:]

                # === FLUXO AMC-AGNO: reusa intent já extraído + resolve veículo + busca fotos ===
                intent = early_intent
                system_injections: list[str] = []
                photos_to_send: list[str] = []

                # "Apenas vender" (carro) → tratado como troca acima. Orienta o
                # agente a oferecer avaliação presencial e seguir o funil.
                if intent.is_external_offer and not intent.is_moto:
                    system_injections.append(
                        "O lead quer VENDER o carro dele pra loja. Política: "
                        "trabalhamos com TROCA — avaliamos o veículo dele "
                        "presencialmente e ele leva um dos nossos no negócio. "
                        "NÃO recuse, NÃO prometa valor de compra/avaliação (é "
                        "sempre presencial). Acolha, explique que fazemos troca, "
                        "e siga a próxima pergunta permitida do funil de troca."
                    )

                # Política de crédito Mercado Pago — injeta orientação real pra
                # evitar que o agente caia em "vou confirmar com consultor".
                if intent.is_mp_credit:
                    system_injections.append(
                        "O lead mencionou crédito aprovado do Mercado Pago. "
                        "Política da loja: aceitamos o crédito do MP como ENTRADA "
                        "ou parte do pagamento. O saldo restante é alinhado "
                        "presencialmente (à vista, financiamento próprio ou troca). "
                        "Responda confirmando que aceitamos e siga a qualificação. "
                        "NÃO escale por isso e NÃO prometa taxa/condições do MP."
                    )

                if intent.is_asking_for_photos:
                    vehicle = await resolve_vehicle_for_photos(
                        vehicle_query=intent.vehicle_query,
                        ultimo_apresentado_id=analysis.state.ultimo_veiculo_apresentado_id,
                        apresentados_ids=analysis.state.veiculos_apresentados_ids,
                        veiculo_interesse_texto=analysis.state.veiculo_interesse,
                    )
                    if vehicle:
                        photos_to_send = await get_vehicle_photo_urls_by_id(
                            vehicle.external_id, limit=5
                        )
                        if photos_to_send:
                            logger.info(
                                f"[orchestrator] SISTEMA preparou {len(photos_to_send)} foto(s) "
                                f"do veículo {vehicle.titulo}"
                            )
                            system_injections.append(
                                f"O SISTEMA já enviou {len(photos_to_send)} foto(s) do "
                                f"{vehicle.titulo} ao lead. Comente brevemente e siga a "
                                f"qualificação. NÃO diga 'vou te mandar' nem 'já te mando' — "
                                f"as fotos JÁ FORAM enviadas. NÃO chame nenhuma tool de envio."
                            )
                            # Atualiza foco
                            analysis.state.ultimo_veiculo_apresentado_id = vehicle.external_id
                            if vehicle.external_id not in analysis.state.veiculos_apresentados_ids:
                                analysis.state.veiculos_apresentados_ids.append(vehicle.external_id)
                        else:
                            system_injections.append(
                                f"O lead pediu fotos do {vehicle.titulo} mas o veículo "
                                f"não tem fotos cadastradas. Explique sem prometer."
                            )
                    else:
                        system_injections.append(
                            "O lead pediu fotos mas não consegui identificar de qual veículo. "
                            "Pergunte de forma curta qual veículo ele quer ver."
                        )

                # Cadência: não empurrar dado sensível quando o lead está
                # explorando (pediu foto/opções). Responde o que ele quer e
                # adia CPF/nascimento até ele topar simular. (Fase 3.1)
                if analysis.proximo_campo_eh_sensivel and (
                    intent.is_asking_for_photos or intent.is_asking_for_vehicle
                ):
                    system_injections.append(
                        "O lead está EXPLORANDO (pediu fotos/opções) e o próximo "
                        "campo do funil é um DADO SENSÍVEL (CPF, nascimento, etc). "
                        "NÃO peça esse dado agora. Responda primeiro o que ele "
                        "pediu e siga leve — só peça dados de simulação quando ele "
                        "demonstrar que quer avançar pro financiamento."
                    )

                # Handoff não pode engolir pergunta direta do lead. Se ele acabou
                # de perguntar preço/veículo/foto, responde ANTES de escalar. (3.2)
                if analysis.deve_escalar and (
                    intent.is_asking_for_vehicle
                    or intent.is_asking_for_photos
                    or _PRICE_Q_RE.search(turno or "")
                ):
                    system_injections.append(
                        "Antes de encerrar/escalar, RESPONDA a pergunta que o lead "
                        "acabou de fazer (se for preço/ano/km/disponibilidade, "
                        "consulte o bloco INVENTÁRIO ATUAL). Só depois envie a "
                        "mensagem de transferência pro consultor."
                    )

                # Agente. Handoffs fora do FAQ não passam pelo LLM: não devem
                # gerar perguntas adicionais nem respostas inventadas.
                last_appointment_result.set(None)
                last_faq_result.set(None)
                if immediate_handoff_reason:
                    run = AgentRun(
                        response_text=(
                            "Vou encaminhar sua solicitação para um consultor "
                            "da Rafael Veículos, que dará continuidade ao atendimento."
                        ),
                        tool_calls=[],
                    )
                else:
                    run = await run_agent(
                        analysis=analysis,
                        turno=turno,
                        historico=historico,
                        system_injections=system_injections,
                    )
                faq_result = last_faq_result.get()
                if faq_result and faq_result.get("precisa_humano"):
                    analysis.deve_escalar = True
                    analysis.motivo_escalar = (
                        "Lead solicitou uma informação que não está disponível no FAQ. "
                        "Atendimento humano necessário."
                    )
                    run = AgentRun(
                        response_text=(
                            "Vou encaminhar sua solicitação para um consultor "
                            "da Rafael Veículos, que dará continuidade ao atendimento."
                        ),
                        tool_calls=[],
                    )
                    logger.info(
                        f"[orchestrator] FAQ sem resposta após tool — handoff contact={contact_id}"
                    )
                tool_names = [tc["name"] for tc in run.tool_calls]

                # Sincroniza appointment_id se agendar_visita foi chamado com sucesso
                appt = last_appointment_result.get()
                if appt and appt.get("ok"):
                    analysis.state.appointment_id = appt.get("appointment_id")
                    analysis.state.appointment_inicio_iso = appt.get("inicio_iso")
                    logger.info(
                        f"[orchestrator] appointment sync contact={contact_id} "
                        f"id={analysis.state.appointment_id}"
                    )
                    # Reavalia: agora qualificação completa → escala
                    from qualification.flows import qualificacao_completa
                    if qualificacao_completa(analysis.state):
                        analysis.deve_escalar = True
                        analysis.qualificado_completo = True
                        analysis.motivo_escalar = "qualificação completa (visita agendada)"

                # 1. Auto-fix: corta perguntas extras antes do validator
                final_text = trim_extra_questions(run.response_text)
                if final_text != run.response_text:
                    logger.info(
                        f"[orchestrator] trim_extra_questions aplicado "
                        f"({len(run.response_text)}→{len(final_text)} chars)"
                    )

                # 2. Validator (até 2 reprompts corretivos; auto-fix cobre '2 perguntas')
                v = validate(
                    response_text=final_text,
                    tool_calls_made=tool_names,
                    nao_repetir=analysis.nao_repetir,
                )
                for _attempt in range(2):
                    if v.ok:
                        break
                    logger.warning(
                        f"[orchestrator] validator bloqueou (tentativa {_attempt + 1}) "
                        f"motivos={v.motivos}"
                    )
                    fix_run = await _reprompt_fix(analysis, turno, historico, final_text, v.motivos)
                    final_text = trim_extra_questions(fix_run.response_text)
                    tool_names.extend(tc["name"] for tc in fix_run.tool_calls)
                    v = validate(
                        response_text=final_text,
                        tool_calls_made=tool_names,
                        nao_repetir=analysis.nao_repetir,
                    )
                if not v.ok:
                    # Violação factual (preço/ano/km sem tool) é a pior: NÃO enviar
                    # dado inventado. Substitui por fallback seguro que pede o modelo.
                    if any("consultar_estoque" in m for m in v.motivos):
                        logger.error(
                            f"[orchestrator] specs sem tool após retries — fallback seguro. "
                            f"motivos={v.motivos}"
                        )
                        final_text = (
                            "Deixa eu confirmar essa informação no nosso estoque pra não "
                            "te passar nada errado. Qual modelo você quer que eu verifique?"
                        )
                    else:
                        logger.error(
                            f"[orchestrator] validator falhou após retries, enviando mesmo assim. "
                            f"motivos={v.motivos}"
                        )

                # Atualiza histórico de perguntas feitas pelo bot (heurística simples)
                if "?" in final_text and analysis.proximo_campo:
                    if analysis.proxima_pergunta_permitida and \
                       analysis.proxima_pergunta_permitida not in analysis.state.perguntas_feitas:
                        analysis.state.perguntas_feitas.append(analysis.proxima_pergunta_permitida)
                    # Anti-loop: registra o CAMPO no rolling window (permite
                    # repetição p/ contar). Janela últimas 12 entradas.
                    analysis.state.campos_perguntados = (
                        analysis.state.campos_perguntados + [analysis.proximo_campo]
                    )[-12:]

                # Ciclo de vida — timestamps (Fase 2)
                _ts = now_iso()
                if not analysis.state.started_at:
                    analysis.state.started_at = _ts
                    await emit_event(CONVERSATION_STARTED, contact_id=contact_id,
                                     conversation_id=conversation_id, origem="inbound")
                analysis.state.last_activity_at = _ts

                # Agendamento criado neste turno?
                if analysis.state.appointment_id and "agendar_visita" in [
                    tc.get("name") for tc in (run.tool_calls or [])
                ]:
                    await emit_event(APPOINTMENT_CREATED, contact_id=contact_id,
                                     conversation_id=conversation_id,
                                     appointment_id=analysis.state.appointment_id,
                                     slot_iso=analysis.state.appointment_inicio_iso)

                # Handoff (se decidido)
                handoff_extra_msg = ""
                if analysis.deve_escalar:
                    nota = montar_nota_resumo(
                        nome=analysis.state.nome,
                        telefone=analysis.state.telefone,
                        veiculo_interesse=analysis.state.veiculo_interesse,
                        intencao=analysis.state.intencao,
                        dados_extras=_dados_extras(analysis.state),
                        preferencia=analysis.state.preferencia_atendimento,
                        agendamento=_fmt_agendamento(analysis.state),
                        motivo=analysis.motivo_escalar or "qualificação concluída",
                        ultima_mensagem=turno,
                        prioridade_alta=(analysis.state.intencao == "troco_na_troca"),
                    )
                    try:
                        result = await escalar_para_vendedor(
                            contact_id=contact_id,
                            contact_name=analysis.state.nome,
                            motivo=analysis.motivo_escalar or "qualificação concluída",
                            intencao=analysis.state.intencao,
                            nota_resumo=nota,
                            prioridade_alta=(analysis.state.intencao == "troco_na_troca"),
                        )
                        analysis.state.handoff_done = True
                        analysis.state.handoff_motivo = analysis.motivo_escalar
                        analysis.state.status = "handed_off"
                        analysis.state.closed_at = now_iso()
                        # Persistir opportunityId localmente (Fase 2 — antes era descartado)
                        if result.opportunity_id:
                            analysis.state.opportunity_id = result.opportunity_id
                            analysis.state.opportunity_stage = result.opportunity_stage
                            await upsert_opp_tracking(
                                session,
                                opportunity_id=result.opportunity_id,
                                contact_id=contact_id,
                                pipeline_id=_settings.PIPELINE_ID_VENDAS,
                                stage_id=result.opportunity_stage,
                                status="open",
                            )
                            await emit_event(OPPORTUNITY_CREATED, contact_id=contact_id,
                                             conversation_id=conversation_id,
                                             opportunity_id=result.opportunity_id,
                                             pipeline_id=_settings.PIPELINE_ID_VENDAS,
                                             stage_id=result.opportunity_stage)
                        await emit_event(HANDOFF_CREATED, contact_id=contact_id,
                                         conversation_id=conversation_id,
                                         reason=analysis.state.handoff_motivo or "qualificação concluída",
                                         opportunity_id=result.opportunity_id,
                                         tags=result.tags_applied)
                    except Exception as e:
                        logger.error(f"[orchestrator] handoff falhou: {e}")

                # Commit não-cancelável
                await asyncio.shield(
                    _commit_turn(
                        ghl=ghl,
                        session=session,
                        contact_id=contact_id,
                        conversation_id=conversation_id,
                        resposta=final_text + handoff_extra_msg,
                        last_msg=new_inbound[-1],
                        state=analysis.state,
                        attachments=photos_to_send,
                    )
                )

        first_seen.pop(contact_id, None)

    except asyncio.CancelledError:
        logger.info(f"[orchestrator] cancelada contact={contact_id} (novo webhook)")
        raise
    except GHLClientError as e:
        logger.error(f"[orchestrator] GHL erro contact={contact_id} status={e.status} payload={e.payload}")
    except Exception as e:
        logger.exception(f"[orchestrator] erro inesperado contact={contact_id}: {e}")


async def _reprompt_fix(analysis, turno, historico, prev_text, motivos):
    """Pede ao agente uma nova versão que respeite os motivos do validator."""
    from agent.breno_agent import run_agent

    # Hack simples: anexa contexto extra ao turno
    instr = (
        f"{turno}\n\n"
        f"[CORREÇÃO OBRIGATÓRIA] Sua resposta anterior foi bloqueada por: "
        f"{'; '.join(motivos)}. Refaça respeitando todas as regras."
    )
    return await run_agent(analysis=analysis, turno=instr, historico=historico)


BLOCK_DELAY_SECONDS = 1.2
PHOTO_DELIVERY_SECONDS = 1.5   # delay extra por foto antes do próximo bloco de texto
PHOTO_BUFFER_SECONDS = 1.5     # buffer fixo adicional após entrega das fotos

# Regex de limpeza pós-LLM (anti-markdown que o WhatsApp não renderiza)
_RE_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_RE_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_RE_BARE_URL_IMAGE = re.compile(r"https?://\S+\.(?:jpg|jpeg|png|webp|gif)\S*", re.IGNORECASE)
_RE_LIST_BULLET_WITH_IMG = re.compile(r"^\s*[\d]+[\.\)]\s*(?:[⁠·\s]*)?\s*$", re.MULTILINE)
_RE_MULTI_BLANK = re.compile(r"\n{3,}")


def _sanitize_text(text: str) -> str:
    """Remove markdown de imagem/links/URLs cruas de imagem. Mantém o restante."""
    if not text:
        return text
    out = _RE_MD_IMAGE.sub("", text)
    out = _RE_MD_LINK.sub(r"\1", out)
    out = _RE_BARE_URL_IMAGE.sub("", out)
    out = _RE_LIST_BULLET_WITH_IMG.sub("", out)
    # **negrito** -> *negrito* (WhatsApp)
    out = out.replace("**", "*")
    # Limpa quebras múltiplas
    out = _RE_MULTI_BLANK.sub("\n\n", out)
    return out.strip()


async def _commit_turn(
    *, ghl, session, contact_id, conversation_id, resposta, last_msg, state, attachments
) -> None:
    """Envio amc-agno style: foto sozinha primeiro (msg vazia + attachments),
    depois blocos de texto em sequência com delay.

    IMPORTANTE: o WhatsApp Gateway custom só aceita URLs internas — fazemos
    upload prévio das URLs externas (autocerto.com) para obter URLs hospedadas
    no ZOI/GHL antes de mandar como attachments.
    """
    cleaned = _sanitize_text(resposta)

    text_blocks = [b.strip() for b in cleaned.split("|||") if b.strip()]
    if not text_blocks:
        text_blocks = [cleaned or "(sem resposta)"]

    # Upload prévio das fotos externas → URLs internas ZOI
    internal_attachments: list[str] = []
    if attachments:
        internal_attachments = await ghl.upload_attachment_urls(
            conversation_id=conversation_id,
            external_urls=attachments[:5],
        )
        if not internal_attachments:
            logger.warning(
                "[orchestrator] upload de fotos falhou — enviando texto sem anexo"
            )

    # Sequência: [foto?] → [texto1] → [texto2?] ...
    # Garantia de ordem: cada foto leva ~1.5s pra chegar no WhatsApp. Se mandarmos
    # texto cedo demais, ele aparece NO MEIO das fotos. Usamos delay proporcional.
    sequence: list[dict] = []
    if internal_attachments:
        sequence.append({"text": "", "attachments": internal_attachments})
    for tb in text_blocks:
        sequence.append({"text": tb, "attachments": None})

    for i, item in enumerate(sequence):
        if i > 0:
            # Bloco anterior era foto? espera tempo proporcional ao nº de fotos
            prev = sequence[i - 1]
            prev_attachments = prev.get("attachments") or []
            if prev_attachments:
                wait = PHOTO_BUFFER_SECONDS + len(prev_attachments) * PHOTO_DELIVERY_SECONDS
                logger.info(
                    f"[orchestrator] aguardando {wait:.1f}s p/ entrega de "
                    f"{len(prev_attachments)} foto(s) antes do texto"
                )
                await asyncio.sleep(wait)
            else:
                await asyncio.sleep(BLOCK_DELAY_SECONDS)

        logger.info(
            f"[orchestrator] enviando bloco {i+1}/{len(sequence)} "
            f"chars={len(item['text'])} anexos={len(item['attachments'] or [])}"
        )
        await ghl.send_message(
            contact_id=contact_id,
            message=item["text"],
            attachments=item["attachments"],
        )
        try:
            await log_message(
                session,
                contact_id=contact_id,
                conversation_id=conversation_id,
                direction="outbound",
                body=item["text"] or "",
                attachments=item["attachments"],
            )
        except Exception as e:
            logger.warning(f"[orchestrator] log_message outbound falhou: {e}")

    await upsert_cursor(
        session,
        contact_id=contact_id,
        conversation_id=conversation_id,
        last_message_id=last_msg.get("id", ""),
        last_message_date=last_msg.get("dateAdded", ""),
    )
    await save_state(session, state)
    logger.info(
        f"[orchestrator] turno commitado contact={contact_id} "
        f"blocks={len(sequence)} fotos={len(internal_attachments)} "
        f"last_date={last_msg.get('dateAdded')}"
    )


_AUDIO_URL_UNAVAILABLE = "[Áudio recebido — URL indisponível]"
# Marcadores que indicam áudio recebido mas NÃO transcrito. Se o turno inteiro
# for só isso, não deixamos o LLM alucinar ("não recebi sua mensagem") — pedimos
# reenvio de forma determinística.
_AUDIO_UNRESOLVED_MARKERS = {
    "[Áudio recebido — transcrição indisponível]",
    _AUDIO_URL_UNAVAILABLE,
}
_AUDIO_RESEND_MSG = (
    "Recebi seu áudio, mas não consegui ouvir direito por aqui. 🙏 "
    "Pode reenviar ou me mandar por texto?"
)


def _turno_audio_unresolved(turno: str) -> bool:
    """True se o turno é composto SOMENTE por marcadores de áudio não-transcrito."""
    lines = [ln.strip() for ln in (turno or "").split("\n") if ln.strip()]
    return bool(lines) and all(ln in _AUDIO_UNRESOLVED_MARKERS for ln in lines)


async def _resolve_voice_notes(new_inbound: list[dict], all_msgs: list[dict]) -> None:
    """Substitui body de mensagens de voice note pela transcrição (in-place)."""
    for m in new_inbound:
        body = (m.get("body") or "").strip()

        # Caso 1: marcador padrão "> voice note <"
        if is_voice_note(body):
            audio_url = _audio_url_from_message(m) or _audio_url_from_messages(all_msgs)
            if audio_url:
                logger.info(f"[orchestrator] voice note detectada — transcrevendo {audio_url[:80]}")
                m["body"] = await transcrever_audio(audio_url)
            else:
                logger.warning("[orchestrator] voice note sem URL de áudio disponível")
                m["body"] = "[Áudio recebido — URL indisponível]"
            continue

        # Caso 2: msg sem body mas com attachment de áudio
        if not body:
            audio_url = _audio_url_from_message(m)
            if audio_url:
                logger.info(f"[orchestrator] msg só com áudio — transcrevendo {audio_url[:80]}")
                m["body"] = await transcrever_audio(audio_url)
            elif _audio_url_from_messages(all_msgs):
                # Áudio existe na conversa mas URL não veio nesta msg — marca como
                # não resolvido (evita turno vazio → alucinação do LLM).
                logger.warning("[orchestrator] msg de áudio sem URL — marcando não resolvido")
                m["body"] = _AUDIO_URL_UNAVAILABLE


def _audio_url_from_message(msg: dict) -> str | None:
    for att in msg.get("attachments") or []:
        url = att if isinstance(att, str) else att.get("url", "")
        if url and any(url.lower().endswith(ext) for ext in AUDIO_EXTENSIONS):
            return url
    return None


def _audio_url_from_messages(msgs: list[dict]) -> str | None:
    for m in reversed(msgs):
        if m.get("direction") != "inbound":
            continue
        url = _audio_url_from_message(m)
        if url:
            return url
    return None


def _dados_extras(state) -> dict:
    d = {}
    if state.troca_modelo:
        d["Troca - modelo"] = state.troca_modelo
    if state.troca_ano:
        d["Troca - ano"] = state.troca_ano
    if state.troca_km:
        d["Troca - km"] = f"{state.troca_km:,} km".replace(",", ".")
    if state.troca_status:
        d["Troca - status"] = state.troca_status
    if state.metodo_negociacao:
        d["Método"] = state.metodo_negociacao
    if state.fin_entrada:
        d["Entrada"] = f"R$ {state.fin_entrada:,.0f}".replace(",", ".")
    if state.fin_parcela_pretendida:
        d["Parcela pretendida"] = f"R$ {state.fin_parcela_pretendida:,.0f}".replace(",", ".")
    if state.consorcio_contemplado is not None:
        d["Consórcio contemplado"] = "sim" if state.consorcio_contemplado else "não"
    if state.motivacao:
        d["Motivação"] = state.motivacao
    return d


def _fmt_agendamento(state) -> str | None:
    if state.visita_dia or state.visita_horario:
        return f"{state.visita_dia or '-'} às {state.visita_horario or '-'}"
    return None
