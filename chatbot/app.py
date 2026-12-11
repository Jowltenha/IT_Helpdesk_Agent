"""
Chatbot Corporativo de Autoatendimento de TI em Chainlit.
Atende ao Requisito 9 do Projeto (Slide 8):
"Gatilho (trigger) que dispara o workflow n8n — Escolha única: Chatbot Corporativo Web via Webhook"

Interface conversacional para colaboradores reportarem incidentes em linguagem natural,
mantendo o session_id persistente para a SQLiteSession e acionando o Webhook do n8n.
"""
import os
import sys
import json
import re
import uuid
import asyncio
from datetime import datetime, timezone

import httpx
from dotenv import load_dotenv

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    # Permite importar os hooks de agent1/ e agent2/. Usa append (e não insert(0, ...))
    # porque o Chainlit faz sys.path.pop(0) logo depois de carregar este arquivo, o que
    # removeria o caminho do projeto e quebraria o import ("No module named 'agent1'").
    sys.path.append(PROJECT_ROOT)

load_dotenv(os.path.join(PROJECT_ROOT, ".env"))

try:
    import chainlit as cl
    HAS_CHAINLIT = True
except ImportError:
    HAS_CHAINLIT = False

# Configurações de endpoints
# TP4 (assíncrono): o webhook responde 202 + ticket_id na hora; o chatbot consulta o
# andamento em N8N_STATUS_URL enquanto o n8n processa os agentes em segundo plano.
N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL", "http://localhost:5678/webhook/helpdesk-triage-tp4")
N8N_STATUS_URL = os.getenv("N8N_STATUS_URL", "http://localhost:5678/webhook/helpdesk-status")
# TP5: últimos alertas gravados pelo Error Workflow (Data Table helpdesk_alerts)
N8N_ALERTS_URL = os.getenv("N8N_ALERTS_URL", "http://localhost:5678/webhook/helpdesk-alerts")
AGENT1_API_URL = os.getenv("AGENT1_API_URL", "http://localhost:8001")
AGENT2_API_URL = os.getenv("AGENT2_API_URL", "http://localhost:8002")
LLM_PROXY_URL = os.getenv("OPENAI_BASE_URL", "http://localhost:20128/v1")
# TP5: o Agente 1 exige X-API-Key quando AGENT1_API_TOKEN está definido (.env)
AGENT1_HEADERS = {"X-API-Key": os.getenv("AGENT1_API_TOKEN")} if os.getenv("AGENT1_API_TOKEN") else {}
POLL_INTERVAL_SECONDS = 3.0
POLL_MAX_ATTEMPTS = 60  # ~3 minutos

PRE_TOOL_LOG = os.path.join(PROJECT_ROOT, "agent1", "hooks", "hook_audit.log")
POST_TOOL_LOG = os.path.join(PROJECT_ROOT, "agent2", "hooks", "security_audit.log")


# ---------------------------------------------------------------------------
# Painel de diagnóstico (substitui os comandos curl/terminal do roteiro)
# ---------------------------------------------------------------------------
async def check_services() -> str:
    """Verifica se todos os componentes do pipeline estão no ar."""
    api_key = os.getenv("OPENAI_API_KEY", "")
    checks = [
        ("Agente 1 — Triagem N1", f"{AGENT1_API_URL}/health", {}, (200,)),
        ("Agente 2 — Remediação N2", f"{AGENT2_API_URL}/health", {}, (200,)),
        # 404 + "not_found" significa que o webhook de produção está ativo (workflow publicado)
        ("n8n — Workflow principal publicado", f"{N8N_STATUS_URL}?ticket_id=verificacao", {}, (200, 404)),
        ("n8n — Error Workflow (alertas) publicado", N8N_ALERTS_URL, {}, (200,)),
        ("9Router — Proxy do LLM (chave do .env)", f"{LLM_PROXY_URL}/models",
         {"Authorization": f"Bearer {api_key}"}, (200,)),
    ]
    rows = []
    async with httpx.AsyncClient(timeout=5.0) as client:
        for name, url, headers, ok_codes in checks:
            try:
                resp = await client.get(url, headers=headers)
                if resp.status_code in ok_codes:
                    rows.append(f"| ✅ | {name} | `HTTP {resp.status_code}` |")
                elif resp.status_code == 401:
                    rows.append(f"| ❌ | {name} | `HTTP 401` — chave inválida no `.env` |")
                else:
                    rows.append(f"| ❌ | {name} | `HTTP {resp.status_code}` — workflow não publicado? |")
            except Exception as ex:
                rows.append(f"| ❌ | {name} | desligado (`{type(ex).__name__}`) |")
    all_ok = all(r.startswith("| ✅") for r in rows)
    header = "### 🩺 Verificação dos Serviços\n\n| | Componente | Resultado |\n| :-: | :--- | :--- |\n"
    footer = "\n\n**Tudo pronto para abrir um chamado.**" if all_ok else "\n\n⚠️ Corrija os itens com ❌ antes de continuar."
    return header + "\n".join(rows) + footer


async def fetch_ticket_status(ticket_id: str) -> str:
    """Consulta o webhook de status do n8n (o mesmo endpoint que o chatbot usa no polling)."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(N8N_STATUS_URL, params={"ticket_id": ticket_id})
    body = json.dumps(resp.json(), indent=2, ensure_ascii=False)
    return (
        f"### 🔎 Status no n8n — `GET /webhook/helpdesk-status?ticket_id={ticket_id}`\n\n"
        f"**HTTP {resp.status_code}**\n\n```json\n{body}\n```"
    )


def run_hook_tests() -> str:
    """Executa os hooks PreToolUse (Agente 1) e PostToolUse (Agente 2) com casos de teste."""
    from agent1.hooks.pre_tool_validator import pre_tool_use_hook
    from agent2.hooks.post_tool_auditor import post_tool_use_hook

    pre_cases = [
        ("E-mail corporativo válido", "lookup_user_account", {"user_email": "maria.souza@empresa.com"}, True),
        ("E-mail externo (gmail)", "lookup_user_account", {"user_email": "invasor@gmail.com"}, False),
        ("Injeção de comando no e-mail", "lookup_user_account", {"user_email": "maria@empresa.com; rm -rf /"}, False),
        ("Serviço monitorado (vpn)", "check_system_status", {"service_name": "vpn"}, True),
        ("Injeção no nome do serviço", "check_system_status", {"service_name": "vpn; cat /etc/passwd"}, False),
        ("Ferramenta fora da política", "delete_user", {"user_email": "maria.souza@empresa.com"}, False),
    ]
    pre_rows, passed = [], 0
    for name, tool, args, expected in pre_cases:
        allowed, reason, _ = pre_tool_use_hook(tool, args)
        ok = allowed == expected
        passed += ok
        verdict = "🟢 permitido" if allowed else "🔴 bloqueado"
        pre_rows.append(f"| {'✅' if ok else '❌'} | {name} | `{tool}` | {verdict} | {reason} |")

    raw = json.dumps({"status": "SUCCESS", "audit_code": "AUDIT-AD-DEMO", "email": "maria.souza@empresa.com"})
    post = json.loads(post_tool_use_hook(
        "unlock_user_account",
        {"user_email": "maria.souza@empresa.com", "reason": "Demonstração do hook pelo chatbot"},
        raw,
    ))
    post_ok = post.get("verified_by_hook") is True and str(post.get("compliance_hash", "")).startswith("SEC-")

    return (
        "### 🛡️ Teste dos Hooks de Segurança\n\n"
        "**Hook `PreToolUse` — Agente 1** (roda *antes* de cada ferramenta):\n\n"
        "| | Caso | Ferramenta | Decisão do hook | Motivo |\n| :-: | :--- | :--- | :--- | :--- |\n"
        + "\n".join(pre_rows)
        + f"\n\n**{passed}/{len(pre_cases)} casos corretos.** Cada decisão foi gravada em `agent1/hooks/hook_audit.log`.\n\n"
        "---\n\n"
        "**Hook `PostToolUse` — Agente 2** (roda *depois* de cada ação de remediação):\n\n"
        "| Campo injetado pelo hook | Valor |\n| :--- | :--- |\n"
        f"| `compliance_hash` (SHA-256) | `{post.get('compliance_hash')}` |\n"
        f"| `verified_by_hook` | `{post.get('verified_by_hook')}` |\n"
        f"| `hook_processed_at` | `{post.get('hook_processed_at')}` |\n\n"
        f"{'✅' if post_ok else '❌'} Evento gravado em `agent2/hooks/security_audit.log`."
    )


async def fetch_recent_alerts() -> str:
    """Últimos alertas do Error Workflow (Error Trigger → Discord → Data Table helpdesk_alerts)."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(N8N_ALERTS_URL)
    alerts = resp.json().get("alerts", [])
    if not alerts:
        return "### 🚨 Alertas do Error Workflow\n\nNenhuma falha registrada até agora. ✅"
    labels = {"agent1": "Agente 1 (Triagem)", "agent2": "Agente 2 (Remediação)", "n8n": "Orquestrador n8n"}
    rows = "\n".join(
        f"| `{a.get('alert_id')}` | {labels.get(a.get('agent'), a.get('agent'))} | `{a.get('ticket_id') or '-'}` | "
        f"{(a.get('error_message') or '')[:70]} | {'✅ enviado' if a.get('notified_channel') == 'discord_OK' else '⚠️ falhou'} |"
        for a in alerts
    )
    return (
        "### 🚨 Alertas do Error Workflow (n8n)\n\n"
        "Quando um agente falha ou não responde, o workflow principal lança *Stop and Error*; o **Error Trigger** "
        "monta o alerta, notifica o canal **#helpdesk-alertas** no Discord e grava na Data Table `helpdesk_alerts`.\n\n"
        "| Alerta | Componente que falhou | Ticket | Erro | Discord |\n| :--- | :--- | :--- | :--- | :-: |\n" + rows
    )


async def run_mcp_check() -> str:
    """Conecta no servidor MCP do Agente 1 (stdio), lista as ferramentas e faz chamadas de exemplo."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "agent1.mcp.server"], cwd=PROJECT_ROOT)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            info = await session.initialize()
            tools = (await session.list_tools()).tools
            tool_rows = "\n".join(
                f"| `{t.name}` | `{', '.join(t.inputSchema.get('properties', {}).keys())}` | "
                f"`{t.outputSchema.get('title', '-') if t.outputSchema else '-'}` | {'🔒 sim' if t.annotations and t.annotations.readOnlyHint else 'não'} |"
                for t in tools
            )
            calls = [
                ("lookup_user_account", {"user_email": "maria.souza@empresa.com"}),
                ("check_system_status", {"service_name": "vpn"}),
                ("lookup_user_account", {"user_email": "invasor@gmail.com"}),
            ]
            call_rows = []
            for name, args in calls:
                res = await session.call_tool(name, args)
                sc = res.structuredContent or {}
                summary = sc.get("status")
                if name == "lookup_user_account" and sc.get("found"):
                    summary += f" · account_locked={sc.get('account_locked')}"
                if name == "check_system_status":
                    summary += f" · {sc.get('service_name')}"
                call_rows.append(f"| `{name}` | `{json.dumps(args, ensure_ascii=False)}` | {summary} |")
            bad = await session.call_tool("lookup_user_account", {"user_email": "x"})
            call_rows.append(f"| `lookup_user_account` | `{{\"user_email\": \"x\"}}` | ❌ rejeitado pelo schema Pydantic (isError={bad.isError}) |")
    return (
        f"### 🔌 Servidor MCP do Agente 1 — `{info.serverInfo.name}` (protocolo `{info.protocolVersion}`)\n\n"
        "Implementado com **FastMCP** (`@mcp.tool()`), schemas **Pydantic** de entrada e saída "
        "(`agent1/mcp/server.py`). As chamadas passam pelo mesmo hook `PreToolUse` do agente.\n\n"
        "**Ferramentas expostas (`tools/list`):**\n\n| Ferramenta | Entrada | Saída (Pydantic) | Somente leitura |\n| :--- | :--- | :--- | :-: |\n"
        f"{tool_rows}\n\n**Chamadas reais (`tools/call`):**\n\n| Ferramenta | Argumentos | Resultado |\n| :--- | :--- | :--- |\n"
        + "\n".join(call_rows)
    )


def _read_jsonl(path: str) -> list:
    entries = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    return entries


def _parse_ts(value: str):
    try:
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def ticket_audit_trail(ticket_id: str, created_at: str, completed_at: str = "") -> str:
    """Mostra o que os hooks registraram durante o processamento real deste chamado."""
    # O log do PreToolUse não guarda o ticket_id, então os eventos são associados ao
    # chamado pela janela de tempo [created_at, completed_at] do processamento.
    start = _parse_ts(created_at or "")
    end = _parse_ts(completed_at or "")

    def in_window(entry: dict) -> bool:
        ts = _parse_ts(entry.get("timestamp", ""))
        if not start or not ts:
            return False
        return ts >= start and (end is None or ts <= end)

    pre = [e for e in _read_jsonl(PRE_TOOL_LOG) if in_window(e)]
    post = [e for e in _read_jsonl(POST_TOOL_LOG)
            if ticket_id in json.dumps(e.get("arguments", {}), ensure_ascii=False)]

    pre_rows = "\n".join(
        f"| `{e.get('tool_name')}` | {'🟢 permitido' if e.get('allowed') else '🔴 bloqueado'} | "
        f"`{json.dumps(e.get('arguments', {}), ensure_ascii=False)[:80]}` |"
        for e in pre[-10:]
    ) or "| — | nenhum evento | — |"
    post_rows = "\n".join(
        f"| `{e.get('tool_name')}` | `{e.get('status')}` | `{e.get('compliance_hash')}` | `{e.get('audit_code')}` |"
        for e in post
    ) or "| — | o Agente 2 não executou ações | — | — |"

    return (
        f"### 📜 Trilha de Auditoria dos Hooks — ticket `{ticket_id}`\n\n"
        "**PreToolUse (Agente 1)** — validações feitas antes de cada ferramenta da triagem:\n\n"
        "| Ferramenta | Decisão | Argumentos validados |\n| :--- | :--- | :--- |\n"
        f"{pre_rows}\n\n"
        "**PostToolUse (Agente 2)** — hash de compliance gerado após cada ação de remediação:\n\n"
        "| Ação | Status | Hash SHA-256 | Código de auditoria |\n| :--- | :--- | :--- | :--- |\n"
        f"{post_rows}"
    )


def _human_deadline(minutes) -> str:
    """120 -> 'até 2 horas'; 1440 -> 'até 1 dia'; 30 -> 'até 30 minutos'."""
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        return str(minutes)
    if minutes < 60:
        return f"até {minutes} minutos"
    if minutes < 1440:
        hours = minutes // 60
        return f"até {hours} hora{'s' if hours > 1 else ''}"
    days = minutes // 1440
    return f"até {days} dia{'s' if days > 1 else ''}"


_KB_ID = re.compile(r"\bKB-\d{3}\b")


def _kb_ids_from_triage(triage: dict) -> list:
    """IDs dos documentos da Base de Conhecimento citados no laudo (para 'ver procedimento completo')."""
    text = " ".join([triage.get("recommended_action", "")] + list(triage.get("reasoning_steps", [])))
    ids = []
    for kb_id in _KB_ID.findall(text):
        if kb_id not in ids:
            ids.append(kb_id)
    return ids


async def _kb_ids_used(task_id, triage: dict) -> list:
    """
    Documentos da Base de Conhecimento realmente usados nesta triagem: os trechos que o RAG
    entregou ao agente (trace) e os que a ferramenta query_troubleshooting_kb devolveu.
    Se o trace não estiver disponível, usa os IDs citados no texto do laudo.
    """
    ids = []
    if task_id:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{AGENT1_API_URL}/trace/{task_id}", headers=AGENT1_HEADERS)
            if resp.status_code == 200:
                tr = resp.json().get("trace") or {}
                for r in (tr.get("2_rag_context") or {}).get("returned", []):
                    ids.append(r["chunk_id"].split("#")[0])
                for st in tr.get("3_agent_steps", []):
                    res = st.get("result") if st.get("type") == "tool_result" else None
                    if isinstance(res, dict):
                        ids += [a["article_id"] for a in res.get("articles", [])]
        except Exception:  # noqa: BLE001 - botão opcional; cai para os IDs do texto
            pass
    ids += _kb_ids_from_triage(triage)
    return list(dict.fromkeys(ids))


def technical_details_md(tech: dict) -> str:
    """Laudo técnico completo (o que antes aparecia direto na resposta)."""
    t = tech.get("triage") or {}
    p = tech.get("pipeline") or {}
    rem = p.get("remediation_n2") or {}
    sla = p.get("subworkflow_sla") or {}
    sup = p.get("supervisor_decision") or {}
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(t.get("reasoning_steps", []), 1)) or "-"
    tools = ", ".join(f"`{x}`" for x in t.get("tools_invoked", [])) or "nenhuma"
    flags = ", ".join(f"`{x}`" for x in t.get("security_flags", [])) or "nenhum"
    if rem.get("skipped"):
        rem_line = "Não acionado (decisão do Supervisor)"
    elif rem:
        acts = ", ".join(f"`{a['action_name']}: {a['status']}`" for a in rem.get("actions_executed", []))
        rem_line = f"`{rem.get('status')}` — {acts}<br>{rem.get('resolution_summary', '')}"
    else:
        rem_line = "-"
    return (
        f"### 🔧 Detalhes técnicos — `{tech.get('ticket_id') or tech.get('task_id')}`\n\n"
        f"*Origem: {tech.get('source')} · sessão `{tech.get('session_id')}`*\n\n"
        "| Campo | Valor |\n| :--- | :--- |\n"
        f"| Resumo | {t.get('ticket_summary', '-')} |\n"
        f"| Categoria / Severidade | `{t.get('category')}` / `{t.get('severity')}` |\n"
        f"| Precisa de humano | {'Sim' if t.get('requires_human_escalation') else 'Não'} |\n"
        f"| Confiança | `{(t.get('confidence_score') or 0) * 100:.0f}%` |\n"
        f"| E-mail identificado | `{t.get('user_email')}` |\n"
        f"| Alertas de segurança | {flags} |\n"
        f"| Ferramentas usadas | {tools} |\n"
        f"| Supervisor (n8n) | `{sup.get('target_action', '-')}` — {sup.get('audit_comment', '-')} |\n"
        f"| Agente 2 | {rem_line} |\n"
        f"| SLA | `{sla.get('sla_target_minutes', '-')} min` — {sla.get('assigned_team', '-')} |\n\n"
        f"**Ação recomendada (para a equipe de TI):**\n{t.get('recommended_action', '-')}\n\n"
        f"**Raciocínio (4 etapas):**\n{steps}"
    )


async def fetch_trace_md(task_id: str) -> str:
    """Busca o trace da execução no Agente 1 (GET /trace/{task_id}) e o formata como linha do tempo."""
    if not task_id:
        return "⚠️ Este chamado não tem o identificador da execução do Agente 1."
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{AGENT1_API_URL}/trace/{task_id}", headers=AGENT1_HEADERS)
    if resp.status_code != 200:
        return f"⚠️ Trace não encontrado para `{task_id}` (HTTP {resp.status_code})."
    entry = resp.json()
    tr = entry.get("trace") or {}
    lines = [f"### 🧭 Como cheguei nesta resposta — execução `{task_id}`",
             f"*{entry.get('duration_seconds')} s · modelo `{entry.get('agent_model')}` · prompt `{entry.get('prompt_version')}`*\n"]
    g = (tr.get("1_guardrail") or {}).get("prompt_injection_patterns") or []
    lines.append(f"**1. Guardrail de segurança:** {', '.join(g) if g else 'nenhuma tentativa de manipulação detectada'}")
    rag = tr.get("2_rag_context") or {}
    used = [f"`{r['chunk_id']}` ({r['section']}, {r['score']:.2f})" for r in rag.get("returned", [])]
    lines.append(f"**2. Busca na Base de Conhecimento** ({rag.get('indexed_chunks', '?')} trechos indexados, limiar "
                 f"{rag.get('min_similarity')}): {', '.join(used) if used else 'nenhum trecho relevante'}")
    lines.append("\n**3. Ferramentas chamadas pelo agente:**\n\n| Tempo | Ferramenta | Argumentos | Resultado |\n| :-- | :-- | :-- | :-- |")
    results = {s.get("call_id"): s for s in tr.get("3_agent_steps", []) if s.get("type") == "tool_result"}
    for s in tr.get("3_agent_steps", []):
        if s.get("type") != "tool_call":
            continue
        res = (results.get(s.get("call_id")) or {}).get("result")
        if isinstance(res, dict):
            res_short = res.get("status", "")
            if res.get("account_locked") is not None:
                res_short += f" · account_locked={res['account_locked']}"
            if res.get("articles"):
                res_short += " · " + ", ".join(f"{a['article_id']} §{a.get('section', '')[:20]}" for a in res["articles"])
        else:
            res_short = str(res)[:60]
        lines.append(f"| {s.get('t_ms')} ms | `{s['tool']}` | `{json.dumps(s.get('arguments'), ensure_ascii=False)[:60]}` | {res_short} |")
    so = tr.get("4_structured_output") or {}
    val = "; ".join(a.get("pydantic_validation", "") for a in so.get("validation_attempts", [])) or "-"
    lines.append(f"\n**4. Saída estruturada:** o modelo respondeu em {so.get('llm_calls', '?')} chamada(s); "
                 f"o JSON foi validado pelo schema `HelpdeskResponse` (Pydantic): **{val}**")
    adj = tr.get("5_system_adjustments") or []
    lines.append("**5. Ajustes feitos pelo código:** " + ("; ".join(adj) if adj else "nenhum"))
    lines.append(f"\n*Para ver tudo (inclusive o JSON bruto): `python tests/trace.py --run {task_id}`*")
    return "\n".join(lines)


def kb_full_md(kb_id: str) -> str:
    """Documento completo da Base de Conhecimento (o 'manual inteiro')."""
    from agent1.rag import get_full_document
    doc = get_full_document(kb_id)
    if not doc:
        return f"⚠️ Documento `{kb_id}` não encontrado."
    return f"### 📘 {doc['id']} — {doc['title']}\n*Arquivo: `{doc['source_file']}`*\n\n{doc['body']}"


def ticket_actions(ticket_id: str, created_at: str, completed_at: str = ""):
    payload = {"ticket_id": ticket_id, "created_at": created_at, "completed_at": completed_at}
    return [
        cl.Action(name="ticket_status", label="Consultar status no n8n", icon="search", payload=payload),
        cl.Action(name="ticket_audit", label="Ver trilha de auditoria dos hooks", icon="shield-check", payload=payload),
    ]


def panel_actions():
    return [
        cl.Action(name="check_services", label="Verificar serviços", icon="activity", payload={}),
        cl.Action(name="hook_tests", label="Testar hooks de segurança", icon="shield", payload={}),
        cl.Action(name="mcp_check", label="Testar servidor MCP", icon="plug", payload={}),
        cl.Action(name="recent_alerts", label="Ver alertas de falha (Error Workflow)", icon="siren", payload={}),
        cl.Action(name="clear_chat", label="Limpar conversa", icon="trash-2", payload={}),
    ]


async def poll_n8n_ticket(client: "httpx.AsyncClient", ticket_id: str, progress_msg) -> dict:
    """Consulta o webhook de status do n8n até o chamado sair de 'processing'."""
    stage_labels = {
        "received": "📥 Chamado registrado — aguardando o Agente 1 (Triagem N1)...",
        "triage_done": "🧠 Triagem concluída — Supervisor/Agente 2 (Remediação N2) em andamento...",
    }
    last_stage = None
    for _ in range(POLL_MAX_ATTEMPTS):
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        resp = await client.get(N8N_STATUS_URL, params={"ticket_id": ticket_id})
        if resp.status_code not in (200, 404):
            continue
        data = resp.json()
        status, stage = data.get("status"), data.get("stage")
        if status in ("done", "error"):
            return data
        if stage != last_stage and stage in stage_labels:
            last_stage = stage
            progress_msg.content = f"🎫 Ticket `{ticket_id}`\n\n{stage_labels[stage]}"
            await progress_msg.update()
    return {"status": "timeout", "ticket_id": ticket_id}


if HAS_CHAINLIT:
    @cl.on_chat_start
    async def on_chat_start():
        """Inicializa a sessão conversacional do colaborador."""
        session_id = f"user_session_{uuid.uuid4().hex[:8]}"
        cl.user_session.set("session_id", session_id)

        welcome_message = (
            "### 🤖 Suporte de TI\n\n"
            "Olá! Conte o que está acontecendo e, se puder, informe seu **e-mail corporativo**. "
            "Eu verifico os sistemas e te digo como resolver.\n\n"
            "*Ex.: \"Não consigo acessar a folha de pagamento, erro 403. maria.souza@empresa.com\"*"
        )
        await cl.Message(content=welcome_message, actions=panel_actions()).send()

    @cl.action_callback("clear_chat")
    async def on_clear_chat(action: cl.Action):
        """Apaga as mensagens da tela e começa uma sessão nova (memória do Agente 1 zerada)."""
        for msg in list(cl.chat_context.get()):
            await msg.remove()
        await on_chat_start()

    @cl.action_callback("check_services")
    async def on_check_services(action: cl.Action):
        await cl.Message(content=await check_services()).send()

    @cl.action_callback("hook_tests")
    async def on_hook_tests(action: cl.Action):
        try:
            content = await asyncio.to_thread(run_hook_tests)
        except Exception as ex:
            content = f"❌ Não foi possível executar os hooks: `{ex}`"
        await cl.Message(content=content).send()

    @cl.action_callback("tech_details")
    async def on_tech_details(action: cl.Action):
        tech = cl.user_session.get(f"tech_{action.payload.get('key')}")
        content = technical_details_md(tech) if tech else "⚠️ Detalhes técnicos indisponíveis para este chamado."
        await cl.Message(content=content).send()

    @cl.action_callback("trace")
    async def on_trace(action: cl.Action):
        try:
            content = await fetch_trace_md(action.payload.get("task_id", ""))
        except Exception as ex:
            content = f"❌ Não foi possível consultar o trace no Agente 1: `{ex}`"
        await cl.Message(content=content).send()

    @cl.action_callback("kb_full")
    async def on_kb_full(action: cl.Action):
        content = await asyncio.to_thread(kb_full_md, action.payload.get("kb_id", ""))
        await cl.Message(content=content).send()

    @cl.action_callback("mcp_check")
    async def on_mcp_check(action: cl.Action):
        try:
            content = await run_mcp_check()
        except Exception as ex:
            content = f"❌ Falha ao conectar no servidor MCP: `{type(ex).__name__}: {ex}`"
        await cl.Message(content=content, actions=panel_actions()).send()

    @cl.action_callback("recent_alerts")
    async def on_recent_alerts(action: cl.Action):
        try:
            content = await fetch_recent_alerts()
        except Exception as ex:
            content = f"❌ Não foi possível consultar os alertas no n8n: `{ex}`"
        await cl.Message(content=content, actions=panel_actions()).send()

    @cl.action_callback("ticket_status")
    async def on_ticket_status(action: cl.Action):
        try:
            content = await fetch_ticket_status(action.payload["ticket_id"])
        except Exception as ex:
            content = f"❌ Falha ao consultar o n8n: `{ex}`"
        await cl.Message(content=content).send()

    @cl.action_callback("ticket_audit")
    async def on_ticket_audit(action: cl.Action):
        content = await asyncio.to_thread(
            ticket_audit_trail,
            action.payload["ticket_id"],
            action.payload.get("created_at", ""),
            action.payload.get("completed_at", ""),
        )
        await cl.Message(content=content).send()

    @cl.on_message
    async def on_message(message: cl.Message):
        """Processa a mensagem do usuário, aciona o Webhook n8n ou a API do Agente 1 e exibe o resultado."""
        session_id = cl.user_session.get("session_id")
        user_prompt = message.content

        loading_msg = await cl.Message(
            content="🔄 *Encaminhando seu chamado para a esteira assíncrona de triagem do n8n...*"
        ).send()

        result_data = None
        pipeline = None
        ticket_ref = None
        agent1_task_id = None
        followup_actions = None
        source = "n8n Webhook (assíncrono: 202 + polling de status)"

        # 1. Aciona o Webhook do n8n (Gatilho Principal - Slide 8).
        #    O n8n NÃO espera os agentes: responde 202 + ticket_id imediatamente.
        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                n8n_resp = await client.post(
                    N8N_WEBHOOK_URL,
                    json={
                        "user_prompt": user_prompt,
                        "session_id": session_id
                    }
                )
                if n8n_resp.status_code != 202:
                    raise RuntimeError(f"n8n respondeu HTTP {n8n_resp.status_code}")
                ticket_id = n8n_resp.json().get("ticket_id")
                loading_msg.content = (
                    f"✅ Recebemos seu chamado (**{ticket_id}**). Estou analisando, só um instante..."
                )
                await loading_msg.update()

                final = await poll_n8n_ticket(client, ticket_id, loading_msg)
                if final.get("status") == "error":
                    loading_msg.content = (
                        f"❌ **Erro no processamento do ticket `{ticket_id}`**\n\n"
                        f"`{final.get('error')}`\n\n"
                        "**Fallback aplicado pelo n8n:** o ticket foi marcado como `error` na Data Table, "
                        "o Error Workflow foi acionado e a equipe foi avisada no Discord (#helpdesk-alertas)."
                    )
                    await loading_msg.update()
                    await cl.Message(
                        content="O que deseja ver sobre esta falha?",
                        actions=[
                            cl.Action(name="recent_alerts", label="Ver alerta gerado (Error Workflow)", icon="siren", payload={}),
                            cl.Action(name="ticket_status", label="Consultar status no n8n", icon="search",
                                      payload={"ticket_id": ticket_id, "created_at": "", "completed_at": ""}),
                            cl.Action(name="check_services", label="Verificar serviços", icon="activity", payload={}),
                        ],
                    ).send()
                    return
                if final.get("status") != "done":
                    loading_msg.content = (
                        f"⏳ O ticket `{ticket_id}` ainda está em processamento. "
                        f"Consulte depois em `{N8N_STATUS_URL}?ticket_id={ticket_id}`."
                    )
                    await loading_msg.update()
                    return

                pipeline = final.get("result") or {}
                result_data = pipeline.get("triage_n1") or {}
                ticket_ref = ticket_id
                agent1_task_id = pipeline.get("agent1_task_id")
                followup_actions = ticket_actions(
                    ticket_id, final.get("created_at", ""), final.get("completed_at", "")
                )
            except Exception:
                # 2. Fallback transparente para a API REST direta do Agente 1 (caso o n8n não esteja rodando localmente)
                source = "Agente 1 API (Direto com Polling)"
                try:
                    run_resp = await client.post(
                        f"{AGENT1_API_URL}/run",
                        headers=AGENT1_HEADERS,
                        json={
                            "user_prompt": user_prompt,
                            "session_id": session_id
                        }
                    )
                    if run_resp.status_code == 202:
                        task_id = run_resp.json().get("task_id")
                        agent1_task_id = task_id
                        # Polling assíncrono em /status/{task_id}
                        for _ in range(60):
                            await asyncio.sleep(2.0)
                            status_resp = await client.get(f"{AGENT1_API_URL}/status/{task_id}", headers=AGENT1_HEADERS)
                            if status_resp.status_code == 200:
                                status_data = status_resp.json()
                                if status_data.get("status") == "done":
                                    result_data = status_data.get("result")
                                    break
                                elif status_data.get("status") == "error":
                                    loading_msg.content = f"❌ Erro no processamento: {status_data.get('error')}"
                                    await loading_msg.update()
                                    return
                except Exception as ex:
                    loading_msg.content = (
                            f"⚠️ **Falha de Conexão com os Serviços:**\n\n"
                            f"Não foi possível conectar ao n8n ({N8N_WEBHOOK_URL}) nem à API do Agente 1 ({AGENT1_API_URL}).\n"
                            f"Detalhe: `{ex}`\n\n"
                            f"Certifique-se de que os serviços estão em execução (`uvicorn agent1.app:app --port 8001`)."
                    )
                    await loading_msg.update()
                    return

        if not result_data:
            loading_msg.content = "⚠️ O processamento da triagem excedeu o tempo limite. Tente novamente."
            await loading_msg.update()
            return

        # ------------------------------------------------------------------
        # TP5 (feedback do professor): resposta CURTA, escrita para quem abriu o chamado.
        # O laudo técnico completo fica guardado na sessão e aparece só pelo botão.
        # ------------------------------------------------------------------
        user_message = (result_data.get("user_message") or "").strip() or result_data.get(
            "recommended_action", "Recebemos seu chamado e a equipe de suporte vai analisar.")

        footer = ""
        if ticket_ref:
            footer = f"\n\n🎫 Chamado **{ticket_ref}**"
            if result_data.get("requires_human_escalation"):
                minutes = ((pipeline or {}).get("subworkflow_sla") or {}).get("sla_target_minutes")
                if minutes:
                    footer += f" · prazo de atendimento: **{_human_deadline(minutes)}**"

        technical = {
            "source": source, "session_id": session_id, "ticket_id": ticket_ref, "task_id": agent1_task_id,
            "triage": result_data, "pipeline": pipeline,
        }
        cl.user_session.set(f"tech_{ticket_ref or agent1_task_id}", technical)

        loading_msg.content = user_message + footer
        await loading_msg.update()

        key = ticket_ref or agent1_task_id
        actions = [cl.Action(name="tech_details", label="Ver detalhes técnicos", icon="file-text", payload={"key": key}),
                   cl.Action(name="trace", label="Como cheguei nesta resposta", icon="route",
                             payload={"task_id": agent1_task_id or ""})]
        kb_ids = await _kb_ids_used(agent1_task_id, result_data)
        for kb_id in kb_ids[:2]:
            actions.append(cl.Action(name="kb_full", label=f"Ver procedimento completo ({kb_id})", icon="book-open",
                                     payload={"kb_id": kb_id}))
        if followup_actions:
            actions += followup_actions
        await cl.Message(content="", actions=actions).send()


else:
    def main():
        print("Para executar o Chatbot Corporativo, instale o Chainlit:")
        print("  pip install chainlit")
        print("E inicie com:")
        print("  chainlit run chatbot/app.py -w")

    if __name__ == "__main__":
        main()
