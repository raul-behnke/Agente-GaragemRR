# CRM Skill — ZOI CRM / GoHighLevel

## 1. Objetivo

Esta skill padroniza como um coding LLM deve implementar, revisar ou corrigir a integração do agente de revenda com **ZOI CRM / GoHighLevel**.

Ela existe para reduzir erros típicos de agentes de código em integrações CRM:

- duplicar contatos;
- responder sem reconstruir histórico;
- prometer handoff sem registrar nada;
- marcar oportunidade no pipeline errado;
- agendar sem confirmar slot real;
- inventar comportamento do CRM sem conferir o endpoint.

Esta skill deve ser usada junto com o framework principal em [skill-framework.md](/Users/raulbehnke/rafael-veiculos-agent/skill-framework.md).

## 2. Fontes oficiais validadas

Os endpoints e regras abaixo foram alinhados com a documentação oficial do HighLevel API:

- [OAuth 2.0](https://marketplace.gohighlevel.com/docs/ghl/oauth/oauth-2-0)
- [Upsert Contact](https://marketplace.gohighlevel.com/docs/ghl/contacts/upsert-contact)
- [Search Contacts](https://marketplace.gohighlevel.com/docs/ghl/contacts/search-contacts-advanced)
- [Add Tags](https://marketplace.gohighlevel.com/docs/ghl/contacts/add-tags)
- [Create Note](https://marketplace.gohighlevel.com/docs/ghl/contacts/create-note)
- [Upsert Opportunity](https://marketplace.gohighlevel.com/docs/ghl/opportunities/upsert-opportunity)
- [Search Opportunities](https://marketplace.gohighlevel.com/docs/ghl/opportunities/search-opportunities-advanced)
- [Get Messages by Conversation ID](https://marketplace.gohighlevel.com/docs/ghl/conversations/get-messages)
- [Send a New Message](https://marketplace.gohighlevel.com/docs/ghl/conversations/send-a-new-message)
- [Upload File Attachments](https://marketplace.gohighlevel.com/docs/ghl/conversations/upload-file-attachments)
- [Get Free Slots](https://marketplace.gohighlevel.com/docs/ghl/calendars/get-slots)
- [Create Appointment](https://marketplace.gohighlevel.com/docs/ghl/calendars/create-appointment)
- [Webhook Category](https://marketplace.gohighlevel.com/docs/category/webhook)

Pontos confirmados na documentação oficial:

- autenticação principal via `Bearer Auth` com token de **Sub-Account** ou **Private Integration Token** compatível com o recurso usado;
- `POST /contacts/upsert` respeita a configuração de duplicidade da Location/Sub-Account;
- `POST /contacts/search` usa filtros avançados;
- `POST /contacts/:contactId/tags` adiciona tags ao contato;
- `POST /contacts/:contactId/notes` cria nota no contato;
- `POST /opportunities/upsert` faz create/update da oportunidade;
- `GET /conversations/:conversationId/messages` retorna mensagens da conversa;
- `POST /conversations/messages` envia nova mensagem;
- `POST /conversations/messages/upload` exige arquivo no campo `fileAttachment`, aceita até 5 arquivos e tamanho máximo de 5 MB por arquivo;
- `GET /calendars/:calendarId/free-slots` retorna disponibilidade por faixa de data;
- `POST /calendars/events/appointments` cria agendamento;
- a área de webhooks expõe guia de integração, logs e catálogo de eventos.

## 3. Contrato da skill

```yaml
name: crm_skill
purpose: Implementar e manter a integracao operacional do agente com ZOI CRM / GoHighLevel

use_when:
  - o usuario pedir integracao com CRM
  - a tarefa envolver contatos, conversas, oportunidades, notas, tags ou agendamentos
  - o agente precisar ler historico ou responder via WhatsApp/SMS pelo CRM
  - houver necessidade de registrar qualificacao ou handoff no CRM

do_not_use_when:
  - a tarefa for exclusivamente sobre busca de estoque sem impacto no CRM
  - a tarefa for apenas copywriting de prompt
  - a mudanca for somente de frontend sem dependencia do CRM

required_context:
  - localizar o cliente HTTP do CRM
  - localizar configuracao de auth e base URL
  - localizar o fluxo de webhook e processamento de mensagens
  - localizar onde lead_id, contactId, conversationId e opportunityId sao persistidos
  - localizar onde o agente envia mensagens e registra estado comercial

relevant_files:
  - app/services/crm_service.py
  - app/integrations/
  - app/api/webhook.py
  - app/orchestration/
  - app/state/
  - app/db/
  - app/tools/crm.py

allowed_tools:
  - HTTP client
  - CRM service layer
  - DB repositories
  - Agent tools que encapsulam CRM

forbidden_actions:
  - criar contato sem tentar upsert ou busca previa quando o fluxo exigir deduplicacao
  - responder mensagem sem conversationId ou sem estrategia clara de identificacao
  - prometer alteracao de pipeline, tag, nota ou handoff sem chamada real
  - tratar FAQ ou estoque vivo como se fossem dados nativos do CRM
  - agendar horario sem consultar disponibilidade real

execution_steps:
  - identificar qual caso de uso CRM esta sendo alterado
  - localizar endpoint correto e seu wrapper interno
  - verificar payload esperado e identificadores usados
  - aplicar a menor mudanca necessaria na camada de servico e orquestracao
  - garantir logs e tratamento de erro
  - validar o fluxo fim a fim ou por contrato

validation:
  - confirmar autenticacao e headers obrigatorios
  - confirmar uso do endpoint certo para o caso
  - confirmar persistencia de ids retornados
  - confirmar que o agente nao anuncia acao sem execucao real

output_contract:
  - resumir a mudanca funcional
  - listar arquivos alterados
  - indicar quais endpoints foram impactados
  - explicar como foi validado
  - listar riscos residuais

failure_modes:
  - token invalido ou escopo insuficiente
  - duplicidade de contato por identificacao ruim
  - conversationId ausente ou incorreto
  - opportunity criada sem pipeline ou stage valido
  - agendamento sem calendarId configurado
  - webhook sem idempotencia

examples:
  - input: "o agente cria contato duplicado quando o lead volta"
    action: revisar search/upsert e estrategia de correlacao
  - input: "o agente responde sem considerar mensagens anteriores"
    action: revisar busca de conversa e leitura de mensagens
  - input: "o vendedor nao recebe resumo do lead"
    action: revisar create note e handoff
```

## 4. Modelo mental correto desta integração

Para este projeto, o CRM não é apenas destino de logging. Ele é parte do fluxo operacional.

O modelo correto é:

```text
Webhook do CRM
-> identificar lead e conversa
-> reconstruir contexto recente
-> executar agente com estado e regras
-> registrar efeitos no CRM
-> enviar resposta pelo CRM
```

O modelo incorreto é:

```text
Receber mensagem
-> chamar LLM
-> responder imediatamente
-> talvez registrar algo depois
```

## 5. Casos de uso principais cobertos pela skill

### 5.1 Entrada e deduplicação de lead

Objetivo:

- identificar o lead corretamente;
- evitar contatos duplicados;
- associar mensagem nova ao mesmo contato sempre que possível.

Prioridade operacional:

1. tentar localizar contato existente;
2. usar `upsert` quando o fluxo permitir;
3. persistir o `contactId` retornado;
4. manter correlação com `lead_id` interno.

### 5.2 Leitura de histórico conversacional

Objetivo:

- recuperar mensagens da conversa antes de responder;
- evitar perguntas repetidas;
- reconstruir intenção recente e pendências.

### 5.3 Envio de resposta do agente

Objetivo:

- enviar texto via CRM;
- preservar vínculo com a conversa certa;
- não afirmar sucesso antes do endpoint confirmar.

### 5.4 Registro comercial

Objetivo:

- atualizar tags;
- criar nota resumida;
- atualizar ou criar oportunidade;
- refletir status do funil no CRM.

### 5.5 Agendamento

Objetivo:

- consultar disponibilidade real;
- oferecer opções humanas;
- criar appointment apenas após confirmação.

## 6. Endpoint map operacional

### 6.1 Autenticação

Usar `Bearer Auth` conforme a documentação oficial.

Regra prática:

- preferir token de **Sub-Account / Location** para operações do agente na loja;
- validar se o recurso usado requer outro escopo antes de mudar o padrão.

Headers esperados:

```http
Authorization: Bearer <token>
Content-Type: application/json
```

### 6.2 Contatos

Endpoints prioritários:

- `POST /contacts/upsert`
- `POST /contacts/search`
- `PUT /contacts/:contactId`

Diretriz de uso:

- preferir `search` quando for necessário localizar por múltiplos critérios ou confirmar identidade;
- preferir `upsert` como caminho padrão para entrada de lead;
- usar `update` apenas quando o `contactId` já for conhecido e a intenção for mutar um contato específico.

Regra crítica:

- nunca assumir que telefone ou nome já identificam unicamente o contato sem checar a estratégia de deduplicação e a configuração da subconta.

### 6.3 Tags

Endpoint prioritário:

- `POST /contacts/:contactId/tags`

Uso recomendado:

- marcar automações e estados operacionais do agente.

Tags sugeridas:

- `agente-ia`
- `ia-pausado`
- `lead-qualificado`
- `aguardando-vendedor`
- `interesse-financiamento`
- `interesse-troca`
- `agendamento-solicitado`
- `agendamento-confirmado`

Regra crítica:

- tags devem refletir fatos confirmados, não inferências frágeis do modelo.

### 6.4 Notas

Endpoint prioritário:

- `POST /contacts/:contactId/notes`

Uso recomendado:

- salvar resumo comercial para o vendedor;
- registrar motivo de handoff;
- registrar contexto de negociação ou agendamento.

Formato recomendado da nota:

```text
Lead interessado no Honda Civic 2018.
Tem troca: Gol 2015, quitado, 120 mil km.
Pretende financiar a diferenca.
Solicitou atendimento hoje a tarde.
```

Regra crítica:

- nota deve ser objetiva e factual; não incluir inferências inventadas.

### 6.5 Oportunidades

Endpoints prioritários:

- `POST /opportunities/upsert`
- `POST /opportunities/search`
- `PUT /opportunities/:id`
- pipeline lookup quando necessário

Uso recomendado:

- criar ou atualizar negócio do lead no pipeline da revenda;
- refletir mudança de estágio do lead.

Mapeamentos recomendados por configuração:

- `pipeline_id_vendas`
- `stage_id_novo_lead`
- `stage_id_qualificado`
- `stage_id_agendado`
- `default_seller_user_id`

Regra crítica:

- oportunidade não deve ser criada sem `pipeline_id` e `stage_id` coerentes com a loja.

### 6.6 Conversas e mensagens

Endpoints prioritários:

- `GET /conversations/:conversationId/messages`
- `POST /conversations/messages`
- `POST /conversations/messages/upload`

Uso recomendado:

- ler histórico recente antes de responder;
- enviar resposta do agente;
- enviar fotos ou anexos do veículo.

Regras críticas:

- não responder sem identificar a conversa correta;
- upload de anexos deve respeitar o limite documentado de até 5 arquivos, com tamanho máximo de 5 MB por arquivo;
- a documentação indica que no upload um de `conversationId` ou `contactId` deve ser enviado.

### 6.7 Calendários e agendamentos

Endpoints prioritários:

- `GET /calendars/:calendarId/free-slots`
- `POST /calendars/events/appointments`

Uso recomendado:

- consultar disponibilidade real;
- apresentar opções humanas;
- agendar visita ou test drive.

Regra de UX operacional:

- não listar granularidade excessiva logo de cara;
- converter slots em opções úteis como manhã, tarde ou dois a três horários concretos.

Regra crítica:

- não criar appointment sem `calendarId` válido e sem confirmação do lead.

### 6.8 Custom Fields e Custom Values

Uso recomendado:

- armazenar configuração da revenda;
- armazenar IDs operacionais necessários;
- refletir flags de comportamento do agente.

Valores recomendados:

- `agent_enabled`
- `inventory_provider`
- `inventory_api_url`
- `pipeline_id_vendas`
- `stage_id_novo_lead`
- `stage_id_qualificado`
- `stage_id_agendado`
- `calendar_id_vendas`
- `default_seller_user_id`
- `faq_source_url`
- `business_rules_json`

Regra crítica:

- configurações variáveis por loja não devem ser hardcoded no código.

### 6.9 Webhooks

Eventos prioritários:

- novo contato criado
- nova mensagem recebida
- lead vindo de portal
- oportunidade criada/atualizada
- tag adicionada/removida
- agendamento criado/cancelado

Regra crítica:

- webhook precisa ser idempotente;
- processamento deve ser assíncrono;
- deduplicação por `message_id` ou identificador equivalente deve ser considerada obrigatória.

## 7. MVP mínimo obrigatório

Para o MVP, esta skill deve orientar o agente a priorizar estes endpoints:

1. `POST /contacts/upsert`
2. `POST /contacts/search`
3. `POST /contacts/:contactId/tags`
4. `POST /contacts/:contactId/notes`
5. `POST /opportunities/upsert`
6. `POST /opportunities/search`
7. `GET /conversations/:conversationId/messages`
8. `POST /conversations/messages`
9. `POST /conversations/messages/upload`
10. `GET /calendars/:calendarId/free-slots`
11. `POST /calendars/events/appointments`
12. webhooks de mensagem recebida e novo lead

Se o repositório ainda não suporta tudo, a ordem de implementação recomendada é:

1. contatos
2. conversas/mensagens
3. notas e tags
4. oportunidades
5. calendário
6. webhooks complementares

## 8. Estratégia de implementação para coding LLMs

### 8.1 Ordem de leitura de contexto

Quando ativar esta skill, o agente deve ler nesta ordem:

1. cliente CRM atual;
2. arquivo de configuração/env vars;
3. endpoint de webhook;
4. orquestrador de processamento de turno;
5. wrappers de tools CRM;
6. persistência de `contactId`, `conversationId`, `opportunityId` e `session_id`.

### 8.2 Ordem de edição

Ao fazer mudanças:

1. corrigir contratos e payloads na camada de serviço;
2. ajustar orquestração;
3. ajustar persistência de IDs;
4. ajustar tools do agente;
5. ajustar validação e logs;
6. só depois ajustar prompt/instruções se ainda necessário.

### 8.3 Ordem de validação

Validar no mínimo:

1. criação/identificação do contato;
2. recuperação de conversa;
3. envio de mensagem;
4. registro de nota/tag/oportunidade quando aplicável;
5. agendamento se o fluxo tocar calendário.

## 9. Fluxos operacionais que a skill deve impor

### 9.1 Fluxo de nova mensagem recebida

```text
webhook recebido
-> normalizar payload
-> deduplicar evento
-> identificar contactId e conversationId
-> recuperar mensagens da conversa
-> consolidar janela de mensagens
-> executar agente
-> enviar resposta via POST /conversations/messages
-> registrar efeitos no CRM
```

### 9.2 Fluxo de novo lead

```text
lead entrou
-> search contact quando necessario
-> upsert contact
-> persistir contactId
-> localizar ou criar oportunidade conforme regra
-> iniciar sessao interna
```

### 9.3 Fluxo de handoff

```text
gatilho de handoff
-> adicionar tag de aguardando-vendedor
-> criar nota objetiva
-> atualizar oportunidade/stage
-> opcionalmente atribuir vendedor default
-> responder ao lead sem prometer algo nao executado
```

### 9.4 Fluxo de envio de fotos

```text
lead pediu fotos
-> confirmar veiculo oficial
-> localizar arquivos ou URLs validos
-> usar upload de anexos conforme limite do endpoint
-> enviar resposta ou mensagem associada
```

### 9.5 Fluxo de agendamento

```text
lead quer visitar ou testar
-> consultar free slots
-> transformar slots em opcoes humanas
-> receber confirmacao do lead
-> criar appointment
-> adicionar tag/nota/oportunidade conforme regra
```

## 10. Regras de modelagem de serviço

### 10.1 Recomendação de camada de serviço

Criar ou manter um `crm_service` com métodos pequenos e explícitos, por exemplo:

```python
class CrmService:
    async def upsert_contact(self, payload: dict) -> dict: ...
    async def search_contacts(self, payload: dict) -> dict: ...
    async def add_contact_tags(self, contact_id: str, tags: list[str]) -> dict: ...
    async def create_contact_note(self, contact_id: str, body: str) -> dict: ...
    async def upsert_opportunity(self, payload: dict) -> dict: ...
    async def search_opportunities(self, payload: dict) -> dict: ...
    async def get_conversation_messages(self, conversation_id: str, **params) -> dict: ...
    async def send_message(self, payload: dict) -> dict: ...
    async def upload_message_attachment(self, form_data) -> dict: ...
    async def get_free_slots(self, calendar_id: str, **params) -> dict: ...
    async def create_appointment(self, payload: dict) -> dict: ...
```

### 10.2 Regras de retorno

O wrapper não deve retornar texto persuasivo. Deve retornar:

- status HTTP relevante;
- payload parseado;
- identificadores úteis;
- erro estruturado quando aplicável.

### 10.3 Regras de logging

Toda operação CRM relevante deve logar pelo menos:

- `lead_id`
- `contact_id`
- `conversation_id`
- `opportunity_id`
- `session_id`
- `endpoint`
- `status_code`

## 11. Regras de segurança e confiabilidade

### 11.1 Nunca fazer

- nunca hardcodar token no código;
- nunca assumir sucesso sem checar resposta;
- nunca descartar erro do CRM silenciosamente;
- nunca usar o LLM para “simular” resposta de endpoint;
- nunca registrar dado pessoal desnecessário em logs abertos.

### 11.2 Sempre fazer

- usar variáveis de ambiente para auth e base URL;
- validar IDs antes de mutação;
- tratar `4xx` e `5xx` explicitamente;
- implementar retry só quando a operação for segura para retry;
- usar idempotência no webhook e cuidado com duplicidade em writes.

## 12. Anti-patterns específicos desta skill

- criar contato e oportunidade em toda mensagem nova;
- buscar histórico completo sempre que poucas mensagens recentes bastarem;
- usar tags como única fonte de verdade do fluxo;
- usar nota como substituto de estado estruturado;
- agendar diretamente com base no que o LLM “entendeu” sem consulta real de slots;
- enviar mídia sem validar arquivo, tamanho e vínculo com o lead correto.

## 13. Exemplos de ativação

### Exemplo 1

Input:

```text
O agente está criando o mesmo lead várias vezes quando a pessoa volta a falar no WhatsApp.
```

Ação esperada da skill:

- revisar `search_contacts` e `upsert_contact`;
- revisar estratégia de correlação por telefone/email/origem;
- revisar persistência de `contactId`.

### Exemplo 2

Input:

```text
O bot responde perguntando de novo algo que o lead já disse.
```

Ação esperada da skill:

- revisar fluxo de webhook;
- revisar busca de `conversationId`;
- revisar leitura de `GET /conversations/:conversationId/messages`;
- revisar consolidação do histórico antes do run.

### Exemplo 3

Input:

```text
Quando passa para vendedor, não fica nada salvo para o time comercial.
```

Ação esperada da skill:

- revisar `POST /contacts/:contactId/notes`;
- revisar tags de handoff;
- revisar `upsert_opportunity` ou stage update;
- revisar ordem de execução antes da resposta ao lead.

### Exemplo 4

Input:

```text
Quero que o agente ofereça visita na loja.
```

Ação esperada da skill:

- revisar `GET /calendars/:calendarId/free-slots`;
- revisar `POST /calendars/events/appointments`;
- impedir oferta de horário sem disponibilidade real.

## 14. Checklist de revisão

Antes de concluir qualquer tarefa coberta por esta skill, confirme:

- o endpoint correto foi usado;
- a autenticação foi aplicada corretamente;
- IDs críticos foram persistidos;
- o agente não promete ações não executadas;
- conversa foi reconstruída antes da resposta;
- contato não é duplicado sem necessidade;
- handoff deixa rastro em tag, nota ou oportunidade;
- agendamento consulta slot real;
- erros do CRM não são silenciados.

## 15. Conclusão

Esta skill existe para garantir que a integração com ZOI CRM / GoHighLevel seja tratada como infraestrutura operacional crítica do agente, não como detalhe periférico.

Quando esta skill for seguida corretamente, o coding LLM tende a:

- usar os endpoints certos;
- implementar deduplicação melhor;
- reconstruir conversa antes de responder;
- registrar ações comerciais com rastreabilidade;
- reduzir promessas falsas do agente;
- manter o CRM como fonte operacional confiável do atendimento.
