> 🔗 **Repositório GitHub:** https://github.com/Jowltenha/IT_Helpdesk_Agent

# Contrato de Integração: APIs REST dos agentes e orquestração no n8n (versão final)

Este documento define como os sistemas consumidores (o **n8n** e, em contingência, o **chatbot**) conversam com os dois agentes:
- endereços, autenticação, schemas Pydantic de entrada e saída;
- ciclo de vida assíncrono e códigos de erro;
- como o n8n encadeia as chamadas.

Os detalhes internos de cada agente estão nos contratos próprios: [`agent1/AGENTS.md`](../agent1/AGENTS.md), [`agent1/TOOLS.md`](../agent1/TOOLS.md), [`agent2/AGENTS.md`](../agent2/AGENTS.md) e [`agent2/TOOLS.md`](../agent2/TOOLS.md).

> **Histórico:** a primeira versão deste contrato é do TP3. Desta para aquela, mudaram: autenticação `X-API-Key` (TP5), `GET /trace` (TP5), campo `user_message` (TP5), contrato de entrada estrito do Agente 2 (TP5) e o fluxo assíncrono completo no n8n (correção do TP4).

---

## 1. Serviços

| Serviço | Porta | Responsabilidade | Implementação |
| :--- | :-: | :--- | :--- |
| **Agente 1, Triagem N1** | `8001` | Entende o chamado em linguagem natural, consulta ferramentas e dados, devolve o laudo | `agent1/app.py` (FastAPI) |
| **Agente 2, Remediação N2** | `8002` | Executa ações privilegiadas a partir de dados estruturados (política em código) | `agent2/app.py` (FastAPI) |

Do container do n8n, os agentes são acessados por `http://local:8001` e `http://local:8002`, porque o host `local` aponta para a máquina real. Esses endereços ficam na Data Table `helpdesk_config`, e não no workflow.

## 2. Regras comuns aos dois agentes

| Regra | Detalhe |
| :--- | :--- |
| **Assíncrono** | `POST /run` responde **202 Accepted** na hora, com um `task_id`. O processamento roda em `BackgroundTasks`, e o resultado é consultado por polling em `GET /status/{task_id}`. |
| **Autenticação** | Cabeçalho **`X-API-Key`** obrigatório em `/run`, `/status` e `/trace`. Valor em `AGENT1_API_TOKEN` / `AGENT2_API_TOKEN` (`.env`). No n8n, fica nas credenciais *Helpdesk Agent N - X-API-Key*. |
| **Validação** | Corpo validado por Pydantic v2. Entrada inválida → **422** com o campo e o motivo. |
| **Timeout** | Cada tarefa tem no máximo 100 s. Depois disso, vira `status=error` com `AGENT1_TIMEOUT` / `AGENT2_TIMEOUT`. |
| **Sem resposta inventada** | Falha vira `status=error` com a mensagem real. Nunca há resultado simulado. |
| **Saúde** | `GET /health` sem autenticação: versão, versão do prompt, se a autenticação está ativa e tarefas em andamento. |

**Ciclo de vida de uma tarefa:**

```
POST /run ──202──► pending ──► done   (result preenchido)
                         └───► error  (error preenchido: exceção, timeout ou falha do LLM)
```

**Códigos HTTP:**

| Código | Quando |
| :-: | :--- |
| `202` | Tarefa aceita (`POST /run`) |
| `200` | Consulta de status ou trace |
| `401` | `X-API-Key` ausente ou inválida |
| `404` | `task_id` inexistente |
| `422` | Corpo fora do contrato (ex.: e-mail externo no Agente 2) |

---

## 3. Agente 1: Triagem N1 (`:8001`)

### 3.1 `POST /run`

**Entrada (`RunRequest`):**

| Campo | Tipo | Regra |
| :--- | :--- | :--- |
| `user_prompt` | string | obrigatório, 3–4000 caracteres |
| `session_id` | string | opcional (padrão `default_session`), `^[A-Za-z0-9_.:-]+$`. Chave da memória `SQLiteSession`. |

```json
{ "user_prompt": "Não consigo acessar a folha de pagamento, erro 403. maria.souza@empresa.com", "session_id": "user_session_a1b2c3" }
```

**Saída (202, `TaskInitiatedResponse`):**
```json
{ "task_id": "task_07c5cf322d50", "status": "pending", "message": "Chamado recebido com sucesso. ..." }
```

### 3.2 `GET /status/{task_id}`

**Saída (`TaskStatusResponse`):** `{task_id, status, created_at, completed_at, result, error}`. Quando `status=done`, o `result` é um **`HelpdeskResponse`**. Exemplo real, da execução `task_07c5cf322d50`:

```json
{
  "user_message": "Sua conta está bloqueada, e foi isso que causou o erro ao abrir a folha de pagamento. O sistema da folha está funcionando normalmente. Um técnico da equipe de suporte vai entrar em contato…",
  "ticket_summary": "Erro 403 na folha de pagamento, conta bloqueada",
  "category": "Acessos/Senhas",
  "severity": "Alta",
  "recommended_action": "1. Encaminhar ao N2 para redefinição da conta bloqueada… 2. Confirmar a identidade da colaboradora…",
  "requires_human_escalation": true,
  "user_email": "maria.souza@empresa.com",
  "reasoning_steps": ["…4 etapas…"],
  "tools_invoked": ["check_system_status", "lookup_user_account", "query_troubleshooting_kb"],
  "security_flags": [],
  "confidence_score": 0.92
}
```

| Campo | Para quem | Origem |
| :--- | :--- | :--- |
| `user_message` | **Colaborador** (único texto mostrado no chatbot) | IA, sem jargão, cortada em 600 caracteres |
| `category` / `severity` | n8n, Supervisor, Agente 2 | IA, validada por `Literal` |
| `requires_human_escalation` | Supervisor e Agente 2 | IA, ou forçado pelo código se houver prompt injection |
| `recommended_action` | Equipe de TI | IA |
| `user_email` | Agente 2 | **código** (extraído do texto; só `@empresa.com`) |
| `tools_invoked`, `security_flags` | Auditoria | **código** |

### 3.3 `GET /trace/{task_id}`

Devolve a linha do `execution_log.jsonl` daquela execução, com o **caminho completo**:
1. **`1_guardrail`**: padrões de prompt injection;
2. **`2_rag_context`**: chunks mais parecidos, similaridade e quais foram usados;
3. **`3_agent_steps`**: chamadas ao modelo e **cada ferramenta, com argumentos, resultado e tempo**;
4. **`4_structured_output`**: texto bruto do modelo e resultado da validação Pydantic;
5. **`5_system_adjustments`**: o que o código corrigiu.

Também disponível pelo botão "Como cheguei nesta resposta" do chatbot e por `python tests/trace.py --run <task_id>`.

---

## 4. Agente 2: Remediação N2 (`:8002`)

### 4.1 `POST /run`

**Entrada (`RemediationRequest`):** dados **estruturados** do laudo, nunca o texto livre do usuário.

| Campo | Tipo | Regra |
| :--- | :--- | :--- |
| `ticket_id` | string | obrigatório, `^[A-Za-z0-9_.:-]+$` |
| `user_email` | string \| null | se informado, precisa ser `@empresa.com` (senão **422**) |
| `category` | enum | `Hardware`, `Software`, `Redes/VPN`, `Acessos/Senhas`, `Outros` |
| `severity` | enum | `Baixa`, `Media`, `Alta`, `Critica` (acentos normalizados) |
| `recommended_action` | string | **informativo**: não aciona nenhuma ação |
| `requires_human_escalation` | bool | se `true`, o Agente 2 só abre incidente |
| `action_type` | enum \| null | `UNLOCK_ACCOUNT`, `VPN_FAILOVER`, `DISPATCH_INCIDENT`, `AUTO_DETECT` (decisão do Supervisor) |

**Idempotência:** o mesmo `ticket_id` enviado de novo devolve a tarefa já existente. O `retryOnFail` do n8n não duplica ações.

### 4.2 `GET /status/{task_id}`

Quando `status=done`, o `result` é um **`RemediationResponse`**:

```json
{
  "remediation_id": "REM-6CBF6D35",
  "ticket_id": "TCK-20261208-220637-2159",
  "status": "ESCALATED",
  "planned_actions": ["DISPATCH_INCIDENT"],
  "actions_executed": [{"action_name": "dispatch_sla_incident", "target": "N2 Acessos e Identidade", "status": "DISPATCHED",
                        "message": "Incidente INC-202612-B5D699 criado para N2 Acessos e Identidade. SLA: 120 min.", "timestamp": "…"}],
  "sla_target_minutes": 120,
  "audit_trail": ["POLICY: Triagem exige intervenção humana…", "ITSM_DISPATCH[DISPATCHED]: INC-202612-B5D699 SLA: 120min", "HOOK_POST_TOOL: SEC-666AEB1E7DC3FC58"],
  "resolution_summary": "…",
  "summary_source": "llm",
  "escalation_team": "N2 Acessos e Identidade"
}
```

`status` geral: `SUCCESS`, `PARTIAL`, `ESCALATED` (houve incidente) ou `REJECTED` (todas as ações recusadas).

---

## 5. Orquestração no n8n

Os agentes **não se chamam**. Toda a integração é feita pelo workflow *TP5 - Orquestracao Multi-Agente (Helpdesk) com Error Handling* ([`workflows/`](../workflows/)).

```
Chatbot ─POST /webhook/helpdesk-triage-tp4─► n8n: registra chamado (helpdesk_tickets) ─► responde 202 + ticket_id
                                               │
                                               ├─ Agente 1: POST /run → [Wait 3 s → GET /status]* até done   (X-API-Key)
                                               ├─ Supervisor (AI Agent): decide se o Agente 2 age e com qual action_type
                                               ├─ Agente 2: POST /run → [Wait 3 s → GET /status]* até done   (X-API-Key)
                                               ├─ Merge (Agente 1 + Agente 2) → Sub-workflow de SLA → grava status=done
                                               └─ erro/timeout → status=error → Stop and Error → Error Workflow → Discord
Chatbot ─GET /webhook/helpdesk-status?ticket_id=…─► situação do chamado (aceita TCK-… ou só o número final, ex. 2159)
```

| Webhook do n8n | Método | Uso |
| :--- | :-: | :--- |
| `/webhook/helpdesk-triage-tp4` | POST | Abrir chamado. Corpo `{user_prompt, session_id}` → 202 `{ticket_id, status: "processing", status_endpoint}` |
| `/webhook/helpdesk-status` | GET | Situação do chamado: `processing`, `done` (com `result`), `error` ou `not_found` (404). Usado pelo chatbot e pela ferramenta `get_ticket_status` do Agente 1. |
| `/webhook/helpdesk-alerts` | GET | Últimos 5 alertas do Error Workflow |

**Por que mediar pelo n8n:**
- **Governança:** nenhuma ação no AD acontece sem passar pela triagem, pelo Supervisor e pela política do Agente 2.
- **Resiliência:** retry, limite de polling e Error Workflow ficam num lugar só.
- **Independência:** cada agente sobe, cai e evolui sozinho. O cenário regressivo RT-06 derruba o Agente 2 de propósito, e o restante continua funcionando.
