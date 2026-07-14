# Sprints — Agente Breno / Rafael Veículos

> Plano operacional até o MVP funcional: webhook (via ngrok) → Agno + OpenAI → resposta via GHL Send Message (SMS).
>
> Fontes: `planning/prd-tecnico.md`, `planning/plano-desenvolvimento.md`, `skill-framework.md`, `skill-crm.md`, `fluxo-qualificacao.md`.

---

## Stack confirmada

| Camada | Tecnologia |
|--------|-----------|
| Runtime do agente | **Agno SDK** com provider **OpenAI** |
| Modelo | `gpt-4o-mini` |
| Server HTTP | FastAPI + Uvicorn |
| Túnel dev | ngrok |
| DB local | **SQLite** (`./data/agent.db`) |
| CRM | **GoHighLevel (LeadConnector)** — auth via **Private Integration Token** |
| Canal MVP | **SMS (via WhatsApp Gateway custom)** — envio com `POST /conversations/messages` body `{"type":"SMS",...}`. GHL roteia automaticamente pelo provider custom `67ad23a0cf352d8f5809f0ca` e entrega como WhatsApp para o lead. **Testado e confirmado** (status `read` no GHL). `type=WhatsApp` falha porque o WA Business oficial não está configurado. |
| Estoque | **Custom Value** GHL `bNpPQBRZFzOLcsVuKyqG` — JSON com `vehicles[]` (AutoCerto) |
| FAQ | **Custom Value** GHL `hOoWApLvmscPLxVz5NeO` — YAML com 69 Q&A |
| Persona | **Breno Dias Prado Pereira** (vendedor real na location, userId `R6lDstvTelpFlTw0GQZN`) |

---

## Credenciais e configs no `.env` (preenchidas após auditoria real da API GHL)

```
# Auth
PIT_TOKEN=pit-6fe22cba-9658-411a-b9f8-40f00396d95c
LOCATION_ID=dizaHgJgePGD6QT8yHHj
GHL_BASE_URL=https://services.leadconnectorhq.com
GHL_API_VERSION=2021-07-28

# Custom Values (CV) — confirmado: NÃO são Custom Fields, são Custom Values
CV_ESTOQUE_ID=bNpPQBRZFzOLcsVuKyqG       # "Estoque AutoCerto - Rafael Veículos"
CV_FAQ_ID=hOoWApLvmscPLxVz5NeO            # "FAQ"

# Pipeline "Vendas"
PIPELINE_ID_VENDAS=LaNz1eYSXiYNWHH997tg
STAGE_NOVO_CONTATO=123843dc-a9b8-47a5-839a-9cafdedb0efa
STAGE_EM_NEGOCIACAO=12b85a8b-141c-4b00-8131-217ecdb55fa6
STAGE_EM_PREPARACAO=6373a783-97c1-4487-87da-b3bc44a9bf05
STAGE_SEM_RETORNO=2ff5f75b-2ec6-4559-9e1f-62dfb1fbbe36
STAGE_VENDA_CONCLUIDA=53bd65a6-995c-471a-8c39-52da92474a84

# Vendedor padrão (Breno)
DEFAULT_SELLER_USER_ID=R6lDstvTelpFlTw0GQZN
CALENDAR_ID_BRENO=MGiEG79XIpaLZnnLOTKP

# OpenAI
OPENAI_KEY=sk-proj-...
OPENAI_MODEL=gpt-4o-mini

# Canal (travado: SMS)
DEFAULT_MESSAGE_TYPE=SMS

# Server / DB
APP_PORT=8000
DATABASE_URL=sqlite:///./data/agent.db
GRACE_SECONDS=2
MAX_RESTART_WINDOW=30

# Ngrok (pendente)
NGROK_AUTHTOKEN=
NGROK_DOMAIN=
```

### Mapeamento de stages (confirmado via API)

A pipeline "Vendas" existente tem 5 stages — **não existem** stages tipo "Qualificado" ou "Aguardando Vendedor**. Mapeamento decidido para o MVP:

| Evento | Stage usado |
|---|---|
| Lead novo entra no agente | `Novo contato` |
| Lead qualificado / handoff p/ vendedor | `Em negociação` |
| Lead não responde por 24h | `Sem retorno` |
| Não usados no MVP | `Em preparação`, `Venda concluída` |

### Tags existentes na sub-account

Já criadas: `ficha-negativada`, `follow-up`, `high priority`, `vendendo`, `warm lead`.

**A criar na Sprint 6** (via `POST /locations/:locationId/tags` ou UI):
- `agente-ia` — todo contato tocado pelo bot
- `aguardando-vendedor` — handoff acionado
- `lead-qualificado` — checklist completo
- `interesse-financiamento` — intenção 03
- `interesse-troca` — intenção 02
- `troco-na-troca-prioritario` — intenção 06 (prioritária)
- `agendamento-solicitado` — lead pediu visita

### Credenciais/configs ainda pendentes

| Item | Quando precisa | Como obter |
|------|----------------|------------|
| `NGROK_AUTHTOKEN` | Sprint 2 | `ngrok.com/dashboard` → Your Authtoken |
| ~~Número Twilio SMS~~ | — | **N/A. Canal real é WhatsApp Gateway, confirmado via API.** |
| Webhook subscription via **Workflow "Mensagem Recebida"** (id `bae7ba4f-9896-4039-9cb9-f2a4a3fa9bc7`) | Sprint 2 | Já configurado ✅ — payload capturado e mapeado em `data/webhook_dumps/20260520T002602_*.json` |
| **Criar 7 tags faltantes** | Sprint 6 | API ou UI da sub-account. |

---

## Visão de sprints (10 sprints, ~6 semanas)

```
Sprint 1: Setup + skeleton                          (2-3 dias)
Sprint 2: Webhook + ngrok + cancel&restart           (3 dias)
Sprint 3: CRM client GHL (contatos/conversas/SMS)    (3-4 dias)
Sprint 4: Estoque via Custom Field GHL               (3 dias)   ← mexer no estoque
Sprint 5: FAQ via Custom Value GHL                   (2 dias)   ← mexer no FAQ
Sprint 6: Tags / Notas / Oportunidades / Handoff     (2-3 dias)
Sprint 7: Fluxo de qualificação obrigatório (Breno)  (4-5 dias) ← fluxo de qualificação
Sprint 8: Agente Agno+OpenAI + tools                 (3-4 dias)
Sprint 9: Validator + observability                  (2 dias)
Sprint 10: Testes end-to-end + hardening             (3 dias)
```

---

## Sprint 1 — Setup + skeleton

**Objetivo:** repositório inicializado, deps instaladas, server "hello world" em `/healthz`.

**Pré-requisitos:** Python 3.11+, `OPENAI_KEY`, `PIT_TOKEN`, `LOCATION_ID` (já no `.env`).

**Entregas:**
- `pyproject.toml` com: `agno`, `openai`, `fastapi`, `uvicorn[standard]`, `httpx`, `pydantic-settings`, `sqlalchemy`, `aiosqlite`, `loguru`, `python-dotenv`, `pytest`, `pytest-asyncio`.
- Estrutura conforme PRD §18 (adaptada):
  ```
  app/
    main.py          # FastAPI app + lifespan
    config.py        # Settings (pydantic-settings, lê .env)
    logging_setup.py
  agent/
  tools/
  qualification/
  state/
  services/
    ghl_client.py
  storage/
    db.py            # SQLite engine
    models.py        # SQLAlchemy
    repositories/
  validators/
  observability/
  data/              # diretório do agent.db
  tests/
  ```
- `config.Settings` carrega TODAS as vars do `.env`. Falha rápida (`raise`) se faltar `PIT_TOKEN`, `LOCATION_ID`, `OPENAI_KEY`.
- `GET /healthz` → `{"ok": true, "version": "..."}`.
- README curto com `uvicorn app.main:app --reload --port 8000`.

**Validação:** `curl localhost:8000/healthz` retorna 200; print das settings (sem vazar secrets) na inicialização.

---

## Sprint 2 — Webhook + cancel&restart

**Objetivo:** receber webhook do GHL Workflow "Mensagem Recebida" e disparar processamento com cancel & restart.

**Schema REAL do payload** (confirmado via captura em `data/webhook_dumps/`):
```json
{
  "contact_id": "y6aGntqSrcPdTsH2mzlF",
  "first_name": "Raul",
  "last_name": "Behnke",
  "full_name": "Raul Behnke",
  "phone": "+5547997684618",
  "tags": "agent-ia",
  "country": "BR",
  "date_created": "2026-03-13T10:42:51.375Z",
  "contact_type": "lead",
  "location": { "id": "dizaHgJgePGD6QT8yHHj", "name": "Rafael veículos", ... },
  "user": { "firstName": "Lucas", "lastName": "Tavares", ... },
  "message": { "type": 20, "body": "Boa noite" },
  "workflow": { "id": "bae7ba4f-9896-4039-9cb9-f2a4a3fa9bc7", "name": "Mensagem Recebida" },
  "triggerData": {},
  "customData": {}
}
```

**Campos AUSENTES no payload do workflow** (resolvidos via API no orquestrador):
- `conversationId` → `GET /conversations/search?locationId=&contactId=`
- `messageId` → `GET /conversations/{convId}/messages?limit=1` (pega o `id` da última inbound)
- `direction` → mesma chamada (filtrar `direction=inbound`)
- `dateAdded` → mesma chamada

**Pré-requisitos:**
- Workflow no GHL já está configurado e ativo ✅
- ngrok local rodando (token entra depois, quando subdomínio reservado for ativado)

**Entregas:**

### 2.1 Endpoint produtivo
Substitui o stub de captura por `POST /webhook/inbound`:
1. Valida `location.id == LOCATION_ID` (rejeita 403 se não bater).
2. Extrai `contact_id`, `message.body`, `phone`, `full_name`.
3. Despacha `process_contact(contact_id)` como background task.
4. Retorna `200 OK` imediato.

### 2.2 Cancel & restart
```python
active_tasks: dict[str, asyncio.Task] = {}
first_seen: dict[str, float] = {}

# ao receber webhook:
prev = active_tasks.get(contact_id)
if prev and not prev.done():
    prev.cancel()
first_seen.setdefault(contact_id, time.time())
forced = (time.time() - first_seen[contact_id]) > MAX_RESTART_WINDOW
active_tasks[contact_id] = asyncio.create_task(process_contact(contact_id, forced))
```

### 2.3 Resolver IDs ausentes na task
```python
async def process_contact(contact_id, forced=False):
    if not forced:
        await asyncio.sleep(GRACE_SECONDS)
    convs = await ghl.search_conversations(contact_id=contact_id)
    conversation_id = convs[0]["id"]
    msgs = await ghl.get_messages(conversation_id, limit=20)
    cursor = db.get_cursor(contact_id)
    new_msgs = [m for m in msgs if m["direction"]=="inbound" and m["dateAdded"] > cursor]
    if not new_msgs: return
    turno = "\n".join(m["body"] for m in reversed(new_msgs))
    # ... orquestrador, agente, validator, envio ...
    await asyncio.shield(commit(contact_id, response, new_msgs[0]["dateAdded"]))
```

### 2.4 Cursor de idempotência
Tabela SQLite `conversation_cursor`:
```sql
CREATE TABLE conversation_cursor (
  contact_id TEXT PRIMARY KEY,
  last_message_id TEXT NOT NULL,
  last_message_date TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
```
Cursor é por `dateAdded` (string ISO) — comparação lexicográfica funciona em ISO 8601.

**Validação:**
- 3 webhooks reais em rajada (você envia 3 msgs WhatsApp em ~5s) → log mostra 2 cancels + 1 commit.
- Webhook duplicado (mesma `message.body` simulando retry) → segundo passa pelo cursor sem reprocessar.
- ngrok público continua respondendo no payload real.

---

## Sprint 3 — CRM Client GHL (contatos / conversas / SMS)

**Objetivo:** wrapper HTTP completo para os endpoints mínimos do MVP.

**Pré-requisitos:** `PIT_TOKEN` válido com escopos: `contacts.readonly`, `contacts.write`, `conversations.readonly`, `conversations.write`, `conversations/message.write`, `locations/customFields.readonly`, `locations/customValues.readonly`.

⚠️ **Confirmar escopos do PIT antes de começar.** Se algum endpoint der `401`/`403`, regenerar o token com os escopos corretos via UI da sub-account.

**Entregas:** `services/ghl_client.py` com:
```python
class GHLClient:
    async def get_contact(contact_id) -> dict
    async def search_contacts(query: dict) -> list[dict]
    async def upsert_contact(payload: dict) -> dict
    async def add_tags(contact_id, tags: list[str]) -> dict
    async def remove_tags(contact_id, tags: list[str]) -> dict
    async def create_note(contact_id, body: str) -> dict
    async def get_conversation_messages(conversation_id, limit=50) -> list[dict]
    async def send_message(contact_id, conversation_id, body, type="SMS") -> dict
    async def get_custom_field(field_id) -> dict          # schema
    async def get_custom_field_value(contact_id, field_id) -> Any
    async def get_custom_values(location_id) -> list[dict]
```

- Headers padrão:
  ```
  Authorization: Bearer {PIT_TOKEN}
  Version: 2021-07-28
  Content-Type: application/json
  ```
- Retry com tenacity em `5xx` e timeout (3 tentativas, backoff 0.5/1/2s).
- Rate limit guard: respeitar `X-RateLimit-Remaining`/`Retry-After`.
- Erros 4xx → exception específica (`GHLClientError`) com payload de resposta.
- Logger estruturado: `lead_id, contact_id, conversation_id, endpoint, status, latency_ms`.

**Validação manual (não automatizar com dados reais):**
- `get_contact` em contato real da sub → retorna 200.
- `get_conversation_messages` → traz histórico.
- `send_message` (em ambiente de teste!) → mensagem chega no número.
- Testes unitários com httpx MockTransport para cobertura de schema.

---

## Sprint 4 — Estoque via Custom Value GHL  🚗

**Objetivo:** ler o Custom Value "Estoque AutoCerto - Rafael Veículos" e expor busca estruturada.

**Schema real confirmado** (28 veículos hoje, fonte: AutoCerto):
```json
{
  "vehicles": [
    {
      "external_id": "4724303",
      "titulo": "CHEVROLET CELTA 1.0 MPFI LIFE 8V FLEX 2P MANUAL",
      "marca": "CHEVROLET",
      "modelo": "CELTA",
      "versao": "1.0 MPFI LIFE 8V FLEX 2P MANUAL",
      "ano": 2011,
      "preco": 25900,
      "quilometragem": 199000,
      "cambio": "Manual",
      "imagens": ["https://autocerto.com/fotos/7079/4724303/1.jpg", ...]
    }
  ]
}
```

**⚠️ Campos do PRD que NÃO existem no payload real:** `cor`, `categoria` (SUV/sedan/etc), `link_publico`, `combustivel`. A tool de estoque do MVP só pode filtrar pelos campos disponíveis. Categoria pode ser inferida heuristicamente por modelo (mapa estático opcional), mas sem garantia.

**Endpoint para ler:**
```
GET /locations/{LOCATION_ID}/customValues/{CV_ESTOQUE_ID}
```
Retorna `{customValue: {id, name, value: "<json-string>"}}`. **Atenção:** o JSON real está dentro de `value` como string — precisa `json.loads()` após pegar.

**Entregas:**
- `services/inventory_service.py`:
  ```python
  class Vehicle(BaseModel):
      external_id: str
      titulo: str
      marca: str
      modelo: str
      versao: str
      ano: int
      preco: float
      quilometragem: int
      cambio: Literal["Manual", "Automático", "CVT", "Automatizado"] | str
      imagens: list[str]

  class InventoryService:
      async def reload() -> None                 # GET no CV, parse, cache
      def list_all() -> list[Vehicle]
      def search(filters: VehicleFilters) -> SearchResult
      def get_by_external_id(eid) -> Vehicle | None
  ```
- Cache em memória, TTL 5min. Re-fetch lazy ou via endpoint admin `/admin/reload-inventory`.
- Tool Agno `consultar_estoque` (input: filtros; output: `{encontrou, veiculos, alternativas}`).
- Filtros suportados: `marca`, `modelo`, `ano_minimo`, `ano_maximo`, `preco_maximo`, `cambio`, `km_maximo`.
- Ordenação default: mais barato primeiro quando não há filtro de preço; mais novo primeiro com filtro de preço.
- Regra rígida (validador Sprint 9): bot nunca afirma preço/ano/km sem chamada bem-sucedida desta tool.

**Validação:**
- `list_all()` retorna 28 veículos (número atual; verificar dia do teste).
- Filtro `preco_maximo=30000` retorna apenas o Celta `25900`.
- Busca `marca=CHEVROLET` retorna pelo menos Celta + 2 Montanas.
- Veículo inexistente → `encontrou=false, alternativas=[]`.

---

## Sprint 5 — FAQ via Custom Value GHL  📘

**Objetivo:** ler Custom Value `hOoWApLvmscPLxVz5NeO` ("FAQ") e responder dúvidas.

**Schema real confirmado** — YAML serializado como string. Estrutura:
```yaml
source: "FAQ Rafael Veiculos"
updatedAt: "2026-04-28T18:28:24.613Z"
totalQuestions: 69
answeredQuestions: 69
responses:
  - id: "01"
    question: "Qual é o horário de atendimento da loja?"
    answer: "8:30 HRS AS 18:30 HRS"
  - id: "02"
    question: "Vocês atendem aos sábados?"
    answer: |
      SIM 
      8:30 HRS AS 12:30 HRS
  # ... 69 itens no total
```

**Tamanho total:** ~9.6 KB, 69 Q&A. **Decisão:** com esse volume pequeno, **não vale embeddings**. Vai-se de keyword/fuzzy match + reranking opcional pelo LLM. Mais rápido, mais barato, mais determinístico.

**Observações do conteúdo real:**
- Respostas em CAIXA ALTA na maioria dos casos. O agente deve **normalizar para tom da loja** (cordial, frases naturais) antes de enviar — não copiar literal.
- Algumas respostas têm contradições potenciais com `fluxo-qualificacao.md` (ex: id 10 cita "BRENO DIAS PRADO PEREIRA" como atendente — alinhado com persona ✅).
- Não há categorias estruturadas dentro do YAML — só `id, question, answer`. As 8 categorias do `fluxo-qualificacao.md` §9 são uma taxonomia externa, não estão no payload.

**Entregas:**
- `services/faq_service.py`:
  ```python
  class FAQItem(BaseModel):
      id: str
      question: str
      answer: str

  class FAQService:
      async def reload() -> None                 # GET CV, yaml.safe_load(value)
      def search(query: str, top_k: int = 3) -> list[FAQItem]
      def get_by_id(faq_id: str) -> FAQItem | None
  ```
- Parser: `PyYAML` (adicionar dep). Cache 10min.
- Busca: TF-IDF simples ou rapidfuzz por similaridade na pergunta. Threshold de score; abaixo do threshold → fallback humano.
- Tool Agno `consultar_faq` (input: `{pergunta, contexto}`; output: `{encontrou, resposta_normalizada, faq_id, score, precisa_humano}`).
- **Pós-processamento de tom:** prompt curto no agente para reformular a `answer` (sair do CAPS LOCK) preservando o conteúdo factual.
- Fallback obrigatório: score baixo → resposta "vou confirmar com o consultor" + `precisa_humano=true`.

**Validação:**
- "Qual o horário?" → match no id 01.
- "Vocês abrem sábado?" → id 02.
- "Onde fica a loja?" → id 04 (endereço).
- "Vocês têm Ford Ka?" → score baixo → fallback (essa é pergunta de estoque, não FAQ).
- Resposta final ao lead não vem em CAPS LOCK.

---

## Sprint 6 — Tags / Notas / Oportunidades / Handoff

**Objetivo:** registrar efeitos no CRM (tags, notas, pipeline) e implementar escalonamento.

**Pré-requisitos já confirmados** (no `.env`):
- `PIPELINE_ID_VENDAS=LaNz1eYSXiYNWHH997tg`
- `STAGE_NOVO_CONTATO=123843dc-a9b8-47a5-839a-9cafdedb0efa`
- `STAGE_EM_NEGOCIACAO=12b85a8b-141c-4b00-8131-217ecdb55fa6` (usado p/ handoff)
- `DEFAULT_SELLER_USER_ID=R6lDstvTelpFlTw0GQZN` (Breno)

**Mapeamento de eventos → ações no CRM:**

| Evento | Tag | Stage opportunity |
|---|---|---|
| Primeiro contato do bot | `agente-ia` | `Novo contato` |
| Intenção troco-na-troca | `agente-ia` + `troco-na-troca-prioritario` | `Em negociação` (handoff imediato) |
| Intenção troca | `interesse-troca` | mantém |
| Intenção financiamento | `interesse-financiamento` | mantém |
| Lead pede agendamento | `agendamento-solicitado` | mantém |
| Checklist completo / handoff | `lead-qualificado` + `aguardando-vendedor` | `Em negociação` |

**Entregas:**

### 6.1 Criação prévia das 7 tags
Script `scripts/setup_tags.py` (idempotente): chama `POST /locations/{LOCATION_ID}/tags` para cada tag faltante. Roda uma vez no setup.

### 6.2 Extensão do `GHLClient`
```python
async def upsert_opportunity(payload) -> dict
async def search_opportunities(query) -> list[dict]
async def move_opportunity_stage(opp_id, stage_id) -> dict
```

### 6.3 Tools Agno
- `registrar_nota_crm(contact_id, body)` → `POST /contacts/{id}/notes`
- `aplicar_tag(contact_id, tag)` → `POST /contacts/{id}/tags`
- `escalar_para_vendedor(contact_id, motivo, intencao)`:
  1. Aplica `aguardando-vendedor` + `lead-qualificado`
  2. Cria/atualiza opportunity em `Em negociação` com `assignedTo=DEFAULT_SELLER_USER_ID`
  3. Cria nota com template abaixo
  4. Marca `LeadState.handoff_done=true`

### 6.4 Template de nota (formato fixo)
```
[BOT BRENO] Resumo do atendimento

Nome: <state.nome>
Telefone: <state.telefone>
Veículo de interesse: <state.veiculo_interesse>
Intenção: <01-Compra | 02-Troca | 03-Financiamento | 04-Cartão | 05-Consórcio | 06-Troco-na-Troca>

Dados coletados:
<bloco condicional por intenção — só os campos que foram preenchidos>

Preferência: <loja | sms>
Agendamento: <dia + horário ou "não solicitado">
Prioridade: <ALTA se troco-na-troca, senão NORMAL>

Motivo do handoff: <state.handoff_motivo>
Última mensagem do lead: "<texto>"
```

**Validação:**
- Acionar handoff de teste em contato real (sub de teste) → conferir tag, nota e opportunity no UI do GHL.
- Intenção troco-na-troca dispara handoff sem coletar mais campos.
- Tags duplicadas não geram erro (idempotência).

---

## Sprint 7 — Fluxo de qualificação obrigatório (Breno)  📋

**Objetivo:** implementar o controlador de fluxo do backend conforme `fluxo-qualificacao.md`.

**Esta é a sprint mais sensível.** O modelo NÃO decide o que perguntar; o backend decide.

**Entregas:**

### 7.1 Modelagem de estado
`state/lead_state.py`:
```python
class LeadState:
    contact_id: str
    nome: str | None
    telefone_confirmado: bool
    veiculo_interesse: str | None
    intencao: Literal["compra","troca","financiamento","cartao","consorcio","troco_na_troca"] | None
    # Compra
    metodo_negociacao: str | None
    motivacao: str | None
    preferencia_atendimento: Literal["loja","whatsapp"] | None
    # Troca
    troca_modelo: str | None
    troca_ano: int | None
    troca_km: int | None
    troca_status: Literal["quitado","financiado"] | None
    # Financiamento (dados sensíveis — apenas após autorização)
    fin_possui_cnh: bool | None
    fin_nome_completo: str | None
    fin_cpf: str | None
    fin_data_nascimento: str | None
    fin_email: str | None
    fin_local_trabalho: str | None
    fin_profissao: str | None
    fin_endereco: str | None
    fin_nome_mae: str | None
    fin_entrada: float | None
    fin_parcela_pretendida: float | None
    # Consórcio
    consorcio_contemplado: bool | None
    # Visita
    visita_dia: str | None
    visita_horario: str | None
    handoff_done: bool
    handoff_motivo: str | None
```

### 7.2 Máquina de campos pendentes
`qualification/flows.py` — função `proximo_campo(state) -> CampoPendente`:
- Etapa comum primeiro: `nome → telefone_confirmado → veiculo_interesse → intencao`
- Depois ramifica conforme `intencao` (regras 5.1 a 5.6 do doc)
- **Atalho prioritário:** se `intencao == "troco_na_troca"` → `handoff_done` imediato, sem coletar mais nada

### 7.3 Extrator estruturado
`qualification/extractor.py`:
- Função `extract_fields(turno_concatenado, state_atual) -> dict` usa OpenAI com `response_format=json_schema` (schema espelhando `LeadState`).
- Aceita respostas fora de ordem (PRD §6).
- Confirmação de dados sensíveis: extrator marca `pendente_confirmacao=true` para CPF/telefone até o lead validar.

### 7.4 Pre-response analysis
`qualification/pre_response_analysis.py` (conforme PRD §7):
- Input: `lead_state`, `historico_resumido`, `ultima_janela_concatenada`
- Output:
  ```json
  {
    "lead_state": {...},
    "campos_preenchidos": [...],
    "campos_pendentes": [...],
    "proxima_pergunta_permitida": "...",
    "nao_repetir": [...],
    "deve_escalar": bool,
    "motivo_escalar": "...",
    "intencao_detectada": "..."
  }
  ```

### 7.5 Repetition guard
`qualification/repetition_guard.py`:
- Varre histórico do CRM, identifica perguntas já feitas por Breno
- Bloqueia nova pergunta se campo já foi respondido

**Validação (cenários do PRD §22 + fluxo-qualificacao.md):**
- "Quero financiar um Civic" → bot pede nome, NÃO pede CPF antes da hora.
- "Sou João, tel 47999..." em uma única msg → backend marca nome+telefone, próxima pergunta é veículo.
- "Troco meu Gol no Civic" → intenção=troca, próxima pergunta é modelo/ano/km.
- "Quero trocar e tem troco" → intenção=troco_na_troca, escala imediato.
- Lead já disse o ano da troca → bot não pergunta de novo.

---

## Sprint 8 — Agente Agno + OpenAI + tools

**Objetivo:** plugar tudo: Agno como runtime, tools registradas, system prompt, contexto dinâmico.

**Entregas:**
- `agent/breno_agent.py`:
  ```python
  from agno.agent import Agent
  from agno.models.openai import OpenAIChat

  agent = Agent(
      model=OpenAIChat(id="gpt-4o-mini", api_key=settings.OPENAI_KEY),
      tools=[consultar_estoque, consultar_faq, registrar_nota_crm,
             aplicar_tag, escalar_para_vendedor],
      instructions=SYSTEM_PROMPT,
      session_id_generator=lambda ctx: ctx.dependencies["contact_id"],
      db=SqliteDb(db_file="./data/agent.db"),
      add_history_to_context=True,
      num_history_runs=10,
  )
  ```
- `agent/prompts/system_prompt.md` — persona Breno conforme `fluxo-qualificacao.md` §1-2:
  - "Você é Breno, atendente da Rafael Veículos"
  - Regras do PRD §11 + §2 do fluxo
  - Tom cordial, sem gírias, sem emojis excessivos
  - **NUNCA** prometer valores/taxas/descontos
  - **NUNCA** dar valor estimado de troca (avaliação é presencial)
- Contexto dinâmico injetado por turno (PRD §12) — montado pelo `pre_response_analysis`.
- Orquestrador `app/orchestrator.py`:
  ```python
  async def run_turn(contact_id):
      # 1. fetch conversa do GHL (sprint 3)
      # 2. filtra msgs novas (cursor por contact_id)
      # 3. concatena turno
      # 4. carrega LeadState do SQLite
      # 5. pre_response_analysis (sprint 7)
      # 6. agno.run() com contexto montado
      # 7. validator (sprint 9)
      # 8. shield: ghl.send_message + persistir cursor + handoff effects
  ```

**Validação:**
- Lead novo manda "oi" → Breno se apresenta e pergunta o nome.
- Lead pede fotos → tool de estoque é chamada, resposta cita fotos reais.
- Lead pede vendedor → handoff imediato sem mais perguntas.

---

## Sprint 9 — Validator + observability

**Objetivo:** validador pré-envio e métricas básicas.

**Entregas:**
- `validators/response_validator.py` (PRD §13):
  - Bloqueia >1 pergunta na mesma msg
  - Bloqueia menção a preço/ano/km sem `tool_call` de `consultar_estoque` no run
  - Bloqueia repetição (cruza com `nao_repetir`)
  - Bloqueia promessa de taxa/aprovação de financiamento (regex de termos sensíveis)
  - Bloqueia "vou enviar foto" se a tool de fotos não foi chamada/teve sucesso
- Re-prompt: até 2 tentativas com motivo do bloqueio; depois força handoff.
- `observability/`:
  - Logs estruturados JSON (`loguru` com sink customizado)
  - Métricas em tabela SQLite `agent_runs`: `run_id, contact_id, latency_ms, tokens_in, tokens_out, tool_calls_count, validator_blocks, status`
  - Endpoint `GET /metrics` (somente local, sem auth) com agregações.

**Validação:**
- Tentar forçar bot a inventar preço → validador bloqueia.
- Tentar forçar 2 perguntas → validador bloqueia.

---

## Sprint 10 — Testes end-to-end + hardening

**Objetivo:** rodar conversas completas via ngrok com número real, ajustar.

**Pré-requisitos:**
- Número Twilio SMS ativo na sub-account
- Webhook do GHL apontando para URL ngrok (`Inbound Message` event)
- Lead/contato de teste com telefone real seu

**Cenários obrigatórios:**
1. Lead manda "oi" → apresentação + pergunta nome (Breno).
2. Lead manda 3 msgs em rajada → cancel & restart funciona, uma única resposta.
3. Fluxo completo de compra → todos os campos coletados → handoff com nota correta.
4. Fluxo de troca → coleta modelo/ano/km/status → escala.
5. Fluxo de financiamento → coleta dados sensíveis em ordem, com confirmação.
6. Fluxo "troco na troca" → handoff imediato, tag prioritária.
7. Lead pede preço de carro que não está no estoque → resposta natural sem invenção.
8. Lead pergunta sobre garantia → FAQ responde corretamente.
9. Lead pede para falar com humano → handoff imediato.
10. Lead manda mensagem ambígua → bot pergunta de forma curta e não-formulário.

**Hardening:**
- Dead-letter para webhooks que falharem 3x.
- Backup automático do `agent.db` (cron simples).
- Doc `README.md` final com: como rodar, como configurar webhook no GHL, como rotacionar PIT.

---

## Resumo de "quando mexer em quê"

| Tema | Sprint | Status |
|------|--------|--------|
| **Estoque** (Custom Value AutoCerto) | Sprint 4 | Schema confirmado ✅ |
| **FAQ** (Custom Value YAML 69 Q&A) | Sprint 5 | Schema confirmado ✅ |
| **Fluxo de qualificação** (6 intenções) | Sprint 7 | Doc OK ✅ |
| Handoff / Pipeline (5 stages reais) | Sprint 6 | IDs confirmados ✅ |
| Tags faltantes (7) | Sprint 6 | A criar na sub |
| Envio SMS real | Sprint 10 | Aguarda Twilio ativo |
| Webhook real | Sprint 2 | Aguarda ngrok + subscribe no GHL |

---

## Status final dos pontos pendentes

✅ **Resolvidos via auditoria real da API GHL:**
- Schema do estoque (JSON `vehicles[]`, 28 carros)
- Schema do FAQ (YAML, 69 Q&A)
- Pipeline `Vendas` e 5 stages
- Default seller (Breno, userId `R6lDstvTelpFlTw0GQZN`)
- Calendar do Breno (`MGiEG79XIpaLZnnLOTKP`)
- Tags existentes (5) e tags a criar (7)
- Decisão canal: **SMS** (travado, sem reconfirmação)
- Decisão CPF: pode ser solicitado sem autorização explícita

⏳ **Ainda pendentes (não bloqueiam o planejamento, só execução):**
- `NGROK_AUTHTOKEN` (Sprint 2)
- Subscribe do webhook "Inbound Message" no GHL apontando p/ URL do ngrok (Sprint 2)
- Confirmar formato exato do payload de Inbound Message no primeiro hit real (Sprint 2)
- Confirmar escopos do PIT cobrem todos os endpoints usados (testar 1 por 1 na Sprint 3)
- Número Twilio SMS ativo na sub-account (Sprint 10)
- Criar 7 tags faltantes (Sprint 6)

⚠️ **Limitação conhecida do estoque:**
- O payload AutoCerto não traz `cor`, `categoria` (SUV/sedan/etc), `link_publico`, `combustivel`. A tool de busca do MVP só filtra pelos campos disponíveis. Inferência de categoria por modelo é opcional via mapa estático.
