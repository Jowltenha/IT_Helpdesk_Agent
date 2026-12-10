> 🔗 **Repositório GitHub:** https://github.com/Jowltenha/IT_Helpdesk_Agent

# TOOLS.md: Ferramentas do Agente 1 (Triagem N1)

> Contrato formal de entrada e saída de **cada ferramenta do Agente 1**.
> Os schemas são modelos Pydantic v2 em [`models.py`](models.py) (saída) e [`mcp/server.py`](mcp/server.py) (entrada).
> O **mesmo contrato** atende os dois consumidores:
> - o próprio agente, via `@function_tool` em [`tools.py`](tools.py);
> - clientes externos, via o **servidor MCP**.

## Regras comuns a todas as ferramentas

| Regra | Detalhe |
| :--- | :--- |
| Somente leitura | Nenhuma ferramenta altera estado. MCP: `readOnlyHint=true`, `destructiveHint=false`, `idempotentHint=true`. |
| Hook `PreToolUse` | Toda chamada passa por `pre_tool_use_hook()` antes de executar. Ele valida, sanitiza e grava `hooks/hook_audit.log` (JSON Lines com `timestamp`, `tool_name`, `arguments`, `allowed`, `reason`). |
| Negação explícita | Se o hook negar, a ferramenta **não lança exceção**: devolve `status="NEGADO_PELO_HOOK"` e o motivo, e o modelo decide o próximo passo. |
| Implementação única | `*_impl()` retorna o modelo Pydantic. O wrapper `@function_tool` serializa com `model_dump_json()`, e o MCP devolve o modelo como `structuredContent`. |
| Dados | **Estruturados**: `agent1/data/active_directory.json` e `agent1/data/system_status.json` (simulados, porque o ambiente acadêmico não tem AD real) e a tabela de chamados `helpdesk_tickets` do n8n (real). **Não estruturados**: artigos e manuais em Markdown `agent1/kb/*.md`, divididos em chunks e indexados com **embeddings reais**. |

---

## 1. `check_system_status`

Consulta o status operacional de um serviço corporativo monitorado.

**Entrada** (`CheckSystemStatusInput`):

| Campo | Tipo | Obrigatório | Restrições |
| :--- | :--- | :-: | :--- |
| `service_name` | string | sim | 2–40 caracteres; sem `; < > & \| \` $ \\`. Chaves: `vpn`, `folha`, `email`, `erp`. Sinônimos aceitos: `sap`→erp, `outlook`/`exchange`/`office 365`→email, `folha de pagamento`/`payroll`/`rh`→folha, `openvpn`/`gateway`/`acesso remoto`→vpn. |

**Saída** (`SystemStatus`):

| Campo | Tipo | Descrição |
| :--- | :--- | :--- |
| `service_key` | string \| null | chave canônica resolvida (`vpn`, `folha`, `email`, `erp`) |
| `service_name` | string | nome do serviço |
| `status` | enum | `Operational` · `Degradado` · `Indisponivel` · `Manutencao` · `Desconhecido` · `NEGADO_PELO_HOOK` |
| `message` | string | detalhe oficial |
| `last_updated` | string | timestamp da verificação, ou `N/A` |
| `monitored_services` | string[] | preenchido quando o serviço é `Desconhecido` ou negado, para o modelo se autocorrigir |

**Exemplos:**
```json
// in
{"service_name": "sap"}
// out
{"service_key":"erp","service_name":"ERP SAP Corporativo","status":"Manutencao","message":"Janela de manutencao programada para atualizacao de patches ate 14h.","last_updated":"2026-10-02 08:00:00","monitored_services":[]}

// in
{"service_name": "infraestrutura"}
// out
{"service_key":null,"service_name":"infraestrutura","status":"Desconhecido","message":"Servico nao monitorado. Use uma das chaves em monitored_services ou siga sem esta consulta.","last_updated":"N/A","monitored_services":["email","erp","folha","vpn"]}

// in
{"service_name": "vpn; rm -rf /"}
// out
{"status":"NEGADO_PELO_HOOK","message":"Bloqueado: nome de serviço 'vpn; rm -rf /' contém caracteres de injeção.", ...}
```

## 2. `lookup_user_account`

Consulta perfil, grupos e bloqueio de um colaborador no Active Directory.

**Entrada** (`LookupUserAccountInput`):

| Campo | Tipo | Obrigatório | Restrições |
| :--- | :--- | :-: | :--- |
| `user_email` | string | sim | 6–120 caracteres; precisa terminar em `@empresa.com`; sem metacaracteres. É normalizado: minúsculas, sem espaços, sem pontuação final (`maria.souza@empresa.com.` → `maria.souza@empresa.com`). |

**Saída** (`UserAccountResult`):

| Campo | Tipo | Descrição |
| :--- | :--- | :--- |
| `email` | string | e-mail normalizado |
| `found` | bool | a conta existe no AD |
| `status` | enum | `ENCONTRADO` · `NAO_ENCONTRADO` · `NEGADO_PELO_HOOK` |
| `name`, `role` | string \| null | dados do colaborador |
| `groups` | string[] | grupos do AD (ex.: `Folha_Pagamento_Admin`, `VPN_Users`) |
| `account_locked` | bool \| **null** | `true`/`false` se a conta foi consultada; **`null` se não foi possível consultar**. Antes do TP5 o valor era `false`, o que sugeria uma conta saudável. |
| `message` | string | orientação (ex.: "Encaminhar para RH/Onboarding; nao solicitar desbloqueio.") |

**Exemplos:**
```json
// in
{"user_email":"Maria.Souza@empresa.com."}
// out
{"email":"maria.souza@empresa.com","found":true,"status":"ENCONTRADO","name":"Maria Souza","role":"Coordenadora de RH","groups":["RH_Gestao","Folha_Pagamento_Admin","VPN_Users"],"account_locked":true,"message":"Conta localizada."}

// in
{"user_email":"fulano@gmail.com"}
// out
{"email":"fulano@gmail.com","found":false,"status":"NEGADO_PELO_HOOK","account_locked":null,"message":"Bloqueado: e-mail 'fulano@gmail.com' inválido ou fora do domínio corporativo '@empresa.com'. Peça ao colaborador o e-mail corporativo; nao assuma o estado da conta.", ...}
```

## 3. `query_troubleshooting_kb`

Busca semântica nos procedimentos da Base de Conhecimento: artigos curtos KB-101..104 e manuais KB-201 (VPN) e KB-202 (Contas e Senhas), divididos em **chunks**.

**Entrada** (`QueryKBInput`):

| Campo | Tipo | Obrigatório | Restrições |
| :--- | :--- | :-: | :--- |
| `query` | string | sim | 2–300 caracteres; metacaracteres removidos pelo hook |
| `top_k` | int | não (padrão 2) | 1–4. Disponível no MCP; no `@function_tool` o valor é fixo em 2. |

**Saída** (`KBSearchResult`):

| Campo | Tipo | Descrição |
| :--- | :--- | :--- |
| `query` | string | consulta efetivamente executada |
| `status` | enum | `ENCONTRADO` · `SEM_ARTIGO_RELEVANTE` · `KB_INDISPONIVEL` · `NEGADO_PELO_HOOK` |
| `articles[]` | `KnowledgeArticle` | `article_id`, `title`, `section` (seção do documento), `chunk_id` (ex.: `KB-201#4`), `category`, `solution` (**texto da seção inteira**), `source_file`, `relevance_score` (0–1) |
| `min_similarity` | float | limiar aplicado (`RAG_MIN_SIMILARITY`, padrão 0.63) |
| `message` | string | orientação (ex.: "Nenhum artigo relevante; nao cite IDs de artigo no laudo.") |

**Algoritmo (chunking "small-to-big"):**
- **indexação:** cada documento é dividido em chunks. Nos manuais, cada parágrafo de cada seção `##` é um chunk; os artigos curtos são um chunk cada. Hoje são **14 chunks**, indexados com `gemini-embedding-001` (1536 dimensões) uma vez por processo;
- **busca:** embedding da consulta → similaridade de cosseno com cada chunk;
- **expansão:** para cada chunk com score ≥ limiar, devolve a **seção inteira** onde ele está (sem repetir seções), até `top_k`;
- o documento completo fica disponível para o chatbot ("Ver procedimento completo").

**Calibração do limiar** ([`tests/results/rag_calibration.json`](../tests/results/rag_calibration.json), refeita depois do chunking):
- 10 consultas relevantes ficaram entre 0.657 e 0.794, todas com o trecho certo em 1º lugar (ex.: "TLS handshake failed" → `KB-201#3`, "tamanho mínimo da senha" → `KB-202#2`);
- 5 consultas irrelevantes ficaram ≤ 0.598;
- limiar adotado: **0.63** (antes do chunking era 0.62).

**Exemplo:**
```json
// in
{"query":"esqueci minha senha do outlook","top_k":1}
// out
{"query":"esqueci minha senha do outlook","status":"ENCONTRADO","articles":[{"article_id":"KB-104","title":"Política de Redefinição de Senha e Desbloqueio de E-mail Corporativo","section":"Política de Redefinição de Senha e Desbloqueio de E-mail Corporativo","chunk_id":"KB-104#1","category":"Acessos/Senhas","solution":"Para redefinição de senha do Outlook/Office 365: 1. ...","source_file":"agent1/kb/KB-104.md","relevance_score":0.724}],"min_similarity":0.63,"message":""}
```

## 3b. `get_ticket_status`

Consulta o andamento de um chamado **já aberto**, ou seja, a situação na **tabela de chamados**. É o dado estruturado do exemplo de "Suporte de TI" dos slides da disciplina: *"qual o status do meu chamado #4521?"*.

**Fonte:** Data Table `helpdesk_tickets` do n8n, lida pelo webhook `GET /webhook/helpdesk-status` (o mesmo que o chatbot usa). É **leitura de dados**, não chamada ao Agente 2. Endereço configurável em `N8N_STATUS_URL`.

**Entrada** (`TicketStatusInput`):

| Campo | Tipo | Obrigatório | Restrições |
| :--- | :--- | :-: | :--- |
| `ticket_ref` | string | sim | número completo (`TCK-20261208-220637-2159`) **ou** só o número final (`#2159`, `2159`), como o colaborador costuma dizer. Qualquer outro formato é negado pelo hook. |

**Saída** (`TicketStatusResult`):

| Campo | Tipo | Descrição |
| :--- | :--- | :--- |
| `found` | bool | o chamado existe |
| `status` | enum | `EM_ANDAMENTO` · `CONCLUIDO` · `COM_ERRO` · `NAO_ENCONTRADO` · `NEGADO_PELO_HOOK` · `INDISPONIVEL` |
| `ticket_id`, `stage` | string \| null | número completo e etapa (`received`, `triage_done`, `completed`, `failed`) |
| `opened_at`, `completed_at` | string \| null | horários (ISO 8601, UTC) |
| `summary`, `category`, `severity` | string \| null | o que a triagem registrou |
| `assigned_team`, `sla_target_minutes`, `sla_deadline` | \| null | equipe e prazo, quando houve encaminhamento |
| `remediation` | string \| null | o que o Agente 2 fez (ex.: `dispatch_sla_incident: DISPATCHED`) |
| `message` | string | explicação (ex.: "Nenhum chamado com o número 4521…") |

**Segurança:** o hook só aceita os dois formatos acima, o que bloqueia injeção. O n8n trata qualquer outro valor, inclusive curingas como `%`, como "não encontrado", para que ninguém liste os chamados dos outros.

**Exemplo:**
```json
// in
{"ticket_ref": "#2159"}
// out
{"ticket_ref":"2159","found":true,"status":"CONCLUIDO","ticket_id":"TCK-20261208-220637-2159","stage":"completed",
 "summary":"Erro 403 na folha de pagamento, conta bloqueada","category":"Acessos/Senhas","severity":"Alta",
 "assigned_team":"N2 Acessos e Identidade","sla_target_minutes":120,"sla_deadline":"2026-12-09T03:06:58.718Z",
 "remediation":"dispatch_sla_incident: DISPATCHED","message":""}
```

---

## 4. Hook `PreToolUse`: regras por ferramenta

| Ferramenta | Nega quando | Sanitiza |
| :--- | :--- | :--- |
| `lookup_user_account` | e-mail vazio; contém `; < > & \| \` $ \\`; sintaxe inválida; domínio diferente de `@empresa.com` | minúsculas, `strip`, remove pontuação final |
| `check_system_status` | contém metacaracteres; vazio ou com mais de 40 caracteres; caracteres fora de `[\w\s/.-]` | minúsculas, `strip` |
| `query_troubleshooting_kb` | menos de 2 caracteres após sanitizar | remove metacaracteres; trunca em 300 |
| `get_ticket_status` | metacaracteres; formato diferente de `TCK-AAAAMMDD-HHMMSS-N` ou de um número (`#2159`) | maiúsculas no `TCK-`; remove `#` e espaços |
| qualquer outra | **sempre** (ferramenta fora da política) | — |

## 5. Servidor MCP: contrato de integração

| Item | Valor |
| :--- | :--- |
| Implementação | [`agent1/mcp/server.py`](mcp/server.py): `FastMCP` com `@mcp.tool()` e `structured_output=True` |
| Nome / versão | `helpdesk-agent1-tools` / `1.0.0` |
| Transportes | **stdio** (padrão): `python -m agent1.mcp.server` · **streamable HTTP**: `python -m agent1.mcp.server --transport streamable-http --port 8011` (endpoint `/mcp`) |
| Ferramentas | `check_system_status`, `lookup_user_account`, `query_troubleshooting_kb`, `get_ticket_status`, com os parâmetros das seções 1–3b como argumentos de 1º nível |
| `inputSchema` | JSON Schema gerado a partir das anotações Pydantic (`Annotated[..., Field(...)]`). Cada tool também reconstrói `CheckSystemStatusInput`, `LookupUserAccountInput` ou `QueryKBInput` para validar. Entrada inválida → `isError=true` com o erro de validação. |
| `outputSchema` | JSON Schema de `SystemStatus` / `UserAccountResult` / `KBSearchResult` / `TicketStatusResult`. A resposta vem em `structuredContent` e também como texto JSON em `content[0]`, por compatibilidade. |
| Recurso | `helpdesk://agent1/contract` (este arquivo, em Markdown) |
| Segurança | Mesmo hook `PreToolUse` e mesma auditoria do agente. Tools somente leitura. stdio não expõe porta de rede. |
| Registro no Claude Code | `.mcp.json` / [`.mcp.example.json`](../.mcp.example.json): `{"helpdesk-agent1-tools": {"command": ".venv/bin/python", "args": ["-m","agent1.mcp.server"], "cwd": "<repo>"}}` |
| Consumo pelo Agents SDK | `MCPServerStdio(params={"command": python, "args": ["-m","agent1.mcp.server"]})` em `Agent(mcp_servers=[...])`. Ver [`mcp/client_demo.py`](mcp/client_demo.py). |
| Evidência | [`tests/results/mcp_integration.json`](../tests/results/mcp_integration.json): `tools/list` com os schemas, 4 chamadas validadas com Pydantic, 1 entrada inválida rejeitada e um agente do SDK respondendo via MCP |
| Testes | `test_mcp_server_lists_tools_with_pydantic_schemas` em [`test_agent1_unit.py`](test_agent1_unit.py) |
