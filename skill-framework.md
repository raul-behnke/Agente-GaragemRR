# Skill Framework — Coding LLMs para o Agente de Revenda

## 1. Objetivo

Este documento define um framework de skills voltado para **LLMs de código** como Codex, Claude e agentes similares, aplicado ao projeto do agente de revenda com Agno.

O foco aqui não é descrever a arquitetura do produto em alto nível. O foco é padronizar **como uma skill deve ser escrita para ser usada de forma confiável por um agente que lê contexto, toma decisões, edita código, executa ferramentas e valida resultado**.

Este framework usa a documentação oficial do Agno como base técnica:

- [SDK Introduction](https://docs.agno.com/sdk/introduction)
- [Agents Overview](https://docs.agno.com/agents/overview)
- [Tools Overview](https://docs.agno.com/tools/overview)
- [Creating Tools](https://docs.agno.com/tools/creating-tools/overview)
- [Agent State](https://docs.agno.com/state/agent/overview)
- [Sessions](https://docs.agno.com/sessions/overview)
- [Knowledge](https://docs.agno.com/knowledge/overview)
- [Database](https://docs.agno.com/database/overview)
- [Guardrails](https://docs.agno.com/guardrails/overview)
- [Deploy / AgentOS Introduction](https://docs.agno.com/deploy/introduction)

## 2. O que é uma skill neste projeto

Neste projeto, uma skill é uma **instrução operacional reutilizável** que diz a um coding LLM:

- quando ela deve ser ativada;
- quando ela não deve ser ativada;
- qual contexto precisa ser lido;
- quais arquivos ou módulos tendem a ser relevantes;
- quais tools podem ou devem ser usadas;
- qual sequência de execução seguir;
- como validar o resultado;
- como responder em caso de sucesso, incerteza ou bloqueio.

Uma skill boa para coding LLMs não é só “conhecimento do domínio”. Ela precisa reduzir ambiguidade operacional.

## 3. Princípios de design de skill para LLMs de código

Toda skill deste projeto deve seguir estes princípios:

### 3.1 Ser acionável

A skill deve dizer ao modelo o que fazer, não apenas o que saber.

Ruim:

```text
Use Agno com boas práticas para estado e tools.
```

Bom:

```text
Quando o usuário pedir persistência de conversa, verifique se há session_id, storage configurado e mapeamento entre lead_id e sessão. Se não houver banco persistente, trate isso como gap de produção.
```

### 3.2 Ser delimitada

Cada skill deve resolver uma classe específica de problema. Não deve misturar múltiplas responsabilidades amplas.

Ruim:

- uma skill única para estoque, CRM, FAQ, deploy, validação e WhatsApp.

Bom:

- uma skill para consulta de estoque;
- uma skill para resposta com FAQ;
- uma skill para handoff;
- uma skill para persistência de sessão.

### 3.3 Ter critérios claros de ativação

O modelo precisa saber quando usar a skill e quando não usar. Sem isso, ele ativa a skill errada ou tenta aplicar tudo ao mesmo tempo.

### 3.4 Minimizar contexto

A skill deve orientar o modelo a ler apenas o contexto necessário antes de agir.

Ela deve evitar:

- abrir arquivos demais;
- carregar histórico demais;
- repetir contexto já conhecido;
- injetar estado bruto no prompt quando um resumo basta.

### 3.5 Produzir mudanças mínimas e verificáveis

Uma skill boa para coding LLMs deve empurrar o agente para:

- editar o mínimo necessário;
- preservar padrões existentes;
- não reverter mudanças do usuário;
- validar antes de encerrar.

### 3.6 Ser observável

A skill deve orientar o agente a deixar evidência clara de:

- o que mudou;
- por que mudou;
- como validou;
- quais riscos permaneceram.

## 4. Regras obrigatórias para qualquer skill

Toda skill deste projeto deve declarar explicitamente os itens abaixo.

### 4.1 Campos obrigatórios

```yaml
name:
purpose:
use_when:
do_not_use_when:
required_context:
relevant_files:
allowed_tools:
forbidden_actions:
execution_steps:
validation:
output_contract:
failure_modes:
examples:
```

### 4.2 Significado de cada campo

- `name`: nome curto e estável.
- `purpose`: problema que a skill resolve.
- `use_when`: gatilhos de ativação.
- `do_not_use_when`: situações em que a skill seria aplicação incorreta.
- `required_context`: contexto mínimo a ler antes de agir.
- `relevant_files`: arquivos, diretórios ou módulos prováveis.
- `allowed_tools`: tools externas, APIs, funções ou classes permitidas.
- `forbidden_actions`: ações que a skill proíbe.
- `execution_steps`: sequência operacional esperada.
- `validation`: checks obrigatórios antes de concluir.
- `output_contract`: como o agente deve relatar o trabalho.
- `failure_modes`: falhas comuns e como reagir.
- `examples`: exemplos concretos de ativação e execução.

## 5. Template padrão de skill

Use este template para escrever qualquer nova skill:

```yaml
name: session_persistence_skill
purpose: Garantir persistencia correta de sessao e estado por lead no agente de revenda

use_when:
  - o usuario pedir memoria de conversa
  - o fluxo depender de session_id entre multiplos turnos
  - houver risco de perda de estado entre mensagens

do_not_use_when:
  - a mudanca for apenas de texto de prompt
  - o problema estiver restrito a layout, frontend ou deploy

required_context:
  - ler o modulo do agente principal
  - localizar onde session_id e lead_id sao definidos
  - verificar se ha banco configurado
  - verificar como estado atual e lido e salvo

relevant_files:
  - app/agent/
  - app/state/
  - app/db/
  - app/orchestration/

allowed_tools:
  - Agent
  - Session storage
  - Database layer
  - State reducers

forbidden_actions:
  - assumir persistencia sem verificar storage real
  - colocar estado critico apenas no prompt
  - sobrescrever estado sem merge ou regra definida

execution_steps:
  - localizar o ponto de entrada do turno
  - mapear como lead_id vira session_id
  - verificar como o estado e carregado antes do run
  - verificar como o estado e salvo depois do run
  - corrigir o fluxo minimo necessario
  - validar com cenario de mais de uma mensagem

validation:
  - confirmar que a mesma sessao e reutilizada
  - confirmar que estado persiste entre runs
  - confirmar que nao depende apenas de chat history

output_contract:
  - resumir a mudanca em 2 a 5 pontos
  - indicar arquivos alterados
  - informar como foi validado
  - informar riscos restantes

failure_modes:
  - storage nao configurado
  - session_id recriado a cada turno
  - estado salvo mas nao relido
  - race condition durante flush de buffer

examples:
  - input: "o agente esquece que o lead quer financiamento"
    action: revisar persistencia de qualification_state
  - input: "cada mensagem abre um atendimento novo"
    action: revisar mapeamento entre lead_id e session_id
```

## 6. Fluxo operacional padrão de uma skill

Independentemente do domínio, toda skill deve orientar o coding agent a seguir esta ordem:

1. Entender o pedido exato do usuário.
2. Determinar se a skill realmente se aplica.
3. Ler somente o contexto mínimo necessário.
4. Localizar os pontos de código relevantes.
5. Fazer a menor mudança coerente.
6. Validar com testes, checks ou inspeção objetiva.
7. Reportar mudanças, validação e riscos.

### 6.1 Regras de decisão

Se a skill não se aplicar, o agente deve:

- não forçar uso da skill;
- escolher outra skill mais específica;
- ou seguir abordagem local simples, se o caso não justificar skill dedicada.

### 6.2 Regras de leitura de contexto

Antes de editar, a skill deve levar o agente a:

- localizar entrypoints;
- localizar tipos e contratos;
- localizar integrações reais;
- evitar leitura massiva desnecessária.

### 6.3 Regras de edição

Ao editar, a skill deve impor:

- mudanças pequenas;
- manutenção dos padrões do repositório;
- preservação de código fora do escopo;
- nada de refatoração paralela sem necessidade;
- nada de “melhorias oportunistas” fora do problema.

### 6.4 Regras de validação

Toda skill precisa definir ao menos um destes mecanismos:

- teste automatizado;
- execução local;
- inspeção estrutural verificável;
- comparação de contrato de entrada e saída.

Se não for possível validar, isso deve ser dito explicitamente no fechamento.

## 7. Anti-patterns de skills para coding LLMs

Estas práticas devem ser evitadas:

### 7.1 Skill descritiva demais e operacional de menos

Ruim:

- explica arquitetura, mas não orienta execução.

### 7.2 Skill ampla demais

Ruim:

- “skill de vendas” cobrindo tudo.

### 7.3 Skill sem `do_not_use_when`

Sem isso, o modelo tende a superativar a skill.

### 7.4 Skill sem validação

Se a skill não disser como validar, o modelo conclui cedo demais.

### 7.5 Skill que manda o modelo confiar no próprio julgamento para dados críticos

No nosso projeto, isso é proibido para:

- estoque;
- preço;
- ano;
- quilometragem;
- CRM;
- handoff;
- políticas de negócio.

### 7.6 Skill que usa prompt como banco

Estado operacional não deve depender apenas de histórico textual.

## 8. Como este framework se relaciona com Agno

A documentação do Agno orienta a base técnica do sistema. Este framework converte essa base em padrões de skill utilizáveis por coding agents.

### 8.1 Agent

No Agno, `Agent` é a unidade de execução conversacional. Para fins de skill:

- trate o agent como o núcleo que combina instruções, model, tools e contexto;
- não trate o prompt como fonte única de verdade;
- sempre procure onde o agent é construído e como recebe contexto.

### 8.2 Tools

No Agno, tools são funções que interagem com sistemas externos. Para fins de skill:

- use tool para ação real;
- não use tool para gerar texto persuasivo;
- não misture múltiplos efeitos colaterais na mesma tool;
- prefira input/output estruturados.

### 8.3 State

No Agno, session state mantém dados entre runs. Para fins de skill:

- use state para dados que influenciam próximos turnos;
- não jogue estado bruto inteiro no prompt;
- resuma estado ao injetar contexto no model.

### 8.4 Sessions

No Agno, sessões agrupam runs, histórico e estado. Para fins de skill:

- procure vínculo estável entre `lead_id` e `session_id`;
- trate perda de sessão como bug de produto, não detalhe cosmético;
- lembre que sem storage configurado a sessão não persiste de verdade.

### 8.5 Knowledge

No Agno, knowledge expande o acesso do agente a documentos e bases pesquisáveis. Para fins de skill:

- use para FAQ e conteúdo institucional;
- não use para estoque vivo ou status transacional;
- se o dado precisa estar atualizado em tempo real, skill deve privilegiar tool/API.

### 8.6 Database

No Agno, database sustenta persistência, memória, conhecimento e sessões. Para fins de skill:

- trate banco como requisito de produção;
- não aceite chat history como substituto de storage operacional;
- se o problema for continuidade, procure a camada de persistência primeiro.

### 8.7 Guardrails

No Agno, guardrails protegem entrada e execução. Para fins de skill:

- combine guardrail nativo com validação de negócio;
- não delegue controle comercial apenas ao modelo;
- use validators para bloquear saídas operacionalmente inválidas.

### 8.8 Deploy / AgentOS

AgentOS é camada de execução e operação. Para fins de skill:

- não usar deploy como substituto de modelagem correta;
- primeiro consertar contratos locais de agent, tools, state e sessão;
- depois empacotar e expor.

## 9. Skills-base do agente de revenda

Estas são as skills prioritárias do projeto, já descritas no formato correto para coding LLMs.

### 9.1 `vehicle_search_skill`

```yaml
name: vehicle_search_skill
purpose: Garantir que consultas e respostas sobre veiculos usem apenas fonte oficial de estoque

use_when:
  - o usuario pede busca por modelo, categoria, faixa de preco ou disponibilidade
  - o codigo atual responde sobre veiculos sem chamar ferramenta oficial
  - ha necessidade de corrigir fluxo de consulta a estoque

do_not_use_when:
  - o problema for apenas tom de texto sem impacto na consulta
  - a tarefa for exclusivamente sobre FAQ, CRM ou deploy

required_context:
  - ler a definicao do agent
  - localizar tools de estoque
  - localizar validadores de resposta
  - verificar como vehicle_focus e construido

relevant_files:
  - app/agent/
  - app/tools/estoque.py
  - app/services/estoque_service.py
  - app/validators/
  - app/orchestration/

allowed_tools:
  - consultar_estoque
  - vehicle focus state
  - response validator

forbidden_actions:
  - afirmar disponibilidade sem tool
  - retornar veiculo sintetizado pelo modelo
  - misturar busca de estoque com envio de mensagem

execution_steps:
  - localizar o fluxo atual de busca
  - verificar se a tool oficial existe e como retorna dados
  - garantir que a resposta use apenas retorno estruturado da tool
  - garantir que fallback seja claro quando nao houver resultado
  - ajustar validacao para bloquear mencoes sem tool call

validation:
  - confirmar que preco, ano, km e disponibilidade dependem de tool
  - confirmar que resposta sem resultado nao inventa alternativas
  - confirmar que validator bloqueia saida invalida

output_contract:
  - listar arquivos alterados
  - explicar como a consulta oficial foi garantida
  - informar como validou

failure_modes:
  - tool existe mas nao e chamada
  - tool retorna schema inconsistente
  - resposta final ignora o payload da tool

examples:
  - input: "o agente inventa carro quando nao acha no estoque"
    action: revisar consulta oficial e fallback
```

### 9.2 `faq_answer_skill`

```yaml
name: faq_answer_skill
purpose: Garantir que respostas institucionais usem base oficial e fallback humano quando necessario

use_when:
  - o usuario pede ajuste em respostas de FAQ
  - o agente responde politica de garantia, financiamento ou documentacao
  - ha necessidade de conectar ou corrigir knowledge/faq tool

do_not_use_when:
  - o problema for estoque vivo
  - a mudanca for apenas persistencia de estado

required_context:
  - localizar fonte de FAQ
  - verificar se a resposta vem de knowledge, YAML ou tool
  - localizar fallback para consultor humano

relevant_files:
  - app/tools/faq.py
  - app/services/faq_service.py
  - app/knowledge/
  - app/agent/

allowed_tools:
  - consultar_faq
  - knowledge retrieval

forbidden_actions:
  - responder politica sem fonte oficial
  - tratar ausencia de resposta como autorizacao para improvisar

execution_steps:
  - verificar fonte atual de FAQ
  - padronizar retorno estruturado
  - garantir fallback quando conteudo nao existir
  - ajustar instrucao do agent para nao improvisar

validation:
  - confirmar que perguntas conhecidas retornam resposta oficial
  - confirmar que perguntas desconhecidas caem em fallback

output_contract:
  - resumir ajuste da fonte oficial
  - informar comportamento de fallback

failure_modes:
  - faq incompleta
  - retrieval sem filtro adequado
  - agent improvisa apesar da ausencia de resposta
```

### 9.3 `qualification_flow_skill`

```yaml
name: qualification_flow_skill
purpose: Garantir que a qualificacao comercial seja controlada pelo backend e nao pelo impulso do modelo

use_when:
  - o usuario relatar perguntas repetidas
  - o agente estiver qualificando fora de ordem
  - houver necessidade de respeitar next_question e campos pendentes

do_not_use_when:
  - a tarefa for apenas integrar uma API de estoque
  - o problema estiver apenas no conteudo do FAQ

required_context:
  - localizar pre_response_analysis
  - localizar estado de qualificacao
  - verificar como next_question e calculado
  - verificar como o agent recebe esse contexto

relevant_files:
  - app/orchestration/pre_response_analysis.py
  - app/state/
  - app/agent/
  - app/validators/

allowed_tools:
  - obter_proxima_pergunta
  - qualification state
  - response validator

forbidden_actions:
  - deixar o modelo escolher perguntas livremente
  - repetir pergunta ja respondida
  - ignorar pedido atual do lead para forcar qualificacao

execution_steps:
  - mapear o fluxo de campos pendentes
  - verificar de onde vem a proxima pergunta permitida
  - garantir injecao clara desse dado no contexto do agent
  - reforcar validator para bloquear repeticao ou ordem invalida

validation:
  - confirmar que o agente responde a duvida antes de qualificar
  - confirmar que no maximo uma pergunta nova e feita por turno
  - confirmar que perguntas respondidas nao reaparecem

output_contract:
  - explicar como o controle do backend foi preservado
  - informar checks de repeticao e ordem

failure_modes:
  - next_question ausente
  - estado desatualizado
  - validator permissivo demais
```

### 9.4 `session_persistence_skill`

```yaml
name: session_persistence_skill
purpose: Garantir continuidade de conversa e estado entre multiplos turnos do mesmo lead

use_when:
  - o agente esquece informacoes anteriores
  - cada mensagem abre uma sessao nova
  - estado existe no codigo, mas nao persiste na pratica

do_not_use_when:
  - o problema for apenas copywriting
  - a tarefa estiver limitada a um endpoint sem relacao com sessao

required_context:
  - localizar session_id
  - localizar lead_id
  - verificar storage configurado
  - verificar save/load de estado

relevant_files:
  - app/orchestration/
  - app/state/
  - app/db/
  - app/agent/

allowed_tools:
  - session storage
  - database layer
  - state reducers

forbidden_actions:
  - depender apenas de chat history
  - reconstruir sessao por heuristica fraca
  - salvar estado sem reler depois

execution_steps:
  - mapear o ciclo de vida da sessao
  - verificar relacao lead_id -> session_id
  - verificar leitura do estado antes do run
  - verificar persistencia do estado depois do run
  - corrigir o menor trecho necessario

validation:
  - confirmar reuso da mesma sessao
  - confirmar persistencia de qualification_state e vehicle_focus
  - confirmar continuidade apos mais de um turno

output_contract:
  - descrever a correcao de persistencia
  - indicar como o fluxo foi validado

failure_modes:
  - storage inexistente
  - session_id recriado indevidamente
  - save sem load
```

### 9.5 `handoff_skill`

```yaml
name: handoff_skill
purpose: Garantir escalacao segura para vendedor humano quando o fluxo exigir

use_when:
  - o usuario pedir humano
  - houver bloqueio operacional
  - politica exigir transferencia

do_not_use_when:
  - o problema puder ser resolvido com consulta oficial simples
  - o pedido for apenas informacional e coberto por FAQ/estoque

required_context:
  - localizar regras de handoff
  - localizar tool de escalacao
  - verificar como motivo e registrado
  - verificar como o estado marca handoff concluido

relevant_files:
  - app/tools/crm.py
  - app/services/crm_service.py
  - app/state/
  - app/validators/

allowed_tools:
  - escalar_para_vendedor
  - registrar_nota_crm

forbidden_actions:
  - prometer handoff sem tool
  - acionar handoff sem registrar motivo
  - continuar qualificando apos pedido claro de humano

execution_steps:
  - localizar regra atual de escalacao
  - verificar se tool existe e registra motivo
  - garantir que resposta final reflita status real do handoff
  - reforcar validator para pedido explicito de humano

validation:
  - confirmar que pedido de humano dispara fluxo real
  - confirmar que ha registro no CRM
  - confirmar que a resposta nao promete o que nao executou

output_contract:
  - explicar o fluxo de escalacao
  - informar como a execucao real foi garantida

failure_modes:
  - resposta promete transferencia sem chamada real
  - CRM nao registra evento
  - agente insiste em continuar o fluxo
```

## 10. Boas práticas de saída para Codex, Claude e similares

Uma skill também deve influenciar como o agente fecha o trabalho.

### 10.1 Em caso de sucesso

O agente deve:

- resumir o que mudou;
- citar arquivos alterados;
- explicar como validou;
- apontar riscos residuais.

### 10.2 Em caso de bloqueio

O agente deve:

- descrever o bloqueio real;
- dizer o que conseguiu verificar;
- evitar fingir conclusão;
- apontar o próximo passo objetivo.

### 10.3 Em caso de incerteza

O agente deve:

- explicitar a suposição;
- reduzir o escopo da mudança;
- preferir comportamento seguro;
- não inventar integrações, schemas ou fluxos.

## 11. Checklist de revisão de skill

Antes de considerar uma skill pronta, confirme:

- ela tem `use_when` e `do_not_use_when`;
- ela define contexto mínimo;
- ela delimita arquivos ou módulos relevantes;
- ela proíbe ações perigosas;
- ela define passos executáveis;
- ela define validação;
- ela define contrato de saída;
- ela lista falhas comuns;
- ela inclui exemplos reais do projeto.

## 12. Conclusão

Para este projeto, skill boa não é um texto bonito sobre arquitetura. Skill boa é uma peça operacional que ajuda um coding LLM a:

- escolher a abordagem certa;
- ler menos contexto;
- editar com mais precisão;
- usar Agno do jeito correto;
- validar antes de encerrar;
- evitar alucinação operacional.

O papel do Agno continua central:

- `Agent` para execução conversacional;
- `Tools` para ação real;
- `State` e `Sessions` para continuidade;
- `Knowledge` para base institucional;
- `Database` para persistência;
- `Guardrails` para proteção;
- `AgentOS` para operação.

Mas, para Codex, Claude e agentes semelhantes, isso só vira produtividade confiável quando essas capacidades são descritas em skills com contrato operacional claro.
