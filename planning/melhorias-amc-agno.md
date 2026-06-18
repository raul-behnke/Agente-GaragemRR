# Aprendizados do amc-agno aplicados ao projeto Rafael Veículos

Análise dos padrões do projeto irmão `/Users/raulbehnke/Documents/amc-agno` e plano de adaptação ao nosso contexto (GHL + WhatsApp Gateway custom + SQLite + cancel & restart).

---

## 1. Mapa funcional do amc-agno

### 1.1 Transcrição de áudio (`services/transcription.py`)

Quando o lead manda áudio pelo WhatsApp, o **webhook do GHL chega com `body="> voice note <"`** em vez de texto.

Fluxo:
1. Detecta marcador "> voice note <" no body.
2. Chama `get_messages_async(conversation_id, limit=10)` no GHL.
3. Itera mensagens inbound recentes procurando attachment com extensão `.ogg .mp3 .wav .m4a .mp4 .webm`.
4. Baixa a URL com **`curl_cffi`** (bypass Cloudflare; httpx puro às vezes é bloqueado).
5. **Corrige MIME**: o GHL às vezes serve `.mp4` mas o conteúdo é OGG — detecta magic bytes `OggS` no início e ajusta.
6. Faz POST multipart no Whisper (`/v1/audio/transcriptions` model `whisper-1`) com httpx normal (sem Cloudflare).
7. Substitui o body original pelo texto transcrito antes de mandar pro agente.

### 1.2 Envio em blocos (`api/webhooks/chat.py::_build_outbound_messages`)

O agente pode retornar resposta com separador `|||` indicando múltiplos blocos. Webhook quebra em:
- Bloco 0: anexos (se houver), texto vazio
- Blocos seguintes: cada texto vira mensagem separada
- Delay de **1.2s** entre cada bloco enviado ao GHL → imita digitação humana

### 1.3 Saudação proativa (endpoint distinto)

Dois endpoints separados:
- `POST /webhook/message` — lead respondeu / mandou msg
- `POST /webhook/message/saudacao` — **dispara saudação inicial proativa**, antes do lead falar

Workflow do GHL chama `/saudacao` quando lead entra (form, lead vindo de portal etc). Body do payload carrega "Veículo de Interesse".

Saudação **determinística** (sem LLM):
- Com veículo: "Olá! 👋 Bem-vindo à AMC Veículos. Vi que você demonstrou interesse no {veículo} 🚗. Posso te passar mais informações sobre ele?"
- Sem veículo: "Olá! 👋 Bem-vindo à AMC Veículos. Como posso te ajudar hoje? Está procurando algum carro específico?"

### 1.4 Apresentação de veículos

Card padronizado com emojis (✨📅🕹️🛣️💰). O agente recebe **"Notas Invisíveis do Sistema"** com fatos crus do estoque e monta o card. Regras:
- Nunca repetir card de veículo já apresentado (referência por título).
- Máx 2-3 veículos por turno.
- Headline + ordenação são decididas pelo LLM com base no `VEHICLE_FOCUS` e perfil do lead.

### 1.5 Filtros via LLM planner

Para busca de estoque, em vez de extrair filtros via regex, **outro modelo LLM** (mesmo modelo, prompt diferente) converte texto livre do lead em JSON:
```json
{
  "modelo": "...", "tipo_veiculo": "suv|hatch|...",
  "faixa_preco": "...", "cambio": "Automático",
  "prefer": "TEXTO LIVRE em PT-BR", ...
}
```
O `prefer` aceita linguagem natural ("priorizar mais novo", "menos rodado") que outro LLM (o ranker) interpreta.

### 1.6 Idempotência e concorrência

- **Dedup por hash** `(session_id + body)` com TTL 8s — descarta reenvios.
- **Lock asyncio por `session_id`** — evita respostas duplicadas se chegarem 2 webhooks simultâneos da mesma conversa.

### 1.7 Tag obrigatória

`GHL_REQUIRED_TAG` no .env. Antes de processar, verifica se o contato tem essa tag via `has_tag()`. Comportamento:
- `True` → processa.
- `False` confirmado → ignora silenciosamente.
- `None` (erro na chamada) → processa mesmo assim (fail-open).

### 1.8 Persona Lucas e regras anti-eco

Prompt do Lucas tem **300+ linhas** com:
- Regra de Ouro #1: 1 pergunta por turno (com lista de palavras proibidas que normalmente introduzem 2ª pergunta).
- Regra de Ouro #2: anti-eco — proibido reafirmar o que o lead acabou de dizer ("Você já disse que...", "Como mencionou...").
- Whitelist explícita das 8 perguntas permitidas + blacklist do que NÃO perguntar (renda, profissão, opinião sobre preço etc).
- "Inteligência de nome" — se lead = "Lucas", ignora (conflito com persona).

### 1.9 Sanitizadores pós-LLM

Cadeia de pós-processamento da resposta do agente:
1. Remove markdown de imagem `![txt](url)`, links `[txt](url)`, URLs cruas.
2. Substitui `**negrito**` por `*negrito*` (formato WhatsApp).
3. **`review_and_rewrite`**: outro LLM revisor reescreve mantendo só 1 pergunta.
4. `_sanitize_agent_reply`: fallback regex que corta perguntas extras (cross-block).
5. Detecta padrões de erro de provedor ("you exceeded quota", "rate_limit") e troca por msg amigável.

### 1.10 Detalhes operacionais úteis

- `_clean_body` remove sufixo "Received on" que o GHL às vezes adiciona.
- Voice note returns "[Áudio recebido — contexto indisponível]" quando falha → não envia ao agente.
- Custom Value de estoque aceita tanto `vehicles` quanto `veiculos` como chave (compat).
- Saudação proativa **registra estado** (`greeting_vehicle`, `vehicle_focus_current`) antes do agente rodar.

---

## 2. Estado atual do nosso projeto

| Feature | amc-agno | Nosso projeto | Gap |
|---|---|---|---|
| Webhook payload normalizado | ✅ | ✅ | — |
| Cancel & restart por contato | ❌ (lock por sessão) | ✅ | — |
| Cursor por `dateAdded` | ❌ (hash dedup TTL) | ✅ | — |
| Transcrição de áudio | ✅ | ❌ | **FALTA** |
| Múltiplos blocos `|||` | ✅ | ❌ | **FALTA** |
| Saudação proativa endpoint | ✅ | ❌ | **FALTA** |
| Card de veículo padronizado | ✅ | ✅ (system prompt) | — |
| Filtros via LLM planner | ✅ | ❌ (filtros pydantic puros) | **FALTA** |
| Tag obrigatória `agente-ia` | ✅ | ❌ | **FALTA** |
| Anti-eco no prompt | parcial | parcial | melhorar |
| Sanitizadores pós-LLM | ✅ | ❌ | **FALTA** |
| Revisor LLM separado | ✅ | ❌ (validator regex) | **FALTA** |
| Voice note detection | ✅ | ❌ | **FALTA** |
| Saudação determinística | ✅ | ❌ (LLM gera) | **FALTA** |
| Persistência Agno | ✅ | ❌ (OpenAI direto + SQLite manual) | considerar |
| Conv lock + session lock | ✅ | ✅ (active_tasks dict) | — |
| Endereço proativo | ✅ | parcial | melhorar |

---

## 3. Plano concreto de aplicação

Priorizado por impacto vs esforço para o nosso MVP atual.

### 3.1 Sprint 11 — Transcrição de áudio (alta prioridade)

**Por quê:** WhatsApp brasileiro usa áudio em massa. Sem isso, leads que mandam áudio caem no fallback humano.

**Tasks:**
1. Adicionar `curl_cffi` ao `pyproject.toml` (precisa do bypass Cloudflare).
2. Criar `services/transcription.py` espelhando o amc-agno (já temos `OPENAI_KEY`).
3. No `app/orchestrator.py::_process_contact`, antes de filtrar inbound:
   - Para cada mensagem inbound nova, se `body == "> voice note <"` ou contiver attachment de áudio, chamar `transcrever_audio_ghl(url)`.
   - Substituir o `body` pela transcrição.
   - Logar a transcrição original para auditoria (tabela `webhook_events.metadata`).
4. Fallback: se transcrição falhar → "Recebi seu áudio mas não consegui transcrever. Pode me mandar por texto?"

**Validação:** mandar áudio pelo WhatsApp → bot responde considerando o conteúdo do áudio.

### 3.2 Sprint 12 — Envio em blocos com delay (média prioridade)

**Por quê:** mensagens longas em bloco único soam robóticas. Quebrar com pausas imita digitação.

**Tasks:**
1. Atualizar system prompt: permitir agente usar `|||` para separar blocos quando fizer sentido (card + comentário, por exemplo).
2. No `commit_turn` do orquestrador, antes do `send_message`:
   - `blocks = [b.strip() for b in resposta.split("|||") if b.strip()]`
   - Loop com `await asyncio.sleep(1.2)` entre cada bloco.
3. Tomar cuidado: durante o loop, **shield continua válido** (não cancelar no meio do envio).

**Validação:** mensagem do bot com card + pergunta chega em 2 mensagens separadas no WhatsApp.

### 3.3 Sprint 13 — Saudação proativa (alta prioridade — define a UX inicial)

**Por quê:** hoje quem inicia a conversa é o lead. Para leads vindos de portal/formulário, precisamos saudar antes — define UX premium e mostra que conhecemos o interesse.

**Tasks:**
1. Criar `POST /webhook/saudacao` no `app/main.py`.
2. Payload esperado (workflow do GHL configura):
   ```json
   {
     "contact_id": "...",
     "full_name": "...",
     "phone": "...",
     "Veículo de Interesse": "Renault Duster 2020"  // opcional
   }
   ```
3. Função `_build_greeting(nome, veiculo)`:
   - Com veículo: `"Olá, {nome}! Vi que você demonstrou interesse no {veículo}. Posso te passar as informações?"`
   - Sem veículo: `"Olá, {nome}! Pra começar, me conta: tem algum veículo específico em mente ou prefere uma sugestão?"`
4. **Saudação é determinística** (não passa pelo LLM) — mais rápido, sem custo, controlado.
5. Registra `LeadState` inicial com `veiculo_interesse=...` e `perguntas_feitas=[texto da saudação]`.
6. Persiste cursor com `last_message_date = now()` para que próximas msgs inbound do lead sejam processadas normalmente.
7. Envia via `ghl_client.send_message`.

**Validação:** workflow do GHL aciona o endpoint quando lead novo entra → ele recebe saudação no WhatsApp antes de mandar nada.

### 3.4 Sprint 14 — Filtros de estoque via LLM planner (média prioridade)

**Por quê:** hoje o LLM mapeia "uma SUV automática até 80k" diretamente nos parâmetros de `VehicleFilters`, mas não generaliza bem para frases ambíguas ("algo pra família", "carro pra trabalhar com fretes"). O planner em 2 etapas resolve.

**Tasks:**
1. Criar `services/inventory_planner.py` com função `plan_filters(texto_livre, contexto) -> dict`.
2. Usa `gpt-4o-mini` com prompt curto que devolve JSON `{marca, modelo, carroceria, faixa_preco, cambio, prefer, modo}`.
3. Adicionar tool `interpretar_busca_estoque` que o agente chama com texto livre → recebe filtros.
4. Aceitar campo `prefer` livre ("mais novo", "menos rodado") e implementar ranker simples por essas palavras-chave (ou outra LLM call).

**Validação:** "quero algo pra trabalhar com fretes" → planner detecta `carroceria=Picape, prefer="robustez"` → busca retorna Strada/S10/Toro.

### 3.5 Sprint 15 — Tag obrigatória + idempotência reforçada (rápido, defensivo)

**Tasks:**
1. Adicionar `GHL_REQUIRED_TAG=agente-ia` ao `.env`.
2. No webhook, antes de `schedule_processing`:
   - `tags = payload.get("tags", "")` (string separada por vírgula no GHL).
   - Se a tag obrigatória não está presente → ignora (`return 200 OK silencioso`).
   - Fail-open se não conseguir verificar (já temos a tag no próprio payload — sem chamada extra).
3. Dedup por hash `(contact_id + message_body)` com TTL 8s em memória — complementa o cursor para casos em que workflow dispara webhook duplicado em <1s.

**Validação:** lead sem tag `agente-ia` manda msg → bot não responde, log silencioso.

### 3.6 Sprint 16 — Revisor LLM + sanitizadores (qualidade)

**Por quê:** hoje o validator é regex puro. Quando bloqueia, o re-prompt é grosseiro ("refaça respeitando as regras"). Um revisor LLM dedicado reescreve cirurgicamente.

**Tasks:**
1. Criar `validators/reply_reviewer.py`:
   - Recebe texto da resposta + lista de regras violadas.
   - LLM dedicado (`gpt-4o-mini`, temp 0) reescreve mantendo o conteúdo mas cortando a 2ª pergunta, removendo eco etc.
2. Plugar antes do validator regex: revisor → validator → fallback.
3. Adicionar sanitizers menores:
   - `**negrito** → *negrito*`
   - Remove `![alt](url)` e URLs cruas inventadas.
   - Remove sufixo "Received on" se aparecer.
4. Detectar padrões de erro de provedor ("quota exceeded", "rate_limit") na resposta → troca por "Tive uma instabilidade, manda de novo num instante?".

**Validação:** forçar resposta com 2 perguntas → revisor LLM corta a 2ª antes do validator entrar.

### 3.7 Sprint 17 — Refinar persona/prompt (qualidade)

**Por quê:** nosso prompt tem ~50 linhas. O amc-agno tem 300+. A diferença é a quantidade de **anti-padrões explicitados**.

**Tasks (incrementais no `system_prompt.md`):**
1. **Anti-eco explícito:** listar 8-10 frases proibidas que reafirmam o que lead disse ("Você já disse...", "Como mencionou...").
2. **Whitelist de perguntas** das 6 intenções (já temos a lista de campos, formalizar como whitelist).
3. **Blacklist de perguntas:** renda, profissão (exceto fluxo financiamento), opinião sobre preço, "o que valoriza num carro", etc.
4. **Hierarquia de resposta:** responder dúvida do lead → comentário curto → próxima pergunta da fila (1 por turno).
5. **Leitura contextual:** se lead diz "é meu primeiro carro" → marca `intencao=compra` direto, NÃO pergunta troca.
6. **Sinais de visita:** "qual o endereço?", "vou passar aí" → propõe agendamento + endereço na mesma msg.
7. **Endereço proativo:** quando entrar em modo agendamento, incluir endereço sempre.

### 3.8 Sprint 18 — Agno SDK (opcional, refactor)

**Por quê:** amc-agno usa Agno como runtime. Nosso projeto começou com OpenAI direto. Vale migrar?

**Trade-off:**
- ✅ Agno traz session persistence pronto, `add_history_to_context`, `num_history_runs`, db SqliteDb integrado.
- ✅ Tools mais limpas (decoradores Python).
- ❌ Refactor de Sprint 8 inteira (`agent/breno_agent.py`).
- ❌ Hoje nosso loop function-calling funciona bem.

**Recomendação:** **adiar**. Só migrar se a sessão persistente do Agno trouxer melhoria mensurável. Nosso `LeadState` em SQLite já cobre o caso de uso.

---

## 4. Ordem sugerida de execução

```
Sprint 11 (transcrição áudio)         ← bloqueia atendimento real, alta prioridade
Sprint 13 (saudação proativa)          ← define UX inicial premium
Sprint 12 (envio em blocos)            ← qualidade percebida
Sprint 15 (tag obrigatória + dedup)    ← defensivo, rápido
Sprint 17 (refinar prompt)             ← qualidade incremental
Sprint 14 (LLM planner estoque)        ← amplia recall de busca
Sprint 16 (revisor LLM)                ← qualidade final
Sprint 18 (Agno migration)             ← adiar até decisão
```

Tempo estimado p/ Sprints 11-17: **~5-8 dias** focado.

---

## 5. Variáveis novas no `.env`

```
# Tag obrigatória (Sprint 15)
GHL_REQUIRED_TAG=agente-ia

# Whisper (Sprint 11) — reaproveita OPENAI_KEY
WHISPER_MODEL=whisper-1

# Revisor LLM (Sprint 16) — pode ser modelo separado
REVIEWER_MODEL=gpt-4o-mini

# Saudação proativa (Sprint 13)
SAUDACAO_PROATIVA_HABILITADA=true
```

---

## 6. Endpoints novos esperados

| Sprint | Endpoint | Descrição |
|---|---|---|
| 13 | `POST /webhook/saudacao` | Saudação proativa quando workflow do GHL aciona (form, lead novo) |
| 11 | (interno) `services/transcription.py::transcrever_audio_ghl(url)` | Function call interna |
| 12 | (interno) `commit_turn` divide por `\|\|\|` | Sem endpoint novo |
| 15 | `POST /webhook/inbound` (mod) | Adiciona check de tag obrigatória |

---

## 7. Riscos

- **`curl_cffi`** pode dar pau em ARM Mac — testar antes.
- **Whisper custa $0.006/min** — bot que recebe muito áudio acumula custo.
- **Saudação proativa duplicada**: se workflow disparar 2x, dois "olá" diferentes — precisa lock também aqui (mesma estratégia do inbound).
- **Tag obrigatória** corta leads novos que ainda não receberam tag — workflow precisa aplicar `agente-ia` ANTES de chamar webhook.
- **Filtros via LLM** adiciona 1 chamada por turno → +latência e +custo. Avaliar se vale.

---

## 8. O que NÃO copiar do amc-agno

- **Anti-loop excessivo no prompt**: 300 linhas é muito. Manter ~80-100, focando nas Regras de Ouro principais.
- **"Inteligência de nome=Lucas"**: irrelevante (nossa persona não tem nome próprio fixo, gateway prefixa o vendedor).
- **`SAUDACAO_PROATIVA_HABILITADA` global**: complexidade que não precisamos no MVP.
- **`registrar_qualificacao` separado**: nosso `LeadState` + extractor + flows já cobre o mesmo papel sem duplicar.
