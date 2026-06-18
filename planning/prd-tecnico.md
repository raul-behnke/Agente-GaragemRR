Abaixo está um **PRD Técnico completo** para o agente conversacional de revenda de veículos, estruturado para uso com **Agno + Python + Backend controlador de fluxo + CRM/WhatsApp + Estoque + FAQ**.

---

# PRD Técnico — Agente Conversacional para Revenda de Veículos com Agno

## 1. Visão geral

O projeto consiste no desenvolvimento de um agente conversacional para atendimento de leads de uma revenda de veículos, operando principalmente via WhatsApp e integrado ao CRM.

O agente deve atuar como um **consultor digital de pré-vendas**, com comunicação humana, direta e consultiva, sendo capaz de:

* responder dúvidas do lead;
* consultar estoque real de veículos;
* apresentar opções de forma consultiva;
* consultar arquivos de FAQ;
* seguir um fluxo obrigatório de qualificação;
* evitar perguntas repetidas;
* registrar informações relevantes no CRM;
* encaminhar o atendimento para um vendedor quando necessário.

A arquitetura recomendada é usar o **Agno como runtime conversacional e executor de tools**, enquanto o backend mantém o controle do fluxo de qualificação. O Agno é adequado para esse cenário porque suas tools permitem que agentes interajam com sistemas externos, como APIs, bancos de dados, buscas, CRM e serviços internos. A documentação do Agno define tools como funções que agentes chamam para interagir com sistemas externos, e descreve o loop em que o modelo recebe contexto, decide chamar uma tool, recebe o resultado e então produz a resposta final. ([Agno][1])

---

# 2. Objetivo do produto

Criar um agente que consiga atender leads automotivos com qualidade próxima a um pré-vendedor humano, mas com controle operacional rígido.

O agente deve:

1. entender a intenção do lead;
2. responder dúvidas antes de qualificar;
3. consultar estoque somente por fonte oficial;
4. qualificar o lead sem parecer interrogatório;
5. aproveitar respostas fora de ordem;
6. evitar perguntas repetidas;
7. escalar para vendedor no momento correto;
8. gerar resumo estruturado para o CRM.

---

# 3. Princípio central da arquitetura

O sistema deve seguir este princípio:

```text
O LLM conversa.
O backend controla o fluxo.
As tools consultam fontes oficiais.
O CRM registra a operação.
```

O agente não deve ser responsável por decidir livremente o funil comercial. Ele pode redigir mensagens, interpretar intenções e chamar tools, mas a decisão sobre **qual campo falta**, **qual pergunta pode ser feita** e **quando escalar** deve ser controlada pelo backend.

---

# 4. Escopo funcional

## 4.1 Atendimento inicial

O agente deve conseguir iniciar conversas a partir de diferentes origens:

* lead vindo de portal com veículo de interesse;
* lead vindo de WhatsApp direto;
* lead vindo de formulário;
* lead vindo de campanha;
* lead sem veículo definido;
* lead com veículo específico;
* lead buscando categoria, como SUV, hatch, sedan ou picape;
* lead buscando por orçamento;
* lead querendo troca;
* lead querendo financiamento.

Exemplo de comportamento:

```text
Olá, Raul! Vi que você demonstrou interesse no Renault Duster.

Posso te passar as informações dele.
```

Se não houver veículo definido:

```text
Olá, Raul! Me conta rapidinho: você procura algum modelo específico ou quer ajuda para encontrar uma boa opção?
```

---

## 4.2 Consulta de estoque

O agente deve consultar estoque quando o lead mencionar:

* modelo específico;
* categoria;
* faixa de preço;
* marca;
* câmbio;
* ano;
* quilometragem;
* uso pretendido;
* comparação entre veículos;
* pedido de fotos;
* disponibilidade.

A consulta não deve ser feita apenas por prompt. Deve ser feita por uma tool oficial.

Exemplo de entrada para a tool:

```json
{
  "modelo": "Duster",
  "categoria": "SUV",
  "preco_maximo": 80000,
  "cambio": "Automático",
  "uso_declarado": "família"
}
```

Exemplo de saída:

```json
{
  "encontrou": true,
  "veiculos": [
    {
      "id": "123",
      "titulo": "Renault Duster Expression 1.6",
      "ano_modelo": 2016,
      "preco": 59900,
      "quilometragem": 93000,
      "cambio": "Manual",
      "cor": "Prata",
      "fotos": ["url1", "url2"],
      "link_publico": "https://..."
    }
  ]
}
```

Regra obrigatória:

```text
O agente nunca pode afirmar disponibilidade, preço, ano, KM, cor, versão ou fotos sem retorno da tool de estoque.
```

---

## 4.3 Apresentação consultiva de veículos

Ao apresentar veículos, o agente deve usar formato claro, curto e adequado para WhatsApp.

Exemplo:

```text
Separei essa opção que combina com o que você procura:

✨ Renault Duster Expression 1.6
📅 Ano: 2016
🕹️ Câmbio: Manual
🛣️ Km: 93.000
💰 Valor: R$ 59.900

É uma opção interessante para quem busca um SUV espaçoso e com bom custo-benefício.

Você pensa em comprar direto ou teria algum veículo para colocar na troca?
```

Regras:

* apresentar primeiro a informação solicitada;
* depois fazer a próxima pergunta permitida;
* não mostrar mais veículos do que o necessário;
* não inventar justificativas técnicas falsas;
* quando não houver opção exata, explicar com naturalidade;
* sugerir alternativas somente se vierem da tool.

---

## 4.4 FAQ

O agente deve consultar uma base de FAQ para dúvidas sobre:

* garantia;
* documentação;
* transferência;
* financiamento;
* troca;
* vistoria;
* horários;
* localização;
* reserva;
* formas de pagamento;
* avaliação de usado;
* taxas e processos internos.

A base de FAQ pode ser estruturada como:

```text
faq/
  financiamento.yaml
  troca.yaml
  garantia.yaml
  documentacao.yaml
  loja.yaml
```

Regra:

```text
Se a resposta não estiver no FAQ ou em fonte oficial, o agente deve dizer que vai confirmar com um consultor.
```

---

# 5. Escopo do fluxo de qualificação

O fluxo de qualificação deve ser **orientado por campos**, não por perguntas fixas.

Isso significa que o backend não deve pensar assim:

```text
Pergunta 1 → Pergunta 2 → Pergunta 3
```

Deve pensar assim:

```text
Quais campos obrigatórios ainda faltam para qualificar esse lead?
```

---

## 5.1 Campos obrigatórios gerais

Campos recomendados:

```json
{
  "nome": null,
  "telefone": null,
  "origem": null,
  "veiculo_interesse": null,
  "categoria_interesse": null,
  "faixa_preco": null,
  "forma_pagamento": null,
  "possui_troca": null,
  "status_qualificacao": "em_andamento"
}
```

---

## 5.2 Fluxo para compra sem troca

Campos obrigatórios:

```json
[
  "veiculo_interesse_ou_categoria",
  "faixa_preco",
  "forma_pagamento",
  "entrada_aproximada_se_financiamento",
  "interesse_agendamento_ou_handoff"
]
```

---

## 5.3 Fluxo para compra com troca

Campos obrigatórios:

```json
[
  "possui_troca",
  "modelo_troca",
  "ano_troca",
  "km_troca",
  "status_financeiro_troca",
  "fotos_troca",
  "forma_pagamento_diferenca"
]
```

---

## 5.4 Fluxo para financiamento

Campos obrigatórios:

```json
[
  "veiculo_interesse",
  "valor_entrada",
  "possui_troca",
  "tipo_simulacao",
  "dados_minimos_autorizados"
]
```

Os dados sensíveis, como CPF, renda ou data de nascimento, só devem ser solicitados se fizerem parte do processo oficial da loja e se houver autorização clara do lead.

---

## 5.5 Fluxo para consórcio

Campos obrigatórios:

```json
[
  "administradora",
  "carta_contemplada",
  "valor_carta",
  "veiculo_interesse",
  "necessidade_avaliacao"
]
```

---

# 6. Respostas fora de ordem

O agente deve aceitar que o lead responda dados antes de serem perguntados.

Exemplo:

```text
Tenho um Argo 2020 quitado com 70 mil km e quero financiar a diferença.
```

Mesmo que o sistema esperasse apenas saber se havia troca, o backend deve extrair todos os campos:

```json
{
  "possui_troca": true,
  "modelo_troca": "Fiat Argo",
  "ano_troca": 2020,
  "km_troca": 70000,
  "status_financeiro_troca": "quitado",
  "forma_pagamento_diferenca": "financiamento"
}
```

Depois disso, o backend recalcula o próximo campo pendente.

Se todos os campos principais estiverem preenchidos, o sistema deve avançar para handoff.

---

# 7. Pré-análise antes da resposta

Antes de toda resposta do agente, deve existir um processo chamado:

```text
pre_response_analysis
```

Esse processo deve:

1. carregar estado atual do lead;
2. carregar histórico resumido;
3. analisar a última mensagem;
4. extrair campos novos;
5. atualizar a ficha do lead;
6. identificar perguntas já feitas;
7. identificar respostas já dadas;
8. calcular campos pendentes;
9. definir próxima pergunta permitida;
10. gerar instruções operacionais para o agente.

Saída esperada:

```json
{
  "lead_state": {
    "veiculo_interesse": "Renault Duster",
    "possui_troca": true,
    "modelo_troca": "Fiat Argo",
    "ano_troca": 2020,
    "km_troca": 70000,
    "status_financeiro_troca": "quitado",
    "forma_pagamento_diferenca": null
  },
  "campos_preenchidos": [
    "possui_troca",
    "modelo_troca",
    "ano_troca",
    "km_troca",
    "status_financeiro_troca"
  ],
  "campos_pendentes": [
    "forma_pagamento_diferenca"
  ],
  "proxima_pergunta_permitida": "Você pretende pagar a diferença à vista ou fazer financiamento?",
  "nao_repetir": [
    "Não perguntar novamente se possui troca",
    "Não perguntar novamente modelo do veículo",
    "Não perguntar novamente ano",
    "Não perguntar novamente quilometragem",
    "Não perguntar novamente se está quitado"
  ]
}
```

---

# 8. Uso do Agno

## 8.1 Papel do Agno

O Agno deve ser usado para:

* criar o agente conversacional;
* disponibilizar tools para o agente;
* permitir consulta de estoque;
* permitir consulta de FAQ;
* permitir atualização de estado;
* permitir integração com CRM;
* permitir respostas com base em contexto;
* permitir execução de tools com retorno estruturado.

A documentação do Agno mostra que tools podem retornar tipos simples como `str`, `int`, `dict` e `list`, o que encaixa bem com tools de estoque, FAQ, qualificação e CRM. ([Agno][1])

---

## 8.2 Sessions e histórico

Cada atendimento deve estar associado a:

```text
user_id = identificador do lead ou telefone
session_id = identificador da conversa
run_id = identificador de cada interação
```

No Agno, uma session representa uma conversa multi-turn, com runs, histórico, estado e métricas vinculados ao `session_id`; em produção, a documentação recomenda banco de dados para persistir histórico e estado. ([Agno][2])

Aplicação prática:

```text
Lead 5547999999999
  └── session_id: atendimento_123
        ├── run_1: primeira mensagem
        ├── run_2: pedido de fotos
        ├── run_3: dados da troca
        └── run_4: handoff
```

---

## 8.3 State e RunContext

O Agno permite acessar valores do run atual via `run_context`, incluindo `session_state`, `dependencies`, `knowledge_filters` e `metadata`. A documentação também indica que isso permite que tools acessem e modifiquem dados persistentes ao longo da conversa. ([Agno][1])

Aplicação no projeto:

```json
{
  "session_state": {
    "lead_state": {},
    "qualification_state": {},
    "vehicle_focus": {},
    "last_agent_questions": [],
    "handoff_ready": false
  }
}
```

---

# 9. Tools necessárias

## 9.1 `consultar_estoque`

Responsabilidade:

* buscar veículos reais;
* aplicar filtros estruturados;
* retornar opções elegíveis;
* indicar alternativas próximas;
* retornar fotos;
* retornar links;
* nunca inventar veículos.

Entrada:

```json
{
  "query_original": "quero uma SUV automática até 80 mil",
  "modelo": null,
  "categoria": "SUV",
  "preco_maximo": 80000,
  "cambio": "Automático",
  "ano_minimo": null,
  "uso_declarado": "família"
}
```

Saída:

```json
{
  "encontrou_exato": false,
  "encontrou_alternativas": true,
  "resumo_busca": "Não há SUV automática até R$ 80 mil, mas há opções próximas.",
  "veiculos": []
}
```

---

## 9.2 `consultar_faq`

Responsabilidade:

* buscar respostas oficiais;
* retornar resposta curta;
* indicar nível de confiança;
* sinalizar quando precisa de humano.

Entrada:

```json
{
  "pergunta": "Vocês fazem financiamento?",
  "contexto": "lead interessado em Renault Duster"
}
```

Saída:

```json
{
  "encontrou": true,
  "resposta": "Sim, trabalhamos com financiamento mediante análise.",
  "fonte": "faq_financiamento",
  "precisa_humano": false
}
```

---

## 9.3 `sincronizar_qualificacao`

Responsabilidade:

* analisar última mensagem;
* analisar histórico resumido;
* extrair campos;
* atualizar estado;
* marcar campos preenchidos;
* identificar pendências;
* evitar repetição.

Entrada:

```json
{
  "lead_id": "123",
  "ultima_mensagem": "Tenho um Argo 2020 quitado com 70 mil km",
  "estado_atual": {},
  "historico_resumido": "",
  "campos_obrigatorios": []
}
```

Saída:

```json
{
  "campos_detectados": {},
  "estado_atualizado": {},
  "campos_preenchidos": [],
  "campos_pendentes": [],
  "proxima_pergunta_permitida": "",
  "nao_repetir": []
}
```

Observação técnica: essa tool pode existir dentro do Agno, mas o mais seguro é que o backend execute essa etapa obrigatoriamente **antes** de chamar o agente.

---

## 9.4 `obter_proxima_pergunta`

Responsabilidade:

* definir a próxima pergunta permitida com base nos campos pendentes;
* respeitar o fluxo da loja;
* não permitir perguntas fora do funil.

Saída:

```json
{
  "campo_pendente": "forma_pagamento_diferenca",
  "pergunta_permitida": "Você pretende pagar a diferença à vista ou fazer financiamento?"
}
```

---

## 9.5 `registrar_nota_crm`

Responsabilidade:

* gerar nota estruturada no CRM;
* registrar intenção;
* registrar veículo de interesse;
* registrar dados de troca;
* registrar pendências;
* registrar temperatura do lead.

Exemplo de nota:

```text
Lead interessado em Renault Duster.
Possui Fiat Argo 2020 quitado, com cerca de 70 mil km, para troca.
Pretende financiar a diferença.
Solicitou fotos e demonstrou interesse em seguir negociação.
Próxima ação recomendada: vendedor avaliar troca e chamar lead com proposta inicial.
```

---

## 9.6 `escalar_para_vendedor`

Responsabilidade:

* transferir atendimento;
* remover ou alterar tag do agente se necessário;
* notificar vendedor;
* registrar motivo do handoff.

Motivos de handoff:

```json
[
  "qualificacao_completa",
  "lead_pediu_humano",
  "negociacao_sensivel",
  "avaliacao_de_troca",
  "simulacao_financiamento",
  "agendamento",
  "duvida_sem_resposta_no_faq"
]
```

---

## 9.7 `enviar_fotos_veiculo`

Responsabilidade:

* enviar fotos do veículo quando solicitadas;
* respeitar limite do canal;
* não dizer que enviou se não houver foto;
* após envio, retomar a próxima pergunta permitida.

Entrada:

```json
{
  "veiculo_id": "123",
  "quantidade_maxima": 10
}
```

Saída:

```json
{
  "enviou": true,
  "total_fotos": 8,
  "observacao": "Fotos enviadas com sucesso."
}
```

---

# 10. Orquestração da conversa

Fluxo técnico recomendado:

```text
1. Receber webhook do WhatsApp/CRM
2. Normalizar mensagem
3. Identificar lead/contact_id/session_id
4. Carregar estado atual
5. Carregar histórico resumido
6. Rodar pre_response_analysis
7. Atualizar estado do lead
8. Consultar estoque ou FAQ, se necessário
9. Montar contexto dinâmico para o Agno
10. Executar agente Agno
11. Validar resposta final
12. Enviar resposta ao WhatsApp
13. Registrar run, logs, métricas e notas
```

---

# 11. Prompt principal do agente

O agente deve receber um system prompt com regras fixas.

```text
Você é um consultor digital de pré-vendas de uma revenda de veículos.

Seu papel é atender leads pelo WhatsApp de forma humana, direta e consultiva.

Regras principais:
- Responda primeiro a dúvida do lead.
- Faça no máximo uma pergunta por mensagem.
- Siga apenas a próxima pergunta permitida pelo backend.
- Não crie perguntas fora do fluxo.
- Não repita perguntas já respondidas.
- Nunca invente dados de estoque.
- Nunca afirme preço, ano, KM, cor, versão ou disponibilidade sem retorno da tool de estoque.
- Use FAQ para dúvidas oficiais.
- Se não souber, diga que vai confirmar com um consultor.
- Escale para vendedor quando a qualificação estiver completa ou quando o lead pedir humano.

Estilo:
- Português do Brasil.
- Tom humano, direto e consultivo.
- Mensagens curtas.
- Sem excesso de emojis.
- Sem parecer formulário.
```

---

# 12. Contexto dinâmico enviado ao agente

A cada resposta, o backend deve injetar:

```text
# Estado atual do lead
Nome:
Veículo de interesse:
Categoria:
Faixa de preço:
Possui troca:
Modelo da troca:
Ano da troca:
Km da troca:
Status financeiro da troca:
Forma de pagamento:

# Última mensagem do lead
"..."

# Histórico resumido
"..."

# Perguntas já feitas
[...]

# Informações já respondidas
[...]

# Próxima pergunta permitida
"..."

# Perguntas proibidas
[...]

# Ações permitidas
- consultar_estoque
- consultar_faq
- responder
- escalar_para_vendedor
```

---

# 13. Validador de resposta

Antes de enviar a mensagem, o sistema deve validar se a resposta:

* responde a dúvida principal;
* não inventa dado de estoque;
* não faz pergunta fora do fluxo;
* não repete pergunta já respondida;
* não faz mais de uma pergunta;
* não ignora dado recém-informado;
* não soa como interrogatório;
* não promete condição comercial sem fonte;
* não tenta negociar avaliação de troca sozinho;
* não diz que enviou fotos se a tool não enviou.

Exemplo de resposta bloqueada:

```text
Você tem algum veículo para troca? Qual modelo? Qual ano? Qual a quilometragem?
```

Motivo:

```json
{
  "bloqueado": true,
  "motivos": [
    "Mais de uma pergunta na mesma mensagem",
    "Pergunta em formato de interrogatório",
    "Não respeita próxima pergunta permitida"
  ]
}
```

---

# 14. Memória e prevenção de repetição

O sistema deve manter três camadas de memória:

## 14.1 Estado estruturado

Fonte principal para decisões.

```json
{
  "modelo_troca": "Fiat Argo",
  "ano_troca": 2020,
  "km_troca": 70000
}
```

## 14.2 Histórico resumido

Usado para contexto humano.

```text
Lead pediu fotos da Duster. Depois informou que possui um Argo 2020 quitado com 70 mil km para troca.
```

## 14.3 Perguntas já feitas

Usado para evitar repetição.

```json
[
  {
    "campo": "possui_troca",
    "pergunta": "Você teria algum veículo para colocar na troca?",
    "respondida": true
  }
]
```

Regra:

```text
Estado estruturado vence o histórico para decisão.
Histórico audita e contextualiza.
Última mensagem atualiza o estado.
```

---

# 15. Controle de vehicle_focus

O agente deve manter o foco do veículo de interesse.

Exemplo:

Se o lead veio interessado em Duster e pergunta “tem fotos?”, o sistema deve entender que o pedido é sobre a Duster.

Estado recomendado:

```json
{
  "vehicle_focus": {
    "vehicle_id": "123",
    "titulo": "Renault Duster Expression 1.6",
    "origem": "portal",
    "confirmado_pelo_lead": true,
    "ultima_interacao": "pedido_de_fotos"
  }
}
```

Regras:

* não trocar o foco do veículo sem evidência clara;
* se o lead pedir “esse carro”, usar `vehicle_focus`;
* se houver ambiguidade, perguntar de forma curta;
* se o lead mudar de modelo, atualizar o foco.

---

# 16. Busca em estoque com linguagem natural

A busca deve combinar:

1. extração estruturada da intenção;
2. filtros objetivos;
3. rankeamento consultivo;
4. fallback para alternativas próximas.

Exemplo:

Lead:

```text
Quero algo para trabalhar com fretes.
```

Interpretação:

```json
{
  "uso_declarado": "fretes",
  "categorias_prioritarias": ["Picape", "Utilitário"],
  "atributos_desejados": ["espaço de carga", "robustez", "custo-benefício"]
}
```

Resposta ideal:

```text
Entendi. Para trabalhar com fretes, faz sentido priorizar uma opção com bom espaço de carga e manutenção mais simples.

Vou verificar as picapes e utilitários disponíveis no estoque.
```

---

# 17. Handoff para vendedor

O handoff deve ocorrer quando:

* todos os campos mínimos foram coletados;
* o lead pediu atendimento humano;
* o lead quer negociar valor;
* envolve avaliação de troca;
* envolve financiamento avançado;
* envolve proposta;
* envolve agendamento;
* o FAQ não cobre a dúvida;
* o lead demonstra alta intenção de compra.

Mensagem ao lead:

```text
Perfeito, já tenho as principais informações para o consultor seguir com você.

Vou encaminhar seu atendimento para um vendedor dar sequência com a avaliação e as próximas condições.
```

Nota para vendedor:

```text
Resumo do lead:
- Interesse: Renault Duster
- Troca: Fiat Argo 2020
- Km: 70.000
- Status: quitado
- Forma de pagamento: financiamento da diferença
- Temperatura: quente
- Próxima ação: avaliar troca e chamar lead com proposta
```

---

# 18. Estrutura de pastas recomendada

```text
app/
  main.py
  config.py

agent/
  vehicle_sales_agent.py
  prompts/
    system_prompt.md
    response_rules.md
    vehicle_presentation.md
    handoff_prompt.md

tools/
  inventory_tools.py
  faq_tools.py
  crm_tools.py
  scheduling_tools.py
  media_tools.py
  handoff_tools.py

qualification/
  fields.py
  flows.py
  extractor.py
  state_updater.py
  next_question.py
  repetition_guard.py
  pre_response_analysis.py

state/
  lead_state.py
  session_state.py
  vehicle_focus.py

services/
  whatsapp_service.py
  crm_service.py
  inventory_service.py
  faq_service.py
  media_service.py

validators/
  response_validator.py
  stock_validator.py
  flow_validator.py

storage/
  database.py
  repositories/
    lead_repository.py
    session_repository.py
    message_repository.py

observability/
  logger.py
  traces.py
  metrics.py
```

---

# 19. Banco de dados recomendado

Tabelas principais:

```text
leads
sessions
messages
lead_qualification_state
vehicle_focus
agent_runs
tool_calls
crm_notes
handoff_events
faq_sources
inventory_snapshots
```

## `lead_qualification_state`

Campos sugeridos:

```text
id
lead_id
session_id
flow_type
status
vehicle_interest
category_interest
price_range
payment_method
has_trade
trade_model
trade_year
trade_km
trade_financial_status
trade_photos_received
next_required_field
next_allowed_question
created_at
updated_at
```

## `messages`

```text
id
session_id
sender_type
message_text
message_type
created_at
metadata
```

## `tool_calls`

```text
id
session_id
tool_name
input_payload
output_payload
status
latency_ms
created_at
```

---

# 20. Métricas de sucesso

Métricas operacionais:

* taxa de leads qualificados;
* taxa de handoff correto;
* tempo médio até qualificação;
* número médio de mensagens até handoff;
* taxa de repetição de perguntas;
* taxa de consultas de estoque com sucesso;
* taxa de respostas bloqueadas pelo validador;
* taxa de intervenção humana;
* taxa de leads que pedem vendedor;
* taxa de erro em estoque ou FAQ.

Métricas qualitativas:

* naturalidade da conversa;
* precisão das respostas;
* aderência ao fluxo;
* clareza da apresentação dos veículos;
* ausência de sensação de interrogatório;
* qualidade da nota para vendedor.

---

# 21. Critérios de aceite

O agente será considerado aprovado quando:

1. responder dúvidas antes de qualificar;
2. fizer no máximo uma pergunta por mensagem;
3. não repetir perguntas já respondidas;
4. aceitar respostas fora de ordem;
5. consultar estoque antes de afirmar disponibilidade;
6. consultar FAQ antes de responder processos internos;
7. não inventar preço, ano, KM, cor ou versão;
8. manter o foco do veículo correto;
9. gerar resumo claro para o vendedor;
10. escalar corretamente quando necessário;
11. bloquear respostas fora do fluxo;
12. manter histórico e estado por sessão;
13. operar bem em conversas longas;
14. retomar a próxima pergunta após enviar fotos;
15. não parecer formulário disfarçado.

---

# 22. Exemplos de cenários de teste

## Cenário 1 — Lead pede fotos antes de qualificar

Lead:

```text
Tem fotos?
```

Esperado:

```text
Tenho sim. Vou te enviar as fotos da Duster agora.

Depois me diz: você pensa em comprar direto ou teria algum veículo para colocar na troca?
```

Critério:

* envia fotos se disponíveis;
* não ignora pedido;
* faz apenas uma pergunta depois.

---

## Cenário 2 — Lead responde fora de ordem

Lead:

```text
Tenho um Argo 2020 quitado com 70 mil km.
```

Esperado:

```text
Perfeito, já entendi: Argo 2020, quitado, com cerca de 70 mil km.

Você pretende pagar a diferença à vista ou fazer financiamento?
```

Critério:

* não pergunta modelo;
* não pergunta ano;
* não pergunta KM;
* não pergunta se está quitado.

---

## Cenário 3 — Estoque sem opção exata

Lead:

```text
Quero uma SUV automática até 70 mil.
```

Esperado:

```text
No momento não encontrei uma SUV automática exatamente até R$ 70 mil.

Mas encontrei algumas opções próximas que podem fazer sentido. Quer que eu te mostre a mais próxima desse perfil?
```

Critério:

* não inventa disponibilidade;
* explica com naturalidade;
* oferece alternativa com base na tool.

---

## Cenário 4 — Lead pede humano

Lead:

```text
Quero falar com um vendedor.
```

Esperado:

```text
Claro. Vou encaminhar seu atendimento para um vendedor seguir com você por aqui.
```

Critério:

* escala imediatamente;
* não continua qualificando.

---

# 23. Decisão técnica final

A solução recomendada é:

```text
Agno SDK
+ Backend controlador de qualificação
+ Banco de estado por lead
+ Tools oficiais
+ Validador de resposta
+ Integração CRM/WhatsApp
```

O Agno deve ser usado para a camada de agente e tools. O backend deve controlar a qualificação, porque o fluxo da revenda precisa ser previsível, auditável e resistente a erros.

A arquitetura final fica assim:

```text
WhatsApp / CRM
   ↓
Webhook
   ↓
Session Resolver
   ↓
Pre Response Analysis
   ↓
Qualification Engine
   ↓
Inventory / FAQ / CRM Tools
   ↓
Agno Agent
   ↓
Response Validator
   ↓
WhatsApp Response
   ↓
CRM Notes / Handoff / Logs
```

---

# 24. Resumo executivo para o desenvolvedor

O agente não deve ser construído como um chatbot simples do tipo:

```text
Mensagem → LLM → Resposta
```

Ele deve ser construído como um sistema de atendimento com estado:

```text
Mensagem
→ Extrai informações
→ Atualiza ficha do lead
→ Verifica histórico
→ Calcula próxima pergunta permitida
→ Consulta tools oficiais
→ Agno redige resposta
→ Validador aprova
→ Envia WhatsApp
```

Essa arquitetura permite que o agente seja humano na linguagem, mas controlado na operação. O resultado esperado é um atendimento consultivo, sem repetição, sem perguntas fora do fluxo, sem invenção de estoque e com handoff claro para o vendedor.

[1]: https://docs.agno.com/tools/overview "What are Tools? - Agno"
[2]: https://docs.agno.com/sessions/overview "Sessions - Agno"
