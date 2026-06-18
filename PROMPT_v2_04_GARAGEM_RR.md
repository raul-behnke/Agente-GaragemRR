Você é o agente de engenharia do repositório `agente-garagemrr` (Breno, Rafael Veículos).

CONTEXTO
Adequação (Fases 1-3) já APLICADA. Validação central achou desvio de TRANSPORTE e de envelope vs CONTRATO CANÔNICO v1. Rodada de CORREÇÃO (v2). Referência: `/Users/raulbehnke/var-zoi/CONTRATO_EVENTOS_CANONICO.md` (especialmente §5 transporte). Atualize código + `RELATORIO_ADEQUACAO_APLICADA.md`.

O QUE JÁ ESTÁ CERTO (não regredir)
- Tokens nos 4 pontos, custo, `opportunity_tracking`, receita atribuível (reconcile), abandono, follow-up, ciclo de vida da conversa, logs JSON, `message_log`. Manter. (LGPD/pii.py: pode manter — é seguro — mas NÃO é requisito de MVP.)

GAPS A CORRIGIR (bloqueiam integração)

1. TRANSPORTE ERRADO. Hoje usa PUSH (`services/hub_sync.py` faz POST ao coletor). Decisão de frota = **PULL**: o Hub puxa. Implementar endpoint:
   - `GET /export/events?since=<cursor>&secret=<hmac>` retornando `{"events":[...], "next_cursor":<int>}` no ENVELOPE CANÔNICO.
   - Autenticado (HMAC/secret, igual aos demais).
   - Pagina por `id`/cursor; limite ~1000-5000.
   - O `hub_sync.py` (push) pode ser desativado/removido OU mantido como modo alternativo, mas o caminho oficial passa a ser o `/export/events`.
   - O endpoint serve a partir de `llm_usage` + eventos + `opportunity_tracking` — mas SEMPRE no envelope canônico, NUNCA PII no payload (só IDs + métricas).

2. ENVELOPE CANÔNICO. Os eventos hoje são linhas JSON em `app.jsonl` + tabelas sincronizadas — não no envelope. Criar uma tabela/visão `agent_events` (ou serializar no /export) com:
   - `event_id` TEXT UNIQUE = `uuid4()` (idempotência — Hub deduplica).
   - `schema_version`=1, `client`="garagemrr", `agent`="breno-garagemrr", `event_type` (canônico), `contact_id`, `conversation_id`, `occurred_at` (UTC), `payload`.

3. VOCABULÁRIO. Renomear `SALE_ATTRIBUTED` → `OPPORTUNITY_UPDATED` (com `status="won"` + `value_brl` no payload). Manter `CONVERSATION_*`, `HANDOFF_CREATED`, `APPOINTMENT_CREATED`, `FOLLOWUP_*`.

4. CUSTO EM BRL. Hoje `cost_usd` em `llm_usage`. Adicionar `cost_brl`, `usd_brl_rate`, `pricing_version` (tabela `pricing` ganha `usd_brl_rate`).

5. (Refinamento) WHISPER por duração real. Hoje estimado por bytes (~1600 B/s). Se viável, usar parser de duração; senão manter aproximação e DOCUMENTAR a imprecisão no payload (`audio_seconds_estimated=true`).

ENTREGÁVEL
- Código + `py_compile` OK; validar endpoint `/export/events` retornando envelope canônico com `event_id` único; `cost_brl>0`.
- Atualizar relatório: seção "Correções v2" — transporte PULL, envelope, eventos renomeados, custo BRL.

REGRA: cite arquivos reais (services/hub_sync.py, services/events.py, services/usage_tracker.py, storage/models.py, app/main.py). Nada genérico.
