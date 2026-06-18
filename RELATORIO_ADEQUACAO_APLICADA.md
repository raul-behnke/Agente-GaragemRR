# RELATÓRIO DE ADEQUAÇÃO APLICADA — TELEMETRIA GARAGEM RR

> Implementação do `PLANO_ADEQUACAO_TELEMETRIA_GARAGEM_RR.md` (Fases 1, 2 e 3)
> + Correções v2 (CONTRATO_EVENTOS_CANONICO.md v1)
> Agente "Breno" · Rafael Veículos · Data: 2026-06-17
> Status do código: **aplicado localmente, compila + testado** (`py_compile` OK; teste de integração do caminho canônico OK)
> Status de produção: **NÃO DEPLOYADO** (ver §6)

---

## 0. CORREÇÕES v2 — alinhamento ao CONTRATO CANÔNICO v1

Validação central achou desvio de transporte e envelope. Corrigido:

| # | Desvio | Correção |
|---|---|---|
| 1 | **Transporte PUSH** (`hub_sync.py` fazia POST) | Transporte oficial agora **PULL**: `GET /export/events?since=<cursor>&secret=<hmac>` (`app/main.py` + `services/export_feed.py`). Retorna `{"events":[...], "next_cursor":<int>}`. HMAC-SHA256(`EXPORT_SECRET`, `since`). Paginação por `id`, limite ≤ `EXPORT_MAX_LIMIT` (5000). `hub_sync.py` mantido só como fallback manual (`POST /admin/hub/sync`), sem loop. |
| 2 | **Eventos fora do envelope** | Nova tabela **`agent_events`** (`storage/models.py`) com envelope canônico: `event_id` uuid4 (UNIQUE, idempotência), `schema_version=1`, `client="garagemrr"`, `agent="breno-garagemrr"`, `event_type`, `contact_id`, `conversation_id`, `occurred_at` (UTC), `payload` JSON. `services/events.py` reescrito: `emit_event()` persiste o envelope + loga JSON. |
| 3 | **Vocabulário** | `SALE_ATTRIBUTED` → **`OPPORTUNITY_UPDATED`** (payload `status="won"`, `value_brl`, `stage_id`). Adicionado `OPPORTUNITY_CREATED` no handoff. `LLM_CALL` / `WHISPER_TRANSCRIPTION` agora emitidos (antes só gravavam `llm_usage`). Mantidos `CONVERSATION_*`, `HANDOFF_CREATED`, `APPOINTMENT_CREATED`, `FOLLOWUP_*`. |
| 4 | **Custo só em USD** | `llm_usage` ganhou `cost_brl`, `usd_brl_rate`, `pricing_version`; `pricing` ganhou `usd_brl_rate` + `pricing_version`. Config: `USD_BRL_RATE` (5.40), `PRICING_VERSION`. Tokens crus continuam emitidos (Hub recalcula — CONTRATO §1). |
| 5 | **Whisper por bytes** | Mantida aproximação (~1600 B/s opus) + flag **`audio_seconds_estimated=true`** no payload `WHISPER_TRANSCRIPTION` (imprecisão documentada no evento). |

**Validação executada** (teste de integração, venv mínimo):
```
LLM_USAGE: extract cost_usd=0.00045 cost_brl=0.00243 rate=5.4 pv=2026-06-17
           whisper cost_usd=0.006   cost_brl=0.0324  rate=5.4
AGENT_EVENTS: 3 (LLM_CALL, WHISPER_TRANSCRIPTION, HANDOFF_CREATED) · event_id único=True
EXPORT /export/events: envelope keys OK · client=garagemrr agent=breno-garagemrr schema=1
           HMAC correto=True / errado=False · LLM_CALL.cost_brl>0=True · whisper estimated=True
```

**Arquivos v2:** novos `services/export_feed.py`; modificados `app/config.py`, `app/main.py`, `app/orchestrator.py`, `storage/models.py`, `storage/db.py`, `services/events.py`, `services/usage_tracker.py`, `services/transcription.py`, `services/revenue_reconcile.py`, `services/abandonment.py`, `services/followup.py`. Nova tabela `agent_events`.

**`.env` v2:** `EXPORT_SECRET` (obrigatório p/ o PULL), `USD_BRL_RATE`, `PRICING_VERSION`.

---

## 1. RESUMO

Todas as 3 fases do plano foram implementadas. Telemetria de tokens/custo, logs JSON,
ciclo de vida de conversa, persistência de oportunidade, sync incremental para o Hub,
receita atribuível, detecção de abandono e follow-up. Princípios de engenharia seguidos:

- **Telemetria nunca quebra o fluxo** — toda gravação de uso/evento é best-effort (try/except).
- **Sem mudança de assinatura** nos 4 call sites OpenAI — contexto propagado via `contextvars`.
- **Sem migration destrutiva** — tabelas novas criadas por `Base.metadata.create_all()`.
- **LGPD por padrão** — PII nunca sai em claro; `message_log.body` não é exportado.
- **Nenhuma dependência nova obrigatória** — Fernet (LGPD) é opcional, degrada p/ máscara.

---

## 2. FASE 1 — FINANCEIRO + LGPD

### Captura de tokens (Foco #1)
`resp.usage` agora capturado nos **4 pontos**, com latência:

| Arquivo | call_type | O que captura |
|---|---|---|
| `qualification/extractor.py:160` | `extract` | prompt/completion/total tokens + latency_ms |
| `qualification/intent_extractor.py:98` | `intent` | idem |
| `agent/breno_agent.py` (`run_agent`) | `agent` | tokens de `RunResponse.metrics` (Agno, best-effort multi-formato) |
| `services/transcription.py:99` | `whisper` | duração aproximada do áudio (sem token) |

### Custos
- `app/config.py`: `OPENAI_PRICE_INPUT_PER_1K`, `OPENAI_PRICE_OUTPUT_PER_1K`, `WHISPER_PRICE_PER_MIN`, `WHISPER_APPROX_BYTES_PER_SEC`.
- Fórmula em `services/usage_tracker.py:_calc_cost`:
  - chat: `(in/1000·input_per_1k) + (out/1000·output_per_1k)`
  - whisper: `ceil(audio_seconds/60)·whisper_per_min`
- Tabela `pricing` seedada (idempotente) em `storage/db.py:_seed_pricing` — legível pelo Hub.

### Telemetria
- **Nova tabela `llm_usage`** (`storage/models.py`): `contact_id, conversation_id, model, call_type, input/output/total_tokens, audio_seconds, cost_usd, latency_ms, created_at`.
- **Novo `services/usage_tracker.py`**: `set_turn_context()` (contextvars) + `record_llm_usage()`.
- `app/orchestrator.py`: `set_turn_context(contact_id, conversation_id)` após resolver a conversa.

### LGPD (bloqueio)
- **Novo `state/pii.py`**: `mask_state_for_export()` mascara CPF (`***.***.***-12`), nome, telefone, e-mail, endereço, nome da mãe, etc.
- Com `PII_ENCRYPTION_KEY` (Fernet) → criptografa reversível; sem chave → máscara irreversível.
- `message_log.body` **nunca** é exportado (ver §3 hub_sync).

---

## 3. FASE 2 — INGESTÃO + COMERCIAL BASE

### Logs JSON
`app/logging_setup.py`: novo sink `data/logs/app.jsonl` (`serialize=True`, rotação 20MB/ret. 7) — mantém o sink texto.

### Ciclo de vida da conversa
`state/lead_state.py` ganhou: `status` (`active|completed|handed_off|abandoned`), `started_at`, `last_activity_at`, `closed_at`. Populados no `app/orchestrator.py` por turno (started/last_activity) e no handoff (`handed_off` + `closed_at`).

### Persistir opportunityId (antes descartado)
- `state/lead_state.py`: `opportunity_id`, `opportunity_stage`, `opportunity_value`, `sale_value`.
- **Nova tabela `opportunity_tracking`** + `storage/repositories/opportunity.py`.
- `app/orchestrator.py`: captura `HandoffResult` de `escalar_para_vendedor` e grava em `lead_state` + `opportunity_tracking` (antes o `opp_id` era ignorado).

### Sync incremental para o Hub
- **Nova tabela `hub_sync_state`** (cursor por stream).
- **Novo `services/hub_sync.py`**: `sync_once()` lê `llm_usage`, `message_log` (sem body — LGPD) e `opportunity_tracking` por `id > last_id`, faz `POST` autenticado (`HUB_COLLECTOR_URL` + `HUB_TOKEN`).
- Loop automático opcional via `HUB_SYNC_INTERVAL_SECONDS` (default 300; 0 desativa).

### Eventos estruturados
**Novo `services/events.py`** — catálogo: `CONVERSATION_STARTED/COMPLETED/ABANDONED`, `HANDOFF_CREATED`, `APPOINTMENT_CREATED`, `FOLLOWUP_STARTED/FINISHED`, `SALE_ATTRIBUTED`. Emitidos como linha JSON no `app.jsonl`.

---

## 4. FASE 3 — RECEITA + ABANDONO + FOLLOW-UP

| Recurso | Arquivo | Lógica |
|---|---|---|
| **Receita atribuível** | `services/revenue_reconcile.py` | Consulta `/opportunities/search` no pipeline; opps em `STAGE_VENDA_CONCLUIDA` → `opportunity_tracking.status=won` + `value_brl` + evento `SALE_ATTRIBUTED` |
| **Abandono** | `services/abandonment.py` | Conversa `active` sem handoff e inativa há > `ABANDON_AFTER_HOURS` (24h) → `status=abandoned` + evento `CONVERSATION_ABANDONED` |
| **Follow-up** | `services/followup.py` | Lead abandonado sem handoff → registra `FollowUp` + eventos; envia msg só se `FOLLOWUP_ENABLED` (conservador: 1 por contato) |

**Nova tabela `follow_up`**. Loops opcionais (`REVENUE_RECONCILE_INTERVAL_SECONDS`, `ABANDON_SCAN_INTERVAL_SECONDS`) — default 0 (sob demanda).

### Triggers manuais (admin)
`app/main.py`: `POST /admin/hub/sync`, `/admin/revenue/reconcile`, `/admin/conversations/scan-abandoned`, `/admin/followups/run`. Loops de background ligados no `lifespan` (só ativam se intervalo > 0).

---

## 5. ARQUIVOS

**Novos (9):** `services/usage_tracker.py`, `services/events.py`, `services/hub_sync.py`, `services/revenue_reconcile.py`, `services/abandonment.py`, `services/followup.py`, `state/pii.py`, `storage/repositories/opportunity.py`, `RELATORIO_ADEQUACAO_APLICADA.md`.

**Modificados (10):** `app/config.py`, `app/main.py`, `app/orchestrator.py`, `app/logging_setup.py`, `storage/models.py`, `storage/db.py`, `qualification/extractor.py`, `qualification/intent_extractor.py`, `agent/breno_agent.py`, `state/lead_state.py`.

**Tabelas novas (5):** `llm_usage`, `pricing`, `opportunity_tracking`, `hub_sync_state`, `follow_up`.

---

## 6. PENDÊNCIAS / DEPLOY

- **Não deployado na VPS.** Deps locais ausentes (`.venv` na VPS) → não foi possível teste de runtime/import local; apenas `py_compile` (OK).
- **Deploy:** copiar arquivos para `/opt/rafael-veiculos/current` + restart `uvicorn`. `init_db()` cria as 5 tabelas no boot (sem migration manual).
- **`.env` a configurar:** `HUB_COLLECTOR_URL`, `HUB_TOKEN`, (opcional) `PII_ENCRYPTION_KEY`, intervalos dos jobs. Preços têm default gpt-4o-mini.
- **Dep opcional:** `cryptography` (Fernet) só se usar criptografia reversível de PII; sem ela, máscara funciona.
- **Validação pós-deploy sugerida:** mandar 1 msg de teste → conferir linha em `llm_usage` com `cost_usd > 0`; `POST /admin/hub/sync` com coletor mock; conferir `app.jsonl`.

### Limitações conhecidas
- **Whisper sem duração exata** — estimada por bytes (~1600 B/s opus). Aproximado; refinar com parser (ex. mutagen) se precisão de custo de áudio for crítica.
- **Tokens do Agno** dependem do formato de `RunResponse.metrics` da versão instalada — leitura defensiva, mas validar no boot real.
- **Reconciliação de receita** lê valor de `monetaryValue/value/amount` da opp GHL — confirmar campo real no payload do tenant.

---

## 7. SCORE PROJETADO

Baseline **4,6/10** → alvo do plano **~8,6/10** após deploy + configuração do coletor.
Maior ganho: Custos (0→9, agora medidos) e Comercial/Receita (oportunidade persistida + reconciliação).
