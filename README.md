> 🔗 **Repositório GitHub:** https://github.com/Jowltenha/IT_Helpdesk_Agent

# IT Helpdesk Agent - Arquitetura de Agentes de IA Desacoplados

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Assíncrono-009688.svg)](https://fastapi.tiangolo.com/)
[![OpenAI Agents SDK](https://img.shields.io/badge/OpenAI%20Agents%20SDK-0.21.0-412991.svg)](https://github.com/openai/openai-agents-python)
[![n8n Orchestrator](https://img.shields.io/badge/n8n-Orquestração%20Multi--Agente-ea580c.svg)](https://n8n.io/)
[![MCP](https://img.shields.io/badge/Model%20Context%20Protocol-2.0.0-f59e0b.svg)](https://modelcontextprotocol.io/)

Este repositório contém a implementação do **Sistema de Agentes Inteligentes de Suporte de TI Corporativo**, contemplando triagem diagnóstica N1, auto-remediação técnica N2 e orquestração assíncrona.

> 📌 **Alinhamento Arquitetural:** O projeto atende integralmente aos **9 componentes do sistema definidos no Slide 8** e às correções da **Rubrica 12**.

---

## 🎥 Vídeos e relatórios de cada TP

| TP | Entrega | Vídeo | Documento principal |
| :-: | :--- | :--- | :--- |
| **TP1** | Componente funcional inicial (agente de triagem com saída Pydantic) | [youtu.be/OoO9e0G7Xfc](https://youtu.be/OoO9e0G7Xfc) | [`spec/especificacao_projeto.md`](spec/especificacao_projeto.md) · [`prompts/prompt_helpdesk.md`](prompts/prompt_helpdesk.md) |
| **TP2** | Protótipo completo (ferramentas, RAG, memória, prompt chaining, avaliação A/B) | [youtu.be/qQNr5Xv4llI](https://youtu.be/qQNr5Xv4llI) | [`relatorios/RELATORIO_TECNICO.md`](relatorios/RELATORIO_TECNICO.md) |
| **TP3** | Dois agentes desacoplados com API REST assíncrona | [youtu.be/OstUiLyFwWU](https://youtu.be/OstUiLyFwWU) | [`relatorios/RELATORIO_TECNICO_TP3.md`](relatorios/RELATORIO_TECNICO_TP3.md) |
| **TP4** | Orquestração assíncrona no n8n, Supervisor, hooks, skills e subagentes | [youtu.be/Ns615Y2H_-U](https://youtu.be/Ns615Y2H_-U) | [`relatorios/RELATORIO_TECNICO_TP4.md`](relatorios/RELATORIO_TECNICO_TP4.md) |
| **TP5** | MCP, error handling, testes regressivos e contratos por agente | [youtu.be/un4vYjEExnM](https://youtu.be/un4vYjEExnM) | [`relatorios/RELATORIO_TECNICO_TP5.md`](relatorios/RELATORIO_TECNICO_TP5.md) |

---

## ✅ Rubrica → onde está no projeto

| # | Item da rubrica | Evidência |
| :-: | :--- | :--- |
| **1** | **Primeiro componente: prompts estruturados e SDK Python** | |
| 1.1 | Agente com `Agent`, `Runner` e `instructions` | [`agent1/runner.py`](agent1/runner.py): `Agent(instructions=SYSTEM_INSTRUCTION…)`, `Runner.run` |
| 1.2 | Prompt com anatomia definida | `SYSTEM_INSTRUCTION` (papel, segurança, ferramentas, raciocínio, política, mensagem ao colaborador, formato); [`prompts/prompt_helpdesk.md`](prompts/prompt_helpdesk.md) (anatomia do TP1) |
| 1.3 | Saída JSON com `output_type` | `output_type=MarkdownTolerantOutputSchema(HelpdeskResponse)` em [`agent1/runner.py`](agent1/runner.py); modelo em [`agent1/models.py`](agent1/models.py) |
| 1.4 | Decisões de design justificadas | [`spec/especificacao_projeto.md`](spec/especificacao_projeto.md); retrospectiva no [`relatório do TP5`](relatorios/RELATORIO_TECNICO_TP5.md) §7 |
| **2** | **Ferramentas, raciocínio encadeado e memória** | |
| 2.1 | Ferramentas Python para dados externos | [`agent1/tools.py`](agent1/tools.py): `check_system_status`, `lookup_user_account`, `query_troubleshooting_kb`, `get_ticket_status` |
| 2.2 | Pipeline de raciocínio encadeado | [`prompts/prompt_chaining.py`](prompts/prompt_chaining.py) (4 etapas, Least-to-Most) e as 4 etapas de `reasoning_steps` no Agente 1 |
| 2.3 | Saídas tipadas com Pydantic | [`agent1/models.py`](agent1/models.py), [`agent2/models.py`](agent2/models.py) (`Literal`, validadores) |
| 2.4 | Memória com `SQLiteSession` | [`agent1/runner.py`](agent1/runner.py) (`SQLiteSession(session_id, db_path)`), [`agent1/memory.py`](agent1/memory.py) |
| 2.5 | Avaliação com critérios documentados | [`evaluation/`](evaluation/): benchmark A/B, [`final_prompt_evaluation.md`](evaluation/final_prompt_evaluation.md), [`reflection_log.md`](evaluation/reflection_log.md) |
| **3** | **FastAPI e contrato inicial** | |
| 3.1 | Ferramentas para dado estruturado e não estruturado | Estruturado: [`agent1/data/*.json`](agent1/data/) + tabela de chamados do n8n. Não estruturado: [`agent1/kb/*.md`](agent1/kb/) via RAG com chunks ([`agent1/rag.py`](agent1/rag.py)) |
| 3.2 | Raciocínio encadeado para fluxos complexos | Agente 1 → Supervisor → Agente 2 → SLA, cada etapa com entrada e saída tipadas |
| 3.3 | Pydantic em múltiplas etapas | `HelpdeskResponse` → `RemediationRequest`/`RemediationResponse` → schemas MCP ([`agent1/mcp/server.py`](agent1/mcp/server.py)) |
| 3.4 | Sessões contínuas com `SQLiteSession` | Um `session_id` por conversa no chatbot ([`chatbot/app.py`](chatbot/app.py)) |
| 3.5 | Reavaliação continuada com critérios formais | [`tests/REGRESSION_TESTS.md`](tests/REGRESSION_TESTS.md) (6 cenários, 40 asserções *must*), calibração do RAG ([`tests/calibrate_rag.py`](tests/calibrate_rag.py)) |
| 3.6 | Diagrama de arquitetura com justificativas | [`diagrama_arquitetura_final.svg`](diagrama_arquitetura_final.svg) e [`integration/api_contract.md`](integration/api_contract.md) §5 |
| **4** | **n8n, contratos, skills e hooks** | |
| 4.1 | Endpoints `POST /run` e `GET /status` | [`agent1/app.py`](agent1/app.py), [`agent2/app.py`](agent2/app.py) |
| 4.2 | `BackgroundTasks` (sem bloquear a API) | `background_tasks.add_task(...)` nos dois `app.py`; `/run` responde 202 na hora |
| 4.3 | Avaliação das iterações de prompt | Prompt v1 → v6 registrado em [`agent1/CLAUDE.md`](agent1/CLAUDE.md) (camada 5) e no [`relatório do TP5`](relatorios/RELATORIO_TECNICO_TP5.md) §1 e §9 |
| 4.4 | `CLAUDE.md` e artefatos Markdown | [`CLAUDE.md`](CLAUDE.md), [`agent1/CLAUDE.md`](agent1/CLAUDE.md), [`agent2/CLAUDE.md`](agent2/CLAUDE.md), `AGENTS.md`, `TASK.md`, `TOOLS.md` |
| 4.5 | Contrato formal da API | [`integration/api_contract.md`](integration/api_contract.md), [`agent1/TOOLS.md`](agent1/TOOLS.md), [`agent2/TOOLS.md`](agent2/TOOLS.md) |
| **5** | **MCP, testes e observabilidade** | |
| 5.1 | n8n com nó HTTP e polling de status | [`workflows/tp5_main_orchestration_workflow.json`](workflows/tp5_main_orchestration_workflow.json): `POST /run` → `Wait 3 s` → `GET /status` → `Switch` |
| 5.2 | `SKILL.md` com frontmatter YAML | [`agent1/SKILL.md`](agent1/SKILL.md), [`agent2/SKILL.md`](agent2/SKILL.md) |
| 5.3 | Subagentes com frontmatter e contexto isolado | [`agent1/subagents/kb_researcher.md`](agent1/subagents/kb_researcher.md), [`agent2/subagents/sla_auditor.md`](agent2/subagents/sla_auditor.md) |
| 5.4 | Hooks de ciclo de vida | [`agent1/hooks/pre_tool_validator.py`](agent1/hooks/pre_tool_validator.py) (PreToolUse), [`agent2/hooks/post_tool_auditor.py`](agent2/hooks/post_tool_auditor.py) (PostToolUse) |
| 5.5 | Sub-workflow reutilizável no n8n | [`workflows/tp5_subworkflow_sla_calculator.json`](workflows/tp5_subworkflow_sla_calculator.json) |
| 5.6 | Arquitetura final, contratos, diagrama e execução ao vivo | [`diagrama_arquitetura_final.svg`](diagrama_arquitetura_final.svg), contratos acima, demonstração pelo chatbot com pergunta estruturada e não estruturada, [`tests/REGRESSION_TESTS.md`](tests/REGRESSION_TESTS.md) |

---

## 🏛️ Matriz dos 9 Componentes da Arquitetura (Slide 8)

| #Req | Componente do Sistema | Implementação no Projeto | Responsabilidade Técnica |
| :---: | :--- | :--- | :--- |
| **1** | **Dois agentes Python independentes** | `agent1/` e `agent2/` | Pastas e microserviços desacoplados: Agente 1 (Triagem N1) e Agente 2 (Auto-Remediação N2 / ITSM). |
| **2** | **Memória persistente com `SQLiteSession`** | `agent1/memory.py` | Implementada exclusivamente no Agente 1 via `agents.memory.SQLiteSession` do OpenAI Agents SDK (`agent1_sessions.db`). |
| **3** | **RAG por Embeddings Vetoriais** | `agent1/rag.py` | Busca semântica densa com similaridade de cosseno para recuperação de procedimentos SOP da Base de Conhecimento. |
| **4** | **APIs REST dos 2 agentes (`/run` e `/status`)** | `agent1/app.py` & `agent2/app.py` | FastAPI assíncrono: `POST /run` (retorna `202 Accepted` com `task_id` imediato) e `GET /status/{task_id}` com `BackgroundTasks`. |
| **5** | **Workflow n8n com invocação assíncrona & polling** | `workflows/tp5_main_orchestration_workflow.json` | O webhook responde `202 + ticket_id` imediatamente (sem esperar os agentes); em segundo plano, cada agente tem laço `Wait 3s → GET /status → Switch` que volta ao Wait enquanto `pending`; o Merge recebe as respostas dos dois agentes; o status fica consultável em `GET /webhook/helpdesk-status`. |
| **6** | **Servidor MCP expondo ferramentas de agente** | `agent1/mcp/server.py` | FastMCP com `@mcp.tool()` e schemas Pydantic de entrada e saída expondo `check_system_status`, `lookup_user_account`, `query_troubleshooting_kb` e `get_ticket_status` (contrato em `agent1/TOOLS.md` §5). |
| **7** | **Orquestração dos dois agentes no n8n** | `workflows/` | Roteamento condicional (If/Switch) que analisa o laudo do Agente 1, aciona o Agente 2 e executa o merge dos dados. |
| **8** | **Terceiro agente dentro do n8n (Agent node)** | Nó de Agente LLM no n8n | Agente cognitivo encarregado de classificar se o incidente exige intervenção e coordenar o merge dos pareceres. |
| **9** | **Gatilho (trigger) único que dispara o n8n** | `chatbot/app.py` | **Chatbot Corporativo Web (Chainlit)** conectado via Webhook HTTP ao n8n, mantendo `session_id` persistente. |

---

## 🖼️ Diagrama de Arquitetura (versão final)

A arquitetura final, com os 9 componentes do Slide 8 numerados e o que foi acrescentado no TP5 (Error Workflow, X-API-Key, chunks no RAG, trace e status do chamado):

![Diagrama de Arquitetura Final](diagrama_arquitetura_final.svg)

*O diagrama anterior (TP4), [`diagrama_arquitetura_9_componentes.svg`](diagrama_arquitetura_9_componentes.svg), fica como histórico.*

---

## 📁 Estrutura do Repositório

```text
IT_Helpdesk_Agent/
├── agent1/                         # COMPONENTES 1, 2, 3, 4, 6 (TP3/TP4): Agente 1 (Triagem N1 - Porta 8001)
│   ├── app.py                      # FastAPI App (POST /run 202, GET /status/{task_id}, GET /health)
│   ├── runner.py                   # HelpdeskAgentRunner com OpenAI Agents SDK (Agent + Runner)
│   ├── models.py                   # Modelos Pydantic v2: RunRequest, HelpdeskResponse, TaskStatus
│   ├── tools.py                    # Ferramentas (@function_tool) com interceptação de Hook
│   ├── memory.py                   # SQLiteSession oficial do SDK (agent1_sessions.db)
│   ├── rag.py                      # VectorEmbeddingRAG (Vetores Densos de Embeddings + Cosseno)
│   ├── kb/                         # DADO NÃO ESTRUTURADO: artigos KB-101..104 e manuais KB-201/202 (Markdown)
│   ├── data/                       # DADO ESTRUTURADO: active_directory.json, system_status.json
│   ├── security.py                 # Autenticação X-API-Key (TP5)
│   ├── mcp/server.py               # Servidor MCP FastMCP + schemas Pydantic (#Req 6, TP5)
│   ├── mcp/client_demo.py          # Prova de integração MCP (cliente + Agents SDK)
│   ├── test_agent1_unit.py         # 54 testes offline (pytest) — TP5
│   ├── TASK.md · TOOLS.md          # Contratos formais de tarefas e ferramentas (TP5)
│   ├── settings.json               # Governança formal: políticas allow, deny, ask e hooks
│   ├── SKILL.md                    # Skill reutilizável: active-directory-diagnostics
│   ├── hooks/                      # Hooks de segurança automatizados
│   │   ├── pre_tool_validator.py   # Hook PreToolUse: sanitização de entrada e validação de e-mails
│   │   ├── test_hook.py            # Teste verificável do hook PreToolUse
│   │   └── hook_audit.log          # Trilha de auditoria gerada pelo hook
│   ├── subagents/                  # Subagentes especializados com isolamento de contexto
│   │   └── kb_researcher.md        # Subagente pesquisador de SOPs da Base de Conhecimento
│   ├── test_agent1_api.py          # Testes automatizados de API e polling
│   ├── AGENTS.md                   # Catálogo formal de contratos de entrada e saída
│   └── CLAUDE.md                   # Fonte única de verdade técnica do Agente 1
│
├── agent2/                         # COMPONENTES 1, 4 (TP3/TP4): Agente 2 (Auto-Remediação N2 - Porta 8002)
│   ├── app.py                      # FastAPI App (POST /run 202, GET /status/{task_id}, GET /health)
│   ├── runner.py                   # RemediationAgentRunner assíncrono com gravação real de logs
│   ├── models.py                   # Pydantic v2: RemediationRequest, RemediationResponse
│   ├── tools.py                    # Ferramentas: unlock_user_account, vpn_failover, dispatch_sla
│   ├── data/active_directory.json  # DADO ESTRUTURADO: estado inicial do AD
│   ├── settings.json               # Governança formal: políticas allow, deny, ask
│   ├── SKILL.md                    # Skill reutilizável: sla-incident-dispatch
│   ├── hooks/                      # Hooks de segurança e compliance
│   │   ├── post_tool_auditor.py    # Hook PostToolUse: hash SHA-256 e integridade SOX/LGPD
│   │   ├── test_hook.py            # Teste verificável do hook PostToolUse
│   │   └── security_audit.log      # Trilha de auditoria criptográfica
│   ├── subagents/                  # Subagentes especializados
│   │   └── sla_auditor.md          # Subagente auditor de conformidade de SLA e ITSM
│   ├── test_agent2_api.py          # Testes automatizados de API e auditoria
│   ├── test_agent2_unit.py         # 27 testes offline (pytest) — TP5
│   ├── security.py                 # Autenticação X-API-Key (TP5)
│   ├── TASK.md · TOOLS.md          # Contratos formais de tarefas e ferramentas (TP5)
│   ├── AGENTS.md                   # Catálogo formal de contratos do Agente 2
│   └── CLAUDE.md                   # Fonte única de verdade técnica do Agente 2
│
├── chatbot/                        # COMPONENTE 9: Gatilho Unificado de Entrada
│   ├── app.py                      # Chatbot Corporativo Web (Chainlit) via Webhook n8n
│   └── README.md                   # Instruções de execução do Chainlit
│
├── workflows/                      # COMPONENTES 5, 7, 8: Orquestração no n8n (TP3 → TP5)
│   ├── tp5_main_orchestration_workflow.json  # TP5: principal com config em Data Table, X-API-Key e Stop and Error
│   ├── tp5_error_handler_workflow.json       # TP5: Error Trigger → Discord + Data Table helpdesk_alerts
│   ├── tp5_subworkflow_sla_calculator.json   # TP5: export atual do sub-workflow de SLA
│   ├── tp4_main_orchestration_workflow.json  # Workflow TP4 com AI Agent Node, Sub-workflow e Merge
│   ├── tp4_subworkflow_sla_calculator.json   # Sub-workflow modular reutilizável de SLA
│   ├── tp3_full_orchestration_workflow.json  # Workflow base dos 9 componentes do Slide 8
│   ├── tp3_agent1_trigger_workflow.json      # Workflow unitário de teste do Agente 1
│   └── README.md                   # Guia de importação e nós do n8n
│
├── tests/                          # TP5: testes regressivos ponta a ponta (via n8n)
│   ├── REGRESSION_TESTS.md         # 6 cenários: input, esperado, resultado real
│   ├── run_regression.py           # Executor da suíte (python tests/run_regression.py --with-outage)
│   ├── probe_baseline.py           # Sonda de casos de borda (antes/depois do TP5)
│   ├── calibrate_rag.py            # Calibração do limiar de similaridade do RAG
│   └── results/                    # Evidências JSON de cada execução
│
├── spec/                           # Documentação e Especificações Técnicas
│   └── especificacao_projeto.md    # Especificação detalhada dos 9 componentes do Slide 8
│
├── evaluation/                     # Avaliação Comparativa de Prompts
│   ├── evaluate.py                 # Benchmark das variantes A, B e C
│   ├── eval_results_final.json     # Resultados numéricos consolidados
│   └── final_prompt_evaluation.md  # Relatório analítico e diagnóstico de prompt ineficaz
│
├── diagrama_arquitetura_9_componentes.svg  # Imagem vetorial oficial da arquitetura (Slide 8)
├── visualizar_diagrama.html                # Visualizador web interativo do diagrama
├── relatorios/                             # Relatórios técnicos (TP1/TP2, TP3, TP4) e notas para Obsidian
│   ├── RELATORIO_TECNICO_TP5.md            # Relatório final do TP5 (aprimoramentos, MCP, segurança, testes, retrospectiva)
│   ├── RELATORIO_TECNICO_TP4.md            # Relatório Técnico Completo de Entrega do TP4
│   └── RELATORIO_TECNICO_TP4_OBSIDIAN.md   # Relatório formatado com tags e links para Obsidian
├── prints/                                 # Capturas de tela usadas nos relatórios
└── README.md                               # Este arquivo
```

---

## 🚀 Como Executar o Sistema Completo

> **Instalação numa máquina nova (ex.: laboratório):** siga o [**INSTALACAO.md**](INSTALACAO.md), que cobre o proxy 9Router, o `.env`, o n8n no Docker (Data Tables, credenciais e importação dos workflows) e a verificação final. Dependências: [`requirements.txt`](requirements.txt).

### 1. Ativar o Ambiente Virtual
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Iniciar o Agente 1 (Triagem N1 - Porta 8001)
```bash
uvicorn agent1.app:app --host 0.0.0.0 --port 8001
```

### 3. Iniciar o Agente 2 (Auto-Remediação N2 - Porta 8002)
```bash
uvicorn agent2.app:app --host 0.0.0.0 --port 8002
```

### 4. Iniciar o Chatbot Corporativo Web (Chainlit - Porta 8000)
```bash
python chatbot/run_chainlit.py run chatbot/app.py -w
```
Acesse `http://localhost:8000` no navegador para interagir com o agente.

### 5. Servidor MCP do Agente 1
```bash
python -m agent1.mcp.server                       # stdio (Claude Code: já registrado em .mcp.json)
python -m agent1.mcp.client_demo --agent          # prova de integração (cliente MCP + Agents SDK)
```

### 6. Executar a Suíte de Testes Automatizados
```bash
# Testes offline (sem LLM) dos dois agentes:
python -m pytest agent1/test_agent1_unit.py agent2/test_agent2_unit.py -q

# Testes regressivos ponta a ponta via n8n (6 cenários, inclui queda do Agente 2):
python tests/run_regression.py --with-outage

# Teste da API do Agente 1:
python agent1/test_agent1_api.py

# Teste da API do Agente 2:
python agent2/test_agent2_api.py

# Benchmark de Avaliação de Prompts:
python evaluation/evaluate.py
```

---

## 📡 Exemplos de Chamadas cURL às APIs REST

### Agente 1: Triagem Assíncrona N1
```bash
# Disparo do Chamado (Retorna 202 Accepted + task_id imediatamente)
# TP5: as APIs exigem o header X-API-Key (valor de AGENT1_API_TOKEN / AGENT2_API_TOKEN no .env)
curl -X POST http://localhost:8001/run \
  -H "Content-Type: application/json" -H "X-API-Key: $AGENT1_API_TOKEN" \
  -d '{
    "user_prompt": "Não consigo acessar a folha de pagamento. Erro 403 Acesso Negado. E-mail maria.souza@empresa.com. Urgente até 17h.",
    "session_id": "sessao_demo_01"
  }'

# Consulta do Laudo Estruturado (Polling em GET /status)
curl -H "X-API-Key: $AGENT1_API_TOKEN" http://localhost:8001/status/{task_id}
```

### Agente 2: Auto-Remediação N2
```bash
# Disparo da Remediação
curl -X POST http://localhost:8002/run \
  -H "Content-Type: application/json" -H "X-API-Key: $AGENT2_API_TOKEN" \
  -d '{
    "ticket_id": "TCK-40301-BR",
    "user_email": "maria.souza@empresa.com",
    "category": "Acessos/Senhas",
    "severity": "Alta",
    "recommended_action": "Solicitar desbloqueio da conta no Active Directory.",
    "requires_human_escalation": false,
    "action_type": "UNLOCK_ACCOUNT"
  }'

# Consulta da Trilha de Auditoria e SLA
curl -H "X-API-Key: $AGENT2_API_TOKEN" http://localhost:8002/status/{task_id}
```

---

## 📊 Conformidade das Entregas (Rubrica 12)

1. **Gatilho de Entrada Definido:** Chatbot Corporativo Web (Chainlit via Webhook), abandonando opções genéricas.
2. **Diagrama em Formato de Imagem:** Entregue em vetor SVG de alta fidelidade (`diagrama_arquitetura_9_componentes.svg`) com todos os 9 componentes numerados do Slide 8.
3. **Descrição Textual dos 9 Componentes:** Descrição arquitetural completa em `spec/especificacao_projeto.md` cobrindo os 9 componentes sistêmicos.
4. **Core com OpenAI Agents SDK:** Agente 1 e Agente 2 estruturados com `Agent`, `Runner`, `tools` e `output_type=HelpdeskResponse`.
5. **Eliminação de Respostas Prontas:** Remoção de mocks fingidos e gravação dos logs reais em `execution_log.json`.
6. **RAG por Embeddings:** Substituição de TF-IDF por vetores densos de embeddings e similaridade de cosseno.
7. **Memória Persistente:** SQLite oficial do SDK (`SQLiteSession`).
8. **Servidor MCP:** FastMCP em `agent1/mcp/server.py`, com schemas Pydantic de entrada e saída.

## ✅ Entregas do TP5

| Entrega | Onde |
| :--- | :--- |
| Relatório final | [`relatorios/RELATORIO_TECNICO_TP5.md`](relatorios/RELATORIO_TECNICO_TP5.md) |
| Contratos do Agente 1 | [`agent1/AGENTS.md`](agent1/AGENTS.md) · [`agent1/TASK.md`](agent1/TASK.md) · [`agent1/TOOLS.md`](agent1/TOOLS.md) · [`agent1/CLAUDE.md`](agent1/CLAUDE.md) |
| Contratos do Agente 2 | [`agent2/AGENTS.md`](agent2/AGENTS.md) · [`agent2/TASK.md`](agent2/TASK.md) · [`agent2/TOOLS.md`](agent2/TOOLS.md) · [`agent2/CLAUDE.md`](agent2/CLAUDE.md) |
| Servidor MCP | [`agent1/mcp/`](agent1/mcp/) |
| Workflows com error handling | [`workflows/`](workflows/) (`tp5_*.json`) |
| Testes regressivos | [`tests/REGRESSION_TESTS.md`](tests/REGRESSION_TESTS.md) |
