# Plano de Desenvolvimento — Agente Rafael Veículos

## 1. Visão de Operação

```
CRM (WhatsApp/SMS)
   │  webhook (já chega com delay nativo do CRM)
   ▼
FastAPI server (exposto via ngrok)
   │  cancela task em andamento p/ esse lead_id (se houver)
   ▼
Inicia nova task: fetch conversa completa
   │  filtra msgs > cursor, concatena em um turno
   ▼
Pre-Response Analysis (extrai campos, calcula pendências)
   ▼
Agno Agent + Tools (estoque, FAQ, CRM)
   ▼
Response Validator
   ▼
[checkpoint final: cancelamento não é mais permitido]
   ▼
CRM Send Message via SMS (POST endpoint)
   ▼
Atualiza cursor last_processed_message_id
```

Princípio: **cancel & restart**. Cada novo webhook para um `lead_id` cancela o processamento em andamento (se ainda não enviou resposta) e reinicia incluindo a mensagem nova. Isso garante que o agente sempre responde considerando a última mensagem do lead, sem precisar de buffer/debounce.

---

## 2. Stack

- **Linguagem:** Python 3.11+
- **Server:** FastAPI + Uvicorn
- **Túnel dev:** ngrok (rota estática se possível)
- **Concorrência:** Redis para lock distribuído por `lead_id` + cursor `last_processed_message_id` por sessão
- **Agente:** Agno SDK
- **LLM:** Claude Opus 4.7 (`claude-opus-4-7`) ou Sonnet 4.6 (`claude-sonnet-4-6`) para custo/latência
- **DB:** Postgres (estado/sessions) + Redis (buffer/cache)
- **CRM:** integração via HTTP (Send Message via SMS)
- **Observability:** loguru + OpenTelemetry traces

---

## 3. Fases de Desenvolvimento

### Fase 0 — Setup (1-2 dias)
- Estrutura de pastas conforme PRD §18
- `pyproject.toml` com Agno, FastAPI, httpx, redis, sqlalchemy, pydantic-settings
- `.env`: `CRM_BASE_URL`, `CRM_API_KEY`, `ANTHROPIC_API_KEY`, `NGROK_AUTHTOKEN`
- ngrok rodando: `ngrok http 8000` → URL exposta
- Endpoint health `/healthz`

### Fase 1 — Webhook + Cancel & Restart (2-3 dias)
**Objetivo:** receber webhook, cancelar processamento anterior do mesmo lead, reiniciar com a mensagem nova incluída.

- `POST /webhook/crm` — recebe payload do CRM
- Retorna `200 OK` imediato
- Estrutura: dict global `active_tasks: dict[lead_id, asyncio.Task]`
- Pipeline ao receber webhook:
  1. Se existe `active_tasks[lead_id]` e não terminou → `task.cancel()`
  2. Cria nova task `process_lead(lead_id)` e registra em `active_tasks[lead_id]`
- Pipeline da task `process_lead`:
  1. **Grace period** — `await asyncio.sleep(GRACE_SECONDS)` (ex: 2s). Se task for cancelada aqui, ainda nem chamou CRM. Barato.
  2. `fetch_conversation(lead_id)` — pode ser cancelada
  3. Filtra msgs `id > last_processed_message_id`, direction `inbound`
  4. Concatena num turno
  5. Pre-analysis + Agno + tools + validator — **todos cancelláveis**
  6. **Checkpoint não-cancelável** (`asyncio.shield`): `crm.send_sms` + update do cursor
- Tratamento de `CancelledError`: log apenas, sem reraise pra fora da task
- Safety net (timeout absoluto): se mesmo lead receber webhooks por mais de `MAX_RESTART_WINDOW` (ex: 30s), próxima task ignora cancels e força resposta. Evita lead "metralhadora" nunca receber resposta.
- **Cursor mantido** como backup de idempotência (webhook duplicado do CRM com mesmo `message_id` não dispara reprocesso).

**Entrega:** rajada de 3 webhooks em 5s → primeiras 2 tasks canceladas → 3ª task roda completa → única resposta enviada considerando todas as 3 mensagens.

### Fase 2 — CRM Client (2 dias)
**Objetivo:** pull e push de mensagens.

- `services/crm_service.py`:
  - `fetch_conversation(lead_id) -> list[Message]` — puxa toda a thread
  - `send_sms(lead_id, text) -> dict` — endpoint Send Message via SMS
  - `add_note(lead_id, note)` — nota estruturada
  - `update_lead_fields(lead_id, fields)` — atualiza campos custom
- Retry com backoff (httpx + tenacity)
- Rate limiting respeitando limites do CRM
- Cache curto (30s) da conversa para evitar refetch em rajadas

### Fase 3 — Persistência e Estado (2 dias)
Tabelas conforme PRD §19:
- `leads`, `sessions`, `messages`, `lead_qualification_state`, `vehicle_focus`, `agent_runs`, `tool_calls`, `handoff_events`
- Repositórios SQLAlchemy
- `session_id` derivado de `lead_id` + janela ativa (reabre se >24h inativa)

### Fase 4 — Pre-Response Analysis (3-4 dias)
Módulo `qualification/pre_response_analysis.py`:
- Input: histórico completo (vindo do CRM) + estado atual + última janela bufferizada
- Etapas (PRD §7):
  1. Carrega `lead_state` e `vehicle_focus`
  2. Extrai campos da janela bufferizada (LLM call estruturado JSON)
  3. Atualiza estado
  4. Identifica perguntas já feitas (varre histórico)
  5. Calcula `campos_pendentes` conforme fluxo (sem troca / com troca / financiamento / consórcio)
  6. Define `proxima_pergunta_permitida`
  7. Monta `nao_repetir`
- Output: dict estruturado conforme PRD §7

### Fase 5 — Tools Agno (4-5 dias)
Implementar conforme PRD §9:
- `consultar_estoque` — mock inicial com JSON estático → depois API real de estoque
- `consultar_faq` — YAMLs locais + busca semântica simples (embeddings opcional)
- `registrar_nota_crm` — wrapper do CRM service
- `escalar_para_vendedor` — muda tag + cria handoff_event + envia notificação
- `enviar_fotos_veiculo` — usa endpoint de mídia do CRM
- `obter_proxima_pergunta` — lê do output do pre-analysis

### Fase 6 — Agente Agno (3 dias)
- `agent/vehicle_sales_agent.py`
- System prompt fixo (PRD §11)
- Contexto dinâmico injetado por turno (PRD §12)
- `session_state` Agno espelha estado do DB
- Tools registradas
- Modelo: começar com `claude-sonnet-4-6` (custo/latência), avaliar `claude-opus-4-7` em casos complexos

### Fase 7 — Response Validator (2 dias)
Validador pré-envio (PRD §13):
- Regex/heurística para "mais de uma pergunta"
- Comparação contra `nao_repetir`
- Verifica se afirmou dado de estoque sem ter chamado a tool
- Em caso de bloqueio: re-prompt do agente com motivo, máx 2 tentativas, fallback para handoff

### Fase 8 — Orquestrador (2 dias)
`app/orchestrator.py` — fluxo PRD §10:
```
flush_buffer(lead_id)
 → fetch_conversation_from_crm
 → load_state
 → pre_response_analysis
 → save_state
 → agno_agent.run(context)
 → validate_response
 → crm.send_sms
 → log run + tool_calls
```

### Fase 9 — Cenários de Teste (2-3 dias)
Implementar PRD §22:
- C1: pede fotos antes de qualificar
- C2: responde fora de ordem
- C3: estoque sem opção exata
- C4: pede humano
- Suíte pytest com mocks do CRM

### Fase 10 — Métricas e Observability (1-2 dias)
PRD §20:
- Counters: leads qualificados, handoffs, respostas bloqueadas
- Histograms: tempo até qualificação, msgs até handoff
- Logs estruturados por `session_id`

---

## 4. Cancel & Restart (ponto crítico)

Cada webhook novo para um `lead_id` cancela o processamento anterior e reinicia. Resposta sempre considera a última mensagem.

```python
# Pseudo-código
GRACE_SECONDS = 2
MAX_RESTART_WINDOW = 30  # segundos
active_tasks: dict[str, asyncio.Task] = {}
first_seen: dict[str, float] = {}

async def on_webhook(payload):
    lead_id = payload["lead_id"]

    prev = active_tasks.get(lead_id)
    if prev and not prev.done():
        prev.cancel()

    first_seen.setdefault(lead_id, time.time())
    forced = (time.time() - first_seen[lead_id]) > MAX_RESTART_WINDOW

    active_tasks[lead_id] = asyncio.create_task(
        process_lead(lead_id, forced=forced)
    )
    return {"ok": True}

async def process_lead(lead_id, forced=False):
    try:
        # 1. Grace period — cancelável e barato
        if not forced:
            await asyncio.sleep(GRACE_SECONDS)

        # 2. Fetch + análise + LLM — tudo cancelável
        thread = await crm.fetch_conversation(lead_id)
        session = db.get_or_create_session(lead_id)
        cursor = session.last_processed_message_id

        new_msgs = [m for m in thread
                    if m.direction == "inbound" and m.id > cursor]
        if not new_msgs:
            return

        turno = "\n".join(m.text for m in new_msgs)
        resposta = await orchestrator.run(
            lead_id=lead_id,
            turno_atual=turno,
            historico_completo=thread,
        )

        # 3. Checkpoint não-cancelável: envia e persiste cursor
        await asyncio.shield(_commit(lead_id, resposta, new_msgs[-1].id))

        first_seen.pop(lead_id, None)

    except asyncio.CancelledError:
        logger.info(f"task cancelada para {lead_id} — webhook novo chegou")

async def _commit(lead_id, resposta, last_id):
    await crm.send_sms(lead_id, resposta)
    db.update_cursor(lead_id, last_id)
```

Pontos importantes:

- **Grace period (2s):** absorve rajadas de webhooks sem custo. Se 3 webhooks chegam em 4s, 2 são cancelados durante o sleep.
- **`asyncio.shield` no envio:** ponto de não-retorno. Se chegar webhook novo durante `send_sms`, o cancelamento espera o envio terminar antes de matar a task.
- **Safety net `forced=True`:** se o lead manda mensagens sem parar por mais de 30s, a próxima task ignora o grace period e força resposta. Evita lead nunca ser respondido.
- **Cursor preservado:** se duas tasks rodarem por race condition rara, o cursor evita resposta duplicada à mesma mensagem.
- **Single-worker assumption:** `active_tasks` é dict em memória. Se for escalar para múltiplos workers, migrar para Redis (`SET lead_id:current_task_id NX`) + sinal de cancelamento via pub/sub. Para os testes com ngrok (1 processo só) o dict em memória basta.

---

## 5. Fluxo de uma Requisição (end-to-end)

1. Lead manda 3 msgs no WhatsApp em 5s
2. CRM dispara 3 webhooks → ngrok → FastAPI
3. Webhook 1: cria task A → entra no grace period (2s)
4. Webhook 2: cancela task A → cria task B → grace period
5. Webhook 3: cancela task B → cria task C → grace period
6. Sem mais webhooks. Task C passa o grace period.
7. `crm.fetch_conversation(lead_id)` traz thread completa
8. Filtra msgs `id > cursor`, direction inbound → pega as 3
9. Concatena num turno único
10. Pre-analysis + Agno + tools + validator
11. `asyncio.shield` → `crm.send_sms` + update cursor (não-cancelável)
12. Task C finaliza. Lead recebe UMA resposta considerando as 3 mensagens.

---

## 6. Roadmap Sugerido

| Semana | Entrega |
|--------|---------|
| 1 | Fases 0-1: server + ngrok + buffer funcionando |
| 2 | Fases 2-3: CRM client + persistência |
| 3 | Fase 4: pre-response analysis |
| 4 | Fases 5-6: tools + agente Agno |
| 5 | Fases 7-8: validator + orquestrador end-to-end |
| 6 | Fases 9-10: testes + métricas + ajustes |

---

## 7. Riscos

- **Latência total** (delay do CRM + fetch + LLM + validator). Depende do delay nativo do CRM.
- **Rate limit CRM** — implementar fila com throttle
- **Alucinação de estoque** — validator deve bloquear menções a preço/ano/km sem tool call no run
- **Loop de re-prompt** do validator — máx 2 tentativas, depois handoff
- **Dedup de webhook** — CRM pode reenviar, usar `message_id`

---

## 8. Decisões a Confirmar

1. Endpoint exato do CRM para Send Message via SMS (URL + auth + payload)
2. Endpoint para pull da conversa completa (paginação? ordem? campos?)
3. Qual é o delay nativo do webhook do CRM? (informação operacional)
4. Garantia de monotonicidade do `message_id` retornado pelo CRM (necessário p/ cursor) — se não houver, usar timestamp
5. Modelo LLM inicial: Sonnet 4.6 vs Opus 4.7
6. Estoque: API existe ou usar mock + planilha?
