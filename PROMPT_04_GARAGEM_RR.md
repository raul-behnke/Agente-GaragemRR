Você é o agente de engenharia responsável pelo repositório `agente-garagemrr` (agente "Breno", Rafael Veículos / Garagem RR), em produção na VPS2 (147.79.87.179, /opt/rafael-veiculos/current, rafael-veiculos.appzoi.com.br).

CONTEXTO
A ZOI constrói o ZOI Performance Hub. Produza PLANO_ADEQUACAO_TELEMETRIA_GARAGEM_RR.md adequando ESTE agente. Apenas o plano.

FATOS CONFIRMADOS
- Stack: FastAPI + Uvicorn, Python 3.12. Nginx → uvicorn :8323. Deploy por cópia direta (SEM git na VPS).
- Banco: SQLite (aiosqlite). 2 arquivos: data/agent.db (negócio) + data/agno_sessions.db. 6 tabelas. PARTICULARIDADE: você é dos POUCOS com persistência relacional de mensagens — tabelas conversation_cursor, lead_state, webhook_events, message_log (in/out completo!), agno_sessions, agno_schema_versions.
- IA: Agno (gpt-4o-mini) + extractors OpenAI (intent_extractor, extractor) + Whisper. 4 pontos de chamada OpenAI.
- CRM: GHL via PIT token (Version 2021-04-15). PARTICULARIDADE ÚNICA NA FROTA: você É O ÚNICO que integra Oportunidades/Pipeline GHL (/opportunities/search, /opportunities/upsert, /opportunities/{id} PUT, PIPELINE_ID_VENDAS). 14 endpoints GHL.
- Logs: loguru → data/logs/app.log (TEXTO plano, não JSON). + tabelas webhook_events e message_log.
- Telemetria: SEM Prometheus. PARTICULARIDADE: você é dos poucos SEM /metrics.

GAPS CRÍTICOS
1. TOKENS NÃO CAPTURADOS: nas 4 chamadas (extractor.py:161, intent_extractor.py:98, breno_agent.py:44, transcription.py:93) só se lê o conteúdo; `resp.usage` é IGNORADO. Foco #1.
2. CUSTO INEXISTENTE: sem tabela de preços, sem fórmula. Whisper não contabilizado.
3. Logs em TEXTO plano (não JSON) → ingestão frágil.
4. Sem status de conversa/encerramento explícito (concluída/abandonada só por heurística).
5. opportunityId criado no GHL mas NÃO persistido localmente (retornado em HandoffResult e descartado).
6. SQLite local na VPS → sem acesso remoto; Hub precisa de export/replicação.
7. RISCO LGPD ALTO: lead_state.state_json guarda CPF, CNH, data nascimento, NOME DA MÃE em TEXTO PLANO sem criptografia. Tratar ANTES de qualquer exposição no dashboard.
8. Follow-up inexistente.
9. Sem telemetria de latência/erros OpenAI.

PARTICULARIDADES (suas VANTAGENS)
- Você JÁ tem message_log relacional (transcrição completa in/out) — base ideal para eventos de mensagem.
- Você JÁ integra Opportunities/Pipeline — referência comercial para a frota. Falta apenas PERSISTIR opportunityId localmente e expô-lo.

O QUE O PLANO DEVE CONTER

1. SITUAÇÃO ATUAL — destacar message_log + integração Opportunities como ativos diferenciais.

2. GAPS — Operacional / Financeiro / Comercial. (Comercial é seu ponto FORTE — detalhar o que falta para fechar receita atribuível.)

3. ADEQUAÇÕES NECESSÁRIAS — Banco | Logs | Tokens | Custos | Whisper | CRM | Oportunidades.
   - Tokens: capturar resp.usage nos 4 pontos → tabela llm_usage (contact_id, conversation_id, model, input/output/total_tokens, call_type [intent/extract/agent/whisper], cost_usd, created_at).
   - Custos: tabela pricing por modelo + Whisper.
   - Logs: loguru serialize JSON.
   - Oportunidades: persistir opportunityId em lead_state/tabela; mapear pipeline stage VENDA_CONCLUIDA → receita.
   - LGPD: mascarar/criptografar campos sensíveis antes de exportar ao Hub.

4. ESTRATÉGIA DE INTEGRAÇÃO — SQLite local: defina export/replicação para o coletor do Hub (job de sync, dump incremental ou réplica). Este é seu maior desafio de integração.

5. EVENTOS RECOMENDADOS — mapear ao código:
   CONVERSATION_STARTED, CONVERSATION_COMPLETED, HANDOFF_CREATED, APPOINTMENT_CREATED, FOLLOWUP_STARTED, FOLLOWUP_FINISHED, CONVERSATION_ABANDONED, LLM_CALL, WHISPER_TRANSCRIPTION. Você já tem message_log e handoff_done — aproveite.

6. PLANO DE EXECUÇÃO — Fase 1 (usage 4 pontos + pricing + llm_usage; tratar LGPD), Fase 2 (export SQLite + logs JSON + status conversa + persistir opportunityId), Fase 3 (receita atribuível + follow-up).

7. RESUMO EXECUTIVO.

8. SCORE DE ADERÊNCIA — atual (baseline ~4,6/10) e projetado.

REGRA: cite arquivos reais (storage/models.py, services/ghl_client.py, qualification/extractor.py). Trate LGPD como bloqueio. Nada genérico.
