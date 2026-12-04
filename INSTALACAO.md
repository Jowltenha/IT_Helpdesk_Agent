> 🔗 **Repositório GitHub:** https://github.com/Jowltenha/IT_Helpdesk_Agent

# Guia de instalação: IT Helpdesk Multi-Agente

Este guia instala e configura o sistema completo numa máquina nova (por exemplo, a do laboratório). São 7 componentes:

| Componente | O que é | Porta |
| :--- | :--- | :-: |
| Proxy 9Router | Dá acesso aos modelos de LLM e de embeddings | 20128 |
| n8n (Docker) | Orquestrador: workflows, Data Tables e credenciais | 5678 |
| Agente 1 | Triagem N1 (FastAPI + OpenAI Agents SDK) | 8001 |
| Agente 2 | Remediação N2 (FastAPI) | 8002 |
| Chatbot | Gatilho do sistema (Chainlit) | 8000 |
| Servidor MCP | Ferramentas do Agente 1 via MCP (opcional) | stdio |

**Tempo estimado:** 30 a 40 minutos, sendo a maior parte a configuração do n8n.

---

## 0. Pré-requisitos

| Requisito | Versão testada | Verificar com |
| :--- | :--- | :--- |
| Linux, ou Windows com WSL2 (Ubuntu) | Ubuntu (WSL2) | `uname -a` |
| Python | **3.14** (3.10+ deve funcionar) | `python3 --version` |
| Docker | 29.x | `docker --version` |
| Node.js + npm | para o 9Router | `node --version` |
| Git | qualquer | `git --version` |
| Conta no 9Router / Antigravity | com cota dos modelos | — |

---

## 1. Código e dependências Python

```bash
git clone https://github.com/Jowltenha/IT_Helpdesk_Agent.git
cd IT_Helpdesk_Agent

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Verificação** (não usa LLM, roda em ~10 s):
```bash
python -m pytest agent1/test_agent1_unit.py agent2/test_agent2_unit.py -q
# esperado: 64 passed
```

---

## 2. Proxy de LLM (9Router)

1. Instale e inicie o proxy:
   ```bash
   npm install -g 9router
   9router            # deixe este terminal aberto; o painel fica em http://localhost:20128
   ```
2. No painel do 9Router:
   - conecte sua conta (Antigravity / Google);
   - crie uma **API Key**.
3. Confira se os dois modelos usados pelo sistema respondem:
   ```bash
   curl -s http://localhost:20128/v1/models -H "Authorization: Bearer <SUA_CHAVE>" | grep -o '"AG-DPS-CLAUDE-SONNET"'
   ```
   - **Chat:** `AG-DPS-CLAUDE-SONNET` (ou outro disponível).
   - **Embeddings:** `gemini-embedding-001`.

---

## 3. Arquivo `.env` (segredos, fora do git)

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"   # rode 2 vezes: um token para cada agente
```

Edite o `.env`:

| Variável | Valor |
| :--- | :--- |
| `OPENAI_API_KEY` | a chave criada no 9Router |
| `OPENAI_BASE_URL` | `http://localhost:20128/v1` |
| `MODEL_NAME` | `AG-DPS-CLAUDE-SONNET` |
| `AGENT1_API_TOKEN` | 1º token gerado |
| `AGENT2_API_TOKEN` | 2º token gerado |

**Guarde os dois tokens.** Eles também serão cadastrados no n8n (passo 5.2).

---

## 4. n8n no Docker

```bash
mkdir -p ~/.n8n-dev ~/.n8n-files
docker run -d --name n8n-dev --restart unless-stopped \
  -p 5678:5678 \
  --add-host=local:host-gateway \
  -e GENERIC_TIMEZONE="America/Sao_Paulo" -e TZ="America/Sao_Paulo" \
  -e N8N_ENCRYPTION_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(24))')" \
  -v ~/.n8n-dev:/home/node/.n8n \
  -v ~/.n8n-files:/home/node/.n8n-files \
  docker.n8n.io/n8nio/n8n
```

- `--add-host=local:host-gateway` é **obrigatório**. De dentro do container, os agentes são acessados por `http://local:8001` e `http://local:8002`, e não por `localhost`.
- Abra `http://localhost:5678` e crie a conta de dono (owner).

---

## 5. Configuração do n8n

A ordem importa: os workflows fazem referência às Data Tables, às credenciais e uns aos outros.

### 5.1 Data Tables (menu **Data tables → Create**)

Todas as colunas são do tipo **string**.

| Tabela | Colunas |
| :--- | :--- |
| `helpdesk_tickets` | `ticket_id, status, stage, session_id, user_prompt, result_json, error_message, created_at, completed_at` |
| `helpdesk_alerts` | `alert_id, created_at, source, workflow_name, execution_id, failed_node, agent, ticket_id, error_message, notified_channel` |
| `helpdesk_config` | `key, value, description` |

Linhas da `helpdesk_config`:

| key | value |
| :--- | :--- |
| `AGENT1_BASE_URL` | `http://local:8001` |
| `AGENT2_BASE_URL` | `http://local:8002` |
| `POLL_INTERVAL_SECONDS` | `3` |
| `POLL_MAX_ATTEMPTS` | `40` |
| `HTTP_TIMEOUT_MS` | `15000` |
| `ALERT_CHANNEL` | `discord` |
| `LLM_MODEL` | `AG-DPS-CLAUDE-SONNET` |

### 5.2 Credenciais (menu **Credentials → Create**)

| Nome (exatamente este) | Tipo | Campos |
| :--- | :--- | :--- |
| `Helpdesk Agent 1 - X-API-Key` | Header Auth | Name: `X-API-Key` · Value: `AGENT1_API_TOKEN` do `.env` |
| `Helpdesk Agent 2 - X-API-Key` | Header Auth | Name: `X-API-Key` · Value: `AGENT2_API_TOKEN` do `.env` |
| `Helpdesk Alertas - Discord Webhook` | Discord Webhook | Webhook URL do canal (Discord → canal → Editar → Integrações → Webhooks → Copiar URL) |
| `OpenAI account` | OpenAI | API Key: chave do 9Router · Base URL: `http://local:20128/v1` |

### 5.3 Workflows (menu **Workflows → ⋯ → Import from File**)

Importe nesta ordem e **publique** cada um antes de passar ao próximo:

1. `workflows/tp5_subworkflow_sla_calculator.json`
2. `workflows/tp5_error_handler_workflow.json`
   - Nó **Registrar Alerta** e nó **Buscar Ultimos Alertas**: selecione a tabela `helpdesk_alerts`.
   - Nó **Notificar Discord**: selecione a credencial do Discord.
3. `workflows/tp5_main_orchestration_workflow.json`
   - Nós de Data Table: selecione `helpdesk_tickets` (registrar, atualizar, salvar, buscar) e `helpdesk_config` (Carregar Configuracao).
   - Nó **Executar Sub-workflow de SLA**: selecione o workflow importado no item 1.
   - Nós **Disparar/Consultar Agente 1**: credencial `Helpdesk Agent 1 - X-API-Key`.
   - Nós **Disparar/Consultar Agente 2**: credencial `Helpdesk Agent 2 - X-API-Key`.
   - Nó **Modelo LLM (Proxy 9Router)**: credencial `OpenAI account`.
   - **Settings → Error workflow:** selecione `TP5 - Error Handler: Alertas do Helpdesk`.

> Os IDs das tabelas, das credenciais e dos workflows mudam a cada instância do n8n. Por isso eles precisam ser selecionados de novo depois da importação.

---

## 6. Subir os serviços

Abra 3 terminais. Em cada um, rode primeiro `cd IT_Helpdesk_Agent && source .venv/bin/activate`:

| Terminal | Comando |
| :--- | :--- |
| 1 · Agente 1 | `uvicorn agent1.app:app --host 0.0.0.0 --port 8001` |
| 2 · Agente 2 | `uvicorn agent2.app:app --host 0.0.0.0 --port 8002` |
| 3 · Chatbot | `python chatbot/run_chainlit.py run chatbot/app.py -w` |

O chatbot abre em **http://localhost:8000**.

> Use sempre `run_chainlit.py`, e não `chainlit run` direto. Ele desativa um patch do `nest_asyncio` que é incompatível com o Python 3.14.

---

## 7. Verificação final

1. No chatbot, clique em **"Verificar serviços"**. Os 5 itens precisam estar ✅.
2. Envie um chamado de teste, por exemplo:
   > Não consigo acessar a folha de pagamento, erro 403. Minha conta parece bloqueada. E-mail maria.souza@empresa.com. Urgente até 17h.
3. Rode os testes regressivos ponta a ponta:
   ```bash
   python tests/run_regression.py --with-outage    # esperado: 6/6 cenários aprovados
   ```

---

## Onde ficam os dados

| Tipo | Onde | Conteúdo |
| :--- | :--- | :--- |
| **Não estruturado** | `agent1/kb/KB-101.md` … `KB-104.md` | Artigos da Base de Conhecimento em texto livre (Markdown), indexados por embeddings (RAG) |
| **Estruturado** | `agent1/data/active_directory.json`, `agent1/data/system_status.json`, `agent2/data/active_directory.json` | Contas do AD e status dos serviços (simulados) |
| **Estruturado** | Data Tables do n8n (`helpdesk_tickets`, `helpdesk_alerts`, `helpdesk_config`) | Chamados, alertas de falha e configuração |
| **Estruturado** | `agent1/agent1_sessions.db` (SQLite, criado ao rodar) | Memória de conversa por sessão |

Para incluir um artigo na Base de Conhecimento, crie `agent1/kb/KB-105.md` com o mesmo cabeçalho dos outros e reinicie o Agente 1.

---

## Problemas comuns

| Sintoma | Causa | Solução |
| :--- | :--- | :--- |
| `address already in use` ao subir um agente | Outra cópia já está rodando | `pkill -f "uvicorn agent1.app"` (ou `agent2`) |
| Chatbot: `❌ Agente 1 ... desligado` | O agente não está rodando | Suba o terminal 1 ou o 2 |
| Ticket com erro `503 ... Unavailable` | Cota do modelo esgotada no 9Router | Troque `MODEL_NAME` no `.env` e `LLM_MODEL` na `helpdesk_config`, depois reinicie o Agente 1 |
| Ticket com erro `ECONNREFUSED 172.17.0.1:800X` | Agente fora do ar ou container sem `--add-host` | Suba o agente; confira o `docker run` do passo 4 |
| `401 X-API-Key ausente ou inválida` | Token diferente entre o `.env` e a credencial do n8n | Iguale os valores e reinicie o agente |
| Laudo com `KB_INDISPONIVEL` | Endpoint de embeddings fora do ar | Verifique o 9Router e o modelo `gemini-embedding-001` |
| `pip`: `No matching distribution found for chainlit` | Versão retirada do PyPI | O `requirements.txt` fixa a 2.11.0 (testada); ajuste para a mais recente 2.x se preciso |
