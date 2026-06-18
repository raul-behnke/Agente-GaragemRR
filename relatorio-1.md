# RELATÓRIO TÉCNICO — AGENTE GARAGEMRR / RAFAEL VEÍCULOS

> Análise para integração ao Dashboard Centralizado de Performance de Agentes (ZOI)
> Data: 2026-06-17 · Base: código-fonte em `/opt/rafael-veiculos/current` (sincronizado da VPS)

---

# 1. IDENTIFICAÇÃO DO PROJETO

| Campo | Valor |
|---|---|
| **Nome do Projeto** | agente-garagemrr (interno) / "Breno" (nome do agente) |
| **Cliente** | Rafael Veículos (Paraguaçu - MG) |
| **Versão** | NÃO IDENTIFICADO (sem versão em pyproject.toml; sem git/tag na VPS) |
| **Ambiente** | Produção — VPS2 `147.79.87.179`, domínio `rafael-veiculos.appzoi.com.br` |
| **Repositório** | NÃO IDENTIFICADO (sem git na VPS — deploy por cópia direta `/opt/rafael-veiculos`) |
| **Responsável Técnico** | NÃO IDENTIFICADO (no código). Operacional: usuário `rafaelagent` na VPS |

**Resumo Executivo:**
Agente conversacional de **qualificação de leads** para concessionária de veículos, operando via **WhatsApp** através do CRM **GoHighLevel (GHL)**. Recebe mensagens por webhook, classifica intenção (compra/troca/financiamento/cartão/consórcio/troco-na-troca), coleta campos de qualificação em sequência, responde com auxílio de ferramentas (estoque, FAQ, agenda) e, ao concluir, faz **handoff** para vendedor humano via tags + nota + oportunidade no GHL. Backend FastAPI + Agno + OpenAI gpt-4o-mini, persistência SQLite. **Não há instrumentação de tokens nem custos** — principal lacuna para o dashboard.

---

# 2. STACK TECNOLÓGICA

| Camada | Tecnologia |
|---|---|
| **Backend** | FastAPI >=0.115 + Uvicorn (ASGI), Python 3.12 |
| **Frontend** | NÃO IDENTIFICADO (sem UI; só endpoints admin JSON/texto) |
| **Banco de Dados** | SQLite (async via `aiosqlite`) — 2 bancos: `data/agent.db` (negócio) + `data/agno_sessions.db` (sessões do agente) |
| **ORM** | SQLAlchemy 2.0+ (declarativo) |
| **Framework de IA** | Agno (Python) — `agno.agent.Agent` + `agno.models.openai.OpenAIChat` |
| **LLM Provider** | OpenAI (SDK `openai` >=1.50) |
| **Modelos Utilizados** | `gpt-4o-mini` (default, `app/config.py:43`, env `OPENAI_MODEL`); **Whisper** p/ transcrição de áudio (`/v1/audio/transcriptions`) |
| **Serviços Externos** | GoHighLevel (CRM/WhatsApp Gateway), OpenAI, AutoCerto (fonte de estoque via Custom Value GHL), ngrok (túnel opcional) |
| **Infraestrutura** | Nginx (reverse proxy 443 ssl + 80) → uvicorn `127.0.0.1:8323` |
| **Hospedagem** | VPS2 Hostinger-like `147.79.87.179`, deploy estilo `current/`+`shared/` (cópia direta, sem git) |
| **Filas** | NÃO IDENTIFICADO — processamento async via `asyncio` tasks (`schedule_processing`), sem broker (Redis/Celery) |
| **Cache** | In-memory: dedup de webhook por hash (TTL 8s, `main.py`); cache de estoque em `inventory_service`. Sem Redis |
| **Storage** | Filesystem `data/` (SQLite + logs + `webhook_dumps/` JSON) |

---

# 3. ARQUITETURA GERAL

**Fluxo completo de atendimento:**

1. **Entrada** — GHL dispara `POST /webhook/inbound` (`app/main.py:92`). Valida `location_id`/`contact_id`/body, dedup 8s, grava `WebhookEvent` + dump JSON em `data/webhook_dumps/`, agenda processamento async.
2. **Processamento** — `app/orchestrator.py:_process_contact` (linha 56): grace 2s, busca conversa+30 msgs no GHL, cursor de últimas processadas, transcreve áudios (Whisper), extrai intenção (`intent_extractor`), análise pré-resposta com extração de campos (`pre_response_analysis` → `extractor`), atualiza `LeadState`.
3. **Agente** — `agent/breno_agent.py:run_agent` roda Agno Agent (gpt-4o-mini) com tools: `consultar_estoque`, `consultar_faq`, `buscar_horarios_livres`, `agendar_visita`.
4. **Validação** — `validators/response_validator.py`: máx 1 pergunta, sem dado de estoque sem tool, sem repetição; reprompt se inválido.
5. **Resposta** — `_commit_turn`: sanitiza, divide em blocos `|||`, sobe fotos ao GHL, envia via `POST /conversations/messages` com delays.
6. **Persistência** — grava `MessageLog` (in/out), `ConversationCursor`, `LeadStateRow` (JSON). Sessão do agente em `agno_sessions.db`.
7. **CRM/Handoff** — ao qualificar: `handoff_service` aplica tags, cria nota-resumo, upsert de oportunidade no pipeline.

**Diagrama textual:**

```
WhatsApp (cliente)
   ↓
GoHighLevel CRM  ──(webhook)──►  FastAPI  /webhook/inbound
                                    ↓
                          Orchestrator (async)
                          ├─ Whisper (transcrição áudio)
                          ├─ Intent Extractor (OpenAI)
                          ├─ Field Extractor (OpenAI)
                          ↓
                    Agno Agent (gpt-4o-mini)
                    └─ tools: estoque · faq · horários · agendar
                                    ↓
                          Response Validator
                                    ↓
        ┌───────────── Persistência (SQLite) ─────────────┐
        │ message_log · conversation_cursor · lead_state   │
        │ webhook_events · agno_sessions.db                │
        └──────────────────────────────────────────────────┘
                                    ↓
                    GHL: send message  +  (handoff)
                    tags · nota · oportunidade · agendamento
                                    ↓
                            Vendedor humano
```

---

# 4. BANCO DE DADOS

| Campo | Valor |
|---|---|
| **Tipo** | SQLite (async, `sqlite+aiosqlite`) |
| **Host** | Arquivo local na VPS — `data/agent.db` + `data/agno_sessions.db` (em `/opt/rafael-veiculos/current/data/`) |
| **Qtd de tabelas** | **6** (4 de negócio em `agent.db` + 2 do Agno em `agno_sessions.db`) |

Schema criado em runtime por `Base.metadata.create_all()` (`storage/db.py`). **Sem Alembic, sem .sql, sem migrations.**

### Tabelas

**1. `conversation_cursor`** (`storage/models.py:12`)
- Finalidade: rastrear última mensagem processada por contato (evita reprocesso)
- Campos: `contact_id` (PK), `conversation_id`, `last_message_id`, `last_message_date`, `updated_at`
- Relacionamento: 1:1 por contato

**2. `lead_state`** (`storage/models.py:26`)
- Finalidade: estado de qualificação do lead (JSON serializado do `LeadState`)
- Campos: `contact_id` (PK), `state_json` (Text), `updated_at`
- `state_json` contém 30+ campos: nome, telefone, veiculo_interesse, intencao, metodo_negociacao, troca_*, fin_* (CPF, CNH, nascimento, mãe etc. — **dados sensíveis, sem criptografia**), consorcio_contemplado, visita_*, appointment_id, handoff_done, handoff_motivo, perguntas_feitas
- Relacionamento: 1:1 por contato

**3. `webhook_events`** (`storage/models.py:38`)
- Finalidade: auditoria de todos webhooks recebidos
- Campos: `id` (PK), `received_at` (idx), `contact_id` (idx), `workflow_id`, `message_body`, `payload_json`, `action` (accepted/cancelled_previous/ignored)

**4. `message_log`** (`storage/models.py:52`)
- Finalidade: transcrição completa (cliente + agente)
- Campos: `id` (PK), `created_at` (idx), `contact_id` (idx), `conversation_id` (idx), `direction` (inbound/outbound), `body`, `attachments_json`, `ghl_message_id`, `ghl_date`
- Índice composto `(contact_id, created_at)`

**5. `agno_sessions`** (`agno_sessions.db`, gerida pelo Agno)
- Finalidade: histórico/estado das runs do agente
- Campos: `session_id` (PK = contact_id), `user_id` (= contact_id), `session_data`, `agent_data`, `runs` (JSON), `summary`, `created_at`, `updated_at`

**6. `agno_schema_versions`** — metadados de versionamento do Agno.

### Mapa de armazenamento por tema

| Tema | Onde |
|---|---|
| **Conversas** | `conversation_cursor` + `agno_sessions` |
| **Mensagens** | `message_log` (in/out) |
| **Leads** | `lead_state` (state_json) |
| **Contatos** | `contact_id` em todas tabelas; dados completos só no GHL |
| **Atendimentos** | implícito via `message_log` + `lead_state` (sem entidade própria) |
| **Agendamentos** | `appointment_id`/`appointment_inicio_iso` dentro de `lead_state`; oficial no GHL |
| **Logs** | `webhook_events` (DB) + `data/logs/app.log` (loguru) |
| **Tokens** | **NÃO IDENTIFICADO** — não armazenado |
| **Custos** | **NÃO IDENTIFICADO** — não armazenado nem calculado |

---

# 5. CONVERSAS E ATENDIMENTOS

**Como uma conversa é criada:** chegada de webhook inbound (`main.py:92`) ou saudação proativa (`/webhook/saudacao`, `main.py:166`). Primeiro contato cria `LeadState` e `ConversationCursor`.

**Como uma conversa é encerrada:** **NÃO IDENTIFICADO explicitamente.** Não existe status "closed/finished/abandoned" nem timestamp de fim. Encerramento é **implícito**: `handoff_done=true` (passou ao vendedor) ou lead para de responder (sem timeout/job de expiração).

**Campos utilizados:**

| Campo | Existe? | Onde |
|---|---|---|
| `conversationId` | SIM | `conversation_cursor.conversation_id`, `message_log.conversation_id` (vem do GHL) |
| `contactId` | SIM | PK em todas tabelas |
| `locationId` | SIM | env `LOCATION_ID`; validado no webhook; usado no upsert de oportunidade |
| `opportunityId` | PARCIAL | criado no GHL via upsert, retornado em `HandoffResult`, **mas NÃO persistido localmente** |

**Critérios por situação:**

| Situação | Como identificar |
|---|---|
| **Atendimento iniciado** | `WebhookEvent` com `action="accepted"` + criação de `LeadState`/cursor. Log `[webhook] inbound` |
| **Atendimento concluído** | `qualificacao_completa()==true` (`flows.py`) → `proximo_campo()==None`; sinalizado por `handoff_done=true` |
| **Handoff** | `lead_state.handoff_done=true` + `handoff_motivo`; tags `aguardando-vendedor`; nota + oportunidade no GHL. Logs `[handoff]` |
| **Agendamento** | `lead_state.appointment_id` preenchido (tool `agendar_visita`). Log `[orchestrator] appointment sync` |
| **Follow-up** | **NÃO IDENTIFICADO** — sem entidade, status ou job de follow-up no código |
| **Encerramento** | **NÃO IDENTIFICADO** — sem marca explícita (ver acima) |

---

# 6. INTEGRAÇÃO COM GHL / CRM

| Campo | Valor |
|---|---|
| **Integração** | GoHighLevel REST API (`services.leadconnectorhq.com`), centralizada em `services/ghl_client.py` |
| **OAuth ou API Key** | **API Key** — Private Integration Token (Bearer). Env `PIT_TOKEN`. Header `Authorization: Bearer`, `Version: 2021-04-15`. **Sem OAuth/refresh** |

**Endpoints utilizados (14):**

| Endpoint | Método | Categoria |
|---|---|---|
| `/conversations/search` | GET | Conversas |
| `/conversations/{id}/messages` | GET | Conversas |
| `/conversations/messages` | POST | Conversas (envio) |
| `/conversations/messages/upload` | POST | Conversas (anexos) |
| `/contacts/{id}` | GET | Contatos |
| `/contacts/{id}/tags` | POST | Contatos/Tags |
| `/contacts/{id}/notes` | POST | Contatos (nota) |
| `/locations/{loc}/customValues/{cv}` | GET | Custom Fields (estoque/FAQ) |
| `/opportunities/search` | GET | Oportunidades |
| `/opportunities/upsert` | POST | Oportunidades |
| `/opportunities/{id}` | PUT | Oportunidades |
| `/locations/{loc}/tags` | GET | Tags |
| `/locations/{loc}/tags` | POST | Tags |
| `/calendars/{id}/free-slots` | GET | Calendários |
| `/calendars/events/appointments` | POST | Calendários |

**Cobertura por categoria:**

| Categoria | Chama? |
|---|---|
| Contatos | SIM |
| Conversas | SIM |
| Oportunidades | SIM |
| Calendários | SIM |
| Pipelines | SIM (via env `PIPELINE_ID_VENDAS` + stages no upsert) |
| Custom Fields | SIM (Custom Values: estoque `CV_ESTOQUE_ID`, FAQ `CV_FAQ_ID`) |
| Tags | SIM |

**Dados enviados/recebidos (principais):**
- **Enviado** — mensagens (`type, contactId, message, attachments`), tags, nota-resumo, upsert oportunidade (`pipelineId, pipelineStageId, status, contactId, name, assignedTo`), agendamento (`calendarId, contactId, startTime, endTime, address, assignedUserId`).
- **Recebido** — histórico de mensagens, slots livres do calendário, IDs de oportunidade/nota/tag, custom values (lista de veículos AutoCerto, FAQ).

---

# 7. TOKENS E CUSTOS OPENAI

**Os tokens são armazenados?** → **NÃO**

Chamadas OpenAI em 4 pontos:
- `qualification/extractor.py:161` — extração de campos (JSON mode)
- `qualification/intent_extractor.py:98` — classificação de intenção (JSON mode)
- `agent/breno_agent.py:44` — agente principal (via Agno)
- `services/transcription.py:93` — Whisper

Em **todos**, só o conteúdo é lido (`resp.choices[0].message.content` / `text`). O objeto `resp.usage` (prompt_tokens/completion_tokens/total_tokens) é **ignorado**. O Agno não expõe métricas de token nesta integração.

| Item | Valor |
|---|---|
| Onde armazenado | NÃO IDENTIFICADO |
| Tabela | NÃO IDENTIFICADO |
| Campos | NÃO IDENTIFICADO |
| `input_tokens` | NÃO IDENTIFICADO (não capturado) |
| `output_tokens` | NÃO IDENTIFICADO (não capturado) |
| `total_tokens` | NÃO IDENTIFICADO (não capturado) |
| Modelo utilizado | `gpt-4o-mini` (`config.py:43`) + Whisper |
| Preço configurado | NÃO IDENTIFICADO (sem tabela de preços) |

**Cálculo de custo:** NÃO EXISTE.

**Fórmula encontrada:** NÃO IDENTIFICADO. Não há `(input_tokens × preço_input) + (output_tokens × preço_output)` no código. Ocorrências de "price/preço/cost" referem-se a **preço de veículos**, não a custo de LLM.

> Consequência: custo OpenAI hoje só estimável **de fora** (ex.: painel de billing OpenAI) — não atribuível por conversa/contato sem instrumentação.

---

# 8. LOGS E TELEMETRIA

| Item | Valor |
|---|---|
| **Sistema de logs** | `loguru` (`app/logging_setup.py`) |
| **Arquivos** | `data/logs/app.log` (DEBUG, rotação 10MB, retenção 5) + stdout (INFO) |
| **Formato** | Texto plano (**não JSON**): `{time} | {level} | {name}:{function}:{line} | {message}` |
| **Tabelas** | `webhook_events` (auditoria), `message_log` (histórico) |
| **Ferramentas externas** | NÃO IDENTIFICADO (sem Sentry/Datadog/OTel/Langfuse/Helicone) |

| Histórico | Existe? | Localização / Estrutura / Campos |
|---|---|---|
| **Mensagens** | SIM | `message_log` (DB) — direction, body, attachments, ghl_message_id, ghl_date, timestamps. Endpoints admin `/admin/conversations/{id}` e `/transcript` |
| **Execução** | PARCIAL | Logs loguru com prefixos `[webhook] [orchestrator] [intent] [pre_analysis] [agent] [handoff]` (texto, não estruturado). `agno_sessions.runs` guarda runs do agente |
| **Erros** | PARCIAL | loguru (stack em app.log); **sem agregador**, sem tabela de erros |
| **Chamadas OpenAI** | NÃO | Sem log de request/response, sem tokens, sem latência por chamada. Apenas linhas INFO derivadas (`[intent]`, `[agent]` com nº de chars/tools) |

**Prefixos de log p/ grep:** `[webhook] [saudacao] [orchestrator] [intent] [pre_analysis] [agent] [handoff] [startup] [shutdown]`

---

# 9. MÉTRICAS POSSÍVEIS (sem alterar código)

## Operacionais

| Métrica | Disponível | Fonte | Confiabilidade |
|---|---|---|---|
| Conversas iniciadas | SIM | `webhook_events` (action=accepted) / `lead_state` count | Alta |
| Conversas concluídas | SIM | `lead_state.handoff_done=true` | Média (handoff ≈ conclusão; sem status próprio) |
| Handoffs | SIM | `lead_state.handoff_done` + logs `[handoff]` / tags GHL | Alta |
| Follow-ups | NÃO | inexistente no código | — |
| Agendamentos | SIM | `lead_state.appointment_id` / `message_log` / GHL calendar | Alta |
| Abandono | PARCIAL | inferível: `lead_state` sem handoff + sem msg recente (`conversation_cursor.last_message_date`) — exige heurística/timeout externo | Baixa |

## Financeiras

| Métrica | Disponível | Fonte | Confiabilidade |
|---|---|---|---|
| Tokens | NÃO | não capturado | — |
| Custos OpenAI | NÃO | não calculado (só billing externo OpenAI) | — |
| Custo por conversa | NÃO | sem tokens por conversa | — |
| Custo por mensagem | NÃO | sem tokens por mensagem | — |

## Comerciais

| Métrica | Disponível | Fonte | Confiabilidade |
|---|---|---|---|
| Oportunidades criadas | SIM | GHL `/opportunities` (upsert no handoff) — **só no GHL, não local** | Média (consultar API GHL) |
| Oportunidades atualizadas | SIM | GHL `/opportunities/{id}` PUT | Média |
| Vendas atribuíveis à IA | PARCIAL | GHL pipeline stage `VENDA_CONCLUIDA` + tag `agent-ia` → cruzamento manual no GHL | Baixa |

---

# 10. GAPS PARA O DASHBOARD DE PERFORMANCE

| GAP | Impacto | Criticidade |
|---|---|---|
| **Tokens não armazenados** | Impossível medir consumo por conversa/contato/modelo | **Alta** |
| **Custos não calculados** | Sem custo por conversa/mensagem/lead; sem ROI | **Alta** |
| **Sem logs estruturados (JSON)** | Telemetria depende de parse de texto loguru; frágil p/ ingestão | **Alta** |
| **Sem status de conversa / encerramento** | "Concluída/abandonada" só por heurística; métrica de abandono fraca | Média |
| **Sem histórico de follow-up** | Métrica de follow-up impossível | Média |
| **opportunityId não persistido localmente** | Métricas comerciais exigem chamada à API GHL (latência/limites) | Média |
| **Sem telemetria de latência/erros OpenAI** | Sem SLA, sem taxa de falha/reprompt agregada | Média |
| **Banco SQLite local na VPS** | Sem acesso remoto/centralizado; dashboard precisa exportar/replicar | Média |
| **Dados sensíveis (CPF/CNH) em texto plano** | Risco LGPD ao expor `lead_state` no dashboard | **Alta** (compliance) |
| **Sem versão/git** | Rastreabilidade de release nula | Baixa |

---

# 11. RECOMENDAÇÕES DE INSTRUMENTAÇÃO

Eventos a emitir (estruturados, JSON, com `contact_id`, `conversation_id`, `timestamp`):

| Evento | Motivo | Dados necessários | Complexidade |
|---|---|---|---|
| `AGENT_STARTED` | marcar início de turno/atendimento | contact_id, conversation_id, ts | Baixa |
| `MESSAGE_RECEIVED` | volume inbound, tempo de resposta | message_id, body_len, has_audio | Baixa (já há `message_log`) |
| `MESSAGE_SENT` | volume outbound, blocos, fotos | blocks, attachments, ts | Baixa |
| `LLM_CALL` | **custo/tokens/latência** por chamada | model, input_tokens, output_tokens, total_tokens, latency_ms, call_type (intent/extract/agent/whisper) | **Média** (ler `resp.usage` nos 4 pontos + tabela `llm_usage`) |
| `INTENT_CLASSIFIED` | funil por intenção | intencao, flags | Baixa |
| `HANDOFF_CREATED` | conversão p/ humano | motivo, tags, opportunity_id | Baixa |
| `APPOINTMENT_CREATED` | agendamentos | appointment_id, inicio_iso | Baixa |
| `FOLLOWUP_STARTED` / `FOLLOWUP_FINISHED` | medir follow-up (hoje inexistente) | trigger, resultado | Alta (feature nova) |
| `CONVERSATION_CLOSED` | encerramento explícito + abandono | motivo (handoff/timeout/inativo), duração | Média (precisa status + job de timeout) |

**Prioridade nº1:** capturar `resp.usage` nas 4 chamadas OpenAI e gravar tabela `llm_usage(contact_id, conversation_id, model, input_tokens, output_tokens, total_tokens, call_type, cost_usd, created_at)` + tabela de preços por modelo → destrava todas métricas financeiras.

---

# 12. SCORE DE OBSERVABILIDADE

| Dimensão | Nota (0-10) |
|---|---|
| Banco de Dados | 7 — bem modelado p/ negócio, mas local/SQLite e sem tokens/custos/status |
| Logs | 5 — loguru com rotação e prefixos, porém texto plano, sem agregador |
| Custos | 0 — inexistente |
| CRM | 8 — integração GHL ampla (14 endpoints, pipelines, tags, agenda) |
| Conversas | 7 — `message_log` completo; falta status/encerramento explícito |
| Telemetria | 3 — sem métricas estruturadas, sem latência/erros OpenAI |
| Monitoramento | 2 — sem health-check observável externo, sem alertas/APM |

**Nota Final: 4.6 / 10**

**Justificativa:** Camada de negócio (CRM, conversas, estado) sólida e bem estruturada. Observabilidade **financeira e de telemetria praticamente ausente** — zero tokens, zero custos, logs não estruturados, sem APM. Dashboard de **performance operacional/comercial** é viável; o de **performance financeira (custo/ROI)** exige instrumentação nova.

---

# 13. RESUMO EXECUTIVO FINAL

O agente "Breno" qualifica leads de uma concessionária via WhatsApp/GoHighLevel: webhook → orquestrador async → extração de intenção e campos (OpenAI) → agente Agno (gpt-4o-mini) com tools de estoque/FAQ/agenda → validação → resposta → handoff ao vendedor (tags + nota + oportunidade no GHL). Persistência em SQLite (`message_log`, `lead_state`, `conversation_cursor`, `webhook_events`) + sessões Agno.

**Já pode ser medido:** conversas iniciadas, mensagens (in/out), handoffs, agendamentos, intenções, oportunidades (via GHL). Histórico completo de transcrição existe.

**Não pode ser medido:** tokens, custo OpenAI, custo por conversa/mensagem, follow-ups, abandono confiável, latência/erros de LLM — nada disso é capturado.

**Principais riscos:** (1) ausência total de custos/tokens impede gestão financeira do agente; (2) dados sensíveis (CPF, CNH, nome da mãe) em texto plano — risco **LGPD**; (3) banco SQLite local sem centralização; (4) sem status de encerramento dificulta métricas de funil.

**Principais oportunidades:** captura de `resp.usage` (4 pontos) + tabela `llm_usage` destrava todas métricas financeiras com baixo esforço; emissão de eventos estruturados habilita ingestão direta no dashboard; cruzamento com pipeline GHL dá métricas comerciais/ROI.

**Esforço estimado p/ integração ao Dashboard:** **Médio.** ~Baixo p/ métricas operacionais (já existem em DB); ~Médio p/ financeiras (instrumentar tokens/custos, ~1-2 dias dev); ~Médio-Alto p/ follow-up/encerramento (features novas). Adicionar export/replicação do SQLite e logs estruturados.

**Classificação Final: 🟡 Requer Ajustes**

> Base operacional e de CRM prontas; instrumentação de tokens/custos e logs estruturados são pré-requisitos para o Dashboard de Performance completo. Tratar LGPD antes de expor `lead_state`.
