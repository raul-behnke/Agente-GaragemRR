# PLANO DE ADEQUAÇÃO DE TELEMETRIA — GARAGEM RR (agente "Breno")

> Adequação do agente `agente-garagemrr` ao **ZOI Performance Hub**
> Produção: VPS2 `147.79.87.179` · `/opt/rafael-veiculos/current` · `rafael-veiculos.appzoi.com.br`
> Data: 2026-06-17 · Baseline de observabilidade: **4,6/10**

---

## 1. SITUAÇÃO ATUAL

Stack FastAPI + Uvicorn (Python 3.12) atrás de Nginx → uvicorn `:8323`. Deploy por cópia direta, **sem git na VPS**. IA: Agno (`gpt-4o-mini`) + 2 extractors OpenAI + Whisper. CRM GoHighLevel via PIT token (`Version: 2021-04-15`). Logs loguru texto plano. Sem Prometheus/`/metrics`.

### Ativos diferenciais (vantagens sobre a frota)

**A) Persistência relacional de mensagens — `message_log`** (`storage/models.py:52`)
Transcrição completa **in/out** com `direction`, `body`, `attachments_json`, `ghl_message_id`, `ghl_date`, índice `(contact_id, created_at)`. Gravado em `app/orchestrator.py` (inbound ~linha 93, outbound ~linha 460). **É a base ideal para eventos `MESSAGE_RECEIVED`/`MESSAGE_SENT` — não precisa instrumentar do zero.**

**B) Integração Opportunities/Pipeline GHL — ÚNICO na frota** (`services/ghl_client.py`, `services/handoff_service.py`)
`/opportunities/search`, `/opportunities/upsert`, `/opportunities/{id}` PUT, com `PIPELINE_ID_VENDAS` + stages (`STAGE_EM_NEGOCIACAO`, `STAGE_VENDA_CONCLUIDA`). No handoff, `handoff_service.py:118` faz upsert e obtém `opp_id`. **É a referência comercial da frota — falta apenas persistir e expor.**

Tabelas existentes: `conversation_cursor`, `lead_state`, `webhook_events`, `message_log` (em `agent.db`) + `agno_sessions`, `agno_schema_versions` (em `agno_sessions.db`).

---

## 2. GAPS

### Operacional
| Gap | Evidência |
|---|---|
| Logs texto plano (não JSON) → ingestão frágil | `app/logging_setup.py` (formato `{time} \| {level} \| ...`) |
| Sem status de conversa/encerramento | `state/lead_state.py` — só `handoff_done`; "concluída/abandonada" por heurística |
| Sem latência/erros OpenAI agregados | 4 call sites só logam INFO derivado |
| Sem `/metrics` (Prometheus) | inexistente |
| Follow-up inexistente | nenhuma entidade/job no código |

### Financeiro
| Gap | Evidência |
|---|---|
| **Tokens não capturados** | `resp.usage` ignorado nos 4 pontos (ver §3) |
| Custo inexistente (sem preços/fórmula) | nenhuma tabela pricing |
| Whisper não contabilizado | `services/transcription.py:99` só lê `text` |

### Comercial — **SEU PONTO FORTE, falta fechar receita atribuível**
| Gap | Evidência |
|---|---|
| `opportunityId` criado mas **descartado localmente** | `handoff_service.py:118` gera `opp_id`, retorna em `HandoffResult.opportunity_id` (linha 131) → **nunca gravado em `lead_state`** |
| Sem mapa stage→receita | `STAGE_VENDA_CONCLUIDA` existe em config mas não há captura de valor de venda |
| Sem reconciliação de fechamento | mudança de stage no GHL não volta ao agente (sem webhook de oportunidade) |

> Já temos a ponta comercial (upsert de oportunidade). Para **receita atribuível à IA** basta: persistir `opportunityId`, capturar valor/stage, reconciliar `VENDA_CONCLUIDA`.

---

## 3. ADEQUAÇÕES NECESSÁRIAS

### Banco
Nova tabela `llm_usage` + `pricing` + colunas em `lead_state`. Criar via `Base.metadata.create_all()` (`storage/db.py`) — sem Alembic, manter padrão atual. **Nenhuma migration destrutiva.**

### Logs
`app/logging_setup.py` → adicionar sink `loguru` com `serialize=True` (JSON) para `data/logs/app.jsonl`, mantendo o sink texto atual. Incluir `extra` com `contact_id`, `conversation_id`, `event`. Habilita ingestão direta pelo coletor do Hub.

### Tokens — **FOCO #1**
Capturar `resp.usage` nos **4 pontos**:

| Arquivo:linha | call_type | Hoje | Adequação |
|---|---|---|---|
| `qualification/extractor.py:161` | `extract` | lê só `resp.choices[0].message.content` | ler `resp.usage.prompt_tokens/completion_tokens/total_tokens` |
| `qualification/intent_extractor.py:98` | `intent` | idem | idem |
| `agent/breno_agent.py:44` | `agent` | Agno não expõe direto | usar `RunResponse.metrics` do Agno (input/output tokens por run) ou hook de telemetria |
| `services/transcription.py:93` | `whisper` | só `text` | Whisper **não retorna tokens** → contabilizar por **duração do áudio (segundos)** |

Tabela:
```sql
llm_usage(
  id PK, contact_id, conversation_id,
  model, call_type,           -- intent | extract | agent | whisper
  input_tokens, output_tokens, total_tokens,
  audio_seconds,              -- só Whisper
  cost_usd, latency_ms,
  created_at
)
```
Encapsular num helper `services/usage_tracker.py` chamado nos 4 sites (1 linha cada).

### Custos
Tabela `pricing(model, input_per_1k, output_per_1k, whisper_per_min, updated_at)`. Fórmula:
```
custo_chat   = (input_tokens/1000 * input_per_1k) + (output_tokens/1000 * output_per_1k)
custo_whisper = ceil(audio_seconds/60) * whisper_per_min
```
Gravar `cost_usd` em cada linha de `llm_usage` no insert.

### Whisper
`transcription.py:93` — medir duração do áudio (já temos `audio_data`; extrair segundos via header/ffprobe ou tamanho aproximado) → registrar `call_type='whisper'`, `audio_seconds`, custo por minuto.

### CRM
Manter cliente GHL (`services/ghl_client.py`). Adicionar leitura de **valor** da oportunidade no upsert/PUT para alimentar receita.

### Oportunidades — **persistir e mapear receita**
1. Em `handoff_service.py`, após obter `opp_id` (linha 118), **gravar em `lead_state`**: novos campos `opportunity_id`, `opportunity_stage`, `opportunity_value` em `state/lead_state.py` + persistir via `storage/repositories/lead_state.py`.
2. Nova tabela `opportunity_tracking(contact_id, opportunity_id, pipeline_id, stage_id, status, value_brl, created_at, updated_at)`.
3. Mapear `STAGE_VENDA_CONCLUIDA` → evento de **receita atribuível** (job de reconciliação consulta `/opportunities/search` por stage).

### LGPD — **BLOQUEIO** 🔴
`lead_state.state_json` guarda **CPF, CNH, data de nascimento, NOME DA MÃE, endereço** em texto plano (`state/lead_state.py`, campos `fin_*`). **NADA pode ser exportado ao Hub antes de tratar:**
- **Mascarar** na camada de export (CPF→`***.***.***-12`, nome-mãe→hash) **ou criptografar** em repouso (Fernet/AES com chave em env).
- Hub recebe **apenas** identificadores + métricas, **nunca** PII bruta.
- Definir base legal + retenção. **Esta tarefa precede qualquer integração (Fase 1).**

---

## 4. ESTRATÉGIA DE INTEGRAÇÃO — maior desafio

SQLite local na VPS, **sem acesso remoto**. Opções (ordem de recomendação):

1. **Job de sync incremental (recomendado)** — agente roda task periódica (FastAPI background / cron `rafaelagent`) que lê `llm_usage`, `message_log`, `opportunity_tracking` por `created_at > last_sync` e faz `POST` ao coletor do Hub (payload JSON, PII já mascarada). Cursor de sync em tabela `hub_sync_state`. Resiliente, baixo acoplamento.
2. **Dump incremental** — export `.jsonl` por janela + upload (S3/endpoint Hub). Mais simples, menos tempo-real.
3. **Réplica** — Litestream replicando `agent.db` p/ storage central. Dá DR mas **expõe PII** → só com colunas já criptografadas.

**Decisão:** opção 1 (push incremental autenticado), com PII mascarada na borda. Endpoint Hub + token de serviço. Heartbeat/health no payload (compensa ausência de `/metrics`).

---

## 5. EVENTOS RECOMENDADOS — mapeados ao código

| Evento | Origem no código | Status |
|---|---|---|
| `CONVERSATION_STARTED` | `app/main.py:92` (webhook accepted) + criação de `lead_state` | já há sinal; emitir evento |
| `MESSAGE_RECEIVED` | `orchestrator.py:~93` (`message_log` inbound) | **já persistido** |
| `MESSAGE_SENT` | `orchestrator.py:~460` (`message_log` outbound) | **já persistido** |
| `CONVERSATION_COMPLETED` | `flows.qualificacao_completa()==true` / `handoff_done=true` | derivar |
| `HANDOFF_CREATED` | `handoff_service.py` (tags+nota+opp) | **já há `handoff_done`** |
| `APPOINTMENT_CREATED` | tool `agendar_visita` → `lead_state.appointment_id` | já há sinal |
| `LLM_CALL` | 4 call sites (§3) | **novo — Fase 1** |
| `WHISPER_TRANSCRIPTION` | `transcription.py:93` | **novo — Fase 1** |
| `CONVERSATION_ABANDONED` | `conversation_cursor.last_message_date` + timeout, sem handoff | novo — Fase 3 (precisa status+job) |
| `FOLLOWUP_STARTED` / `FOLLOWUP_FINISHED` | inexistente | novo — Fase 3 (feature) |

Eventos emitidos como linhas JSON (loguru serialize) **e/ou** linhas em `llm_usage`/`opportunity_tracking`, consumidos pelo job de sync.

---

## 6. PLANO DE EXECUÇÃO

### Fase 1 — Financeiro + LGPD (desbloqueio) 🔴
- [ ] Mascaramento/criptografia de PII em `lead_state` (`fin_*`) **antes de tudo** — bloqueio de export.
- [ ] `services/usage_tracker.py` + tabela `llm_usage`.
- [ ] Capturar `resp.usage` nos 4 pontos (`extractor.py:161`, `intent_extractor.py:98`, `breno_agent.py:44` via Agno metrics, `transcription.py:93` via duração).
- [ ] Tabela `pricing` + cálculo `cost_usd` (chat + Whisper).
- **Entrega:** custo por chamada/conversa/modelo medido localmente.

### Fase 2 — Ingestão + Comercial base
- [ ] Logs JSON (`loguru serialize`) em `app/logging_setup.py`.
- [ ] Job de sync incremental → coletor Hub (`hub_sync_state`).
- [ ] Status explícito de conversa em `lead_state` (`status`: active/completed/handed_off/abandoned) + timestamps.
- [ ] **Persistir `opportunityId`** em `lead_state`/`opportunity_tracking` (`handoff_service.py:118`).

### Fase 3 — Receita atribuível + Follow-up
- [ ] Reconciliação `STAGE_VENDA_CONCLUIDA` → receita atribuível à IA (job consulta `/opportunities/search`).
- [ ] `CONVERSATION_ABANDONED` (timeout sobre `conversation_cursor`).
- [ ] Follow-up (feature nova: trigger + `FOLLOWUP_STARTED/FINISHED`).

---

## 7. RESUMO EXECUTIVO

O agente Breno tem **dois ativos que o colocam à frente da frota**: persistência relacional completa de mensagens (`message_log` in/out) e a **única** integração de Oportunidades/Pipeline GHL. Isso significa que a base operacional e a ponta comercial **já existem** — o trabalho é de instrumentação, não de reconstrução.

Os bloqueios são **financeiros e de compliance**: tokens nunca capturados (`resp.usage` ignorado nos 4 pontos), custo inexistente, Whisper não contabilizado, e — crítico — **PII sensível (CPF, CNH, nome da mãe) em texto plano** em `lead_state.state_json`, que precisa ser tratada **antes** de qualquer export.

A integração ao Hub gira em torno de um **job de sync incremental autenticado** (SQLite local não é acessível remotamente), com PII mascarada na borda. Fase 1 (usage + pricing + LGPD) destrava todas as métricas financeiras com baixo esforço; Fase 2 fecha ingestão e persiste `opportunityId`; Fase 3 entrega **receita atribuível à IA** — métrica que, graças à integração de Oportunidades, este agente pode liderar na frota.

---

## 8. SCORE DE ADERÊNCIA

| Dimensão | Atual | Projetado (pós Fase 3) |
|---|---|---|
| Banco de Dados | 7 | 9 |
| Logs | 5 | 8 |
| Custos | 0 | 9 |
| CRM / Comercial | 8 | 10 |
| Conversas | 7 | 9 |
| Telemetria | 3 | 8 |
| Monitoramento | 2 | 7 |
| **Nota Final** | **4,6** | **8,6** |

**Baseline 4,6/10 → Projetado ~8,6/10.** Maior salto em Custos (0→9) e Comercial/Receita (já forte, vira referência da frota). LGPD é pré-condição, não pontua mas **bloqueia** se ignorada.

---

## ADENDO — Alinhamento de Frota v1 (decisões centrais, sobrepõem o acima)

### A. Contrato canônico de eventos
`llm_usage`/`opportunity_tracking` + emissão de eventos seguem o envelope do `CONTRATO_EVENTOS_CANONICO.md` (v1): `event_id`, `schema_version=1`, `event_type`, `client="garagemrr"`, `agent="breno-garagemrr"`, `contact_id`, `conversation_id`, `occurred_at` (UTC), `payload`. `call_type` mapeia para `component` do contrato (`intent`/`extract`/`agent`/`whisper`).

### B. Custo DUPLO em BRL (decisão da frota)
Tabela `pricing` local ganha `usd_brl_rate` + `pricing_version`. Cada linha `llm_usage` grava tokens crus + `cost_usd` + `cost_brl`. Hub recalcula `hub_cost_brl` (reconciliação). Atualiza §3 Custos: persistir BRL além de USD.

### C. Integração — transporte PULL HTTP /export (MUDANÇA)
O plano original propunha **job push incremental**. **Decisão da frota: contrato ÚNICO de SQLite = endpoint `GET /export/events?since=<cursor>&secret=<hmac>`** servindo o envelope canônico (paginação `next_cursor`). Substitui o push pelo pull do Hub. Adapter: `hub/adapters/sqlite_export_adapter.py` (registry `breno-garagemrr`). `message_log` e `opportunity_tracking` alimentam os eventos servidos pelo endpoint. `hub_sync_state` deixa de ser necessário (cursor fica no Hub).

### D. LGPD — adiado para pós-MVP (MUDANÇA)
O plano original tratava PII como **bloqueio de Fase 1**. **Decisão: ignorar LGPD no MVP.** O mascaramento/criptografia de `fin_*` (CPF/CNH/nome-mãe) sai do caminho crítico e vira **dívida técnica pós-MVP de prioridade ALTA** (registrar formalmente). Atenção: o endpoint `/export/events` NÃO deve expor PII bruta no payload dos eventos mesmo no MVP — exportar apenas IDs + métricas (PII permanece só local). Isso evita vazamento sem custo de implementar criptografia agora.
