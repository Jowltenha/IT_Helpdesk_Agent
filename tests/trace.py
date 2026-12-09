"""
Consulta dos traces de execução do Agente 1 (agent1/execution_log.jsonl).

Cada triagem grava uma linha com o caminho completo até o laudo:
  1. guardrail de entrada (padrões de prompt injection encontrados)
  2. RAG: trechos (chunks) mais parecidos com o chamado e a similaridade de cada um
  3. passos do agente: cada chamada ao modelo e cada ferramenta (argumentos, resultado, tempo)
  4. saída estruturada: texto bruto do modelo e o resultado da validação Pydantic
  5. ajustes que o código fez depois (e-mail, confiança, flags de segurança)

Uso (a partir da raiz do repositório):
    python tests/trace.py --last 3                       # resumo das 3 últimas execuções
    python tests/trace.py --run task_ab12cd34ef56        # trace completo de uma execução (= task_id do Agente 1)
    python tests/trace.py --ticket TCK-20261208-...      # trace pelo número do chamado (busca no log do Agente 2 e no n8n)
    python tests/trace.py --tool lookup_user_account     # todas as execuções que usaram essa ferramenta
    python tests/trace.py --text "folha de pagamento"    # execuções cujo chamado contém o texto
    python tests/trace.py --run task_... --json          # o JSON bruto da linha do log
"""
import argparse
import json
import os
import sys
from typing import Any, Dict, Iterator, List, Optional

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
AGENT1_LOG = os.path.join(ROOT, "agent1", "execution_log.jsonl")
AGENT2_LOG = os.path.join(ROOT, "agent2", "execution_log.jsonl")


def read_log(path: str) -> Iterator[Dict[str, Any]]:
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue
    except FileNotFoundError:
        return


def tools_used(entry: Dict[str, Any]) -> List[str]:
    steps = (entry.get("trace") or {}).get("3_agent_steps") or []
    return [s["tool"] for s in steps if s.get("type") == "tool_call"] or (entry.get("output") or {}).get("tools_invoked", [])


def summary_line(entry: Dict[str, Any]) -> str:
    out = entry.get("output") or {}
    return (f"{entry.get('timestamp', '')[:19]}  {entry.get('run_id') or '(sem run_id)':20}  "
            f"{entry.get('duration_seconds', 0):>5}s  {out.get('category', '-'):15} {out.get('severity', '-'):8} "
            f"ferramentas={tools_used(entry)}\n    chamado: {entry.get('user_prompt', '')[:110]}")


def print_trace(entry: Dict[str, Any]) -> None:
    trace = entry.get("trace") or {}
    out = entry.get("output") or {}
    print("=" * 100)
    print(f"RUN {entry.get('run_id')}  |  {entry.get('timestamp')}  |  {entry.get('duration_seconds')} s  |  "
          f"modelo {entry.get('agent_model')}  |  prompt {entry.get('prompt_version')}")
    print(f"CHAMADO: {entry.get('user_prompt')}")
    if not trace:
        print("\n(execução antiga, gravada antes do trace existir: só há a saída final)")
    if trace:
        g = trace.get("1_guardrail", {})
        print(f"\n[1] GUARDRAIL  prompt injection: {g.get('prompt_injection_patterns') or 'nenhum padrão'}")

        r = trace.get("2_rag_context", {})
        print(f"\n[2] RAG  ({r.get('indexed_chunks', '?')} chunks indexados, limiar {r.get('min_similarity')})")
        for m in r.get("top_matches", []):
            mark = "→ usado" if any(m["chunk_id"] == x["chunk_id"] for x in r.get("returned", [])) else "  abaixo/fora do top"
            print(f"     {m['chunk_id']:10} {m['score']:.3f}  {mark}   {m['section']}")

        print("\n[3] PASSOS DO AGENTE")
        for s in trace.get("3_agent_steps", []):
            if s["type"] == "llm_call":
                print(f"     {s['t_ms']:>6} ms  modelo (volta {s['turn']})")
            elif s["type"] == "tool_call":
                print(f"     {s['t_ms']:>6} ms  → {s['tool']}({json.dumps(s.get('arguments'), ensure_ascii=False)})")
            elif s["type"] == "tool_result":
                res = s.get("result")
                short = json.dumps(res, ensure_ascii=False)
                print(f"     {s['t_ms']:>6} ms  ← {s['tool']} ({s.get('duration_ms')} ms): {short[:180]}{'…' if len(short) > 180 else ''}")

        so = trace.get("4_structured_output", {})
        print(f"\n[4] SAÍDA ESTRUTURADA  schema {so.get('schema')}  |  {so.get('llm_calls')} chamadas ao modelo")
        for i, a in enumerate(so.get("validation_attempts", []), 1):
            raw = (a.get("raw_model_output") or "").replace("\n", " ")
            print(f"     tentativa {i}: Pydantic {a.get('pydantic_validation')}  |  "
                  f"JSON extraído de texto/markdown: {a.get('json_extracted_from_text')}")
            print(f"       bruto: {raw[:220]}{'…' if len(raw) > 220 else ''}")

        print("\n[5] AJUSTES FEITOS PELO CÓDIGO")
        for adj in trace.get("5_system_adjustments", []) or ["nenhum"]:
            print(f"     - {adj}")

    if entry.get("error"):
        print(f"\nERRO: {entry['error']}")
    else:
        print(f"\nRESULTADO: {out.get('category')} / {out.get('severity')} / humano={out.get('requires_human_escalation')}"
              f" / confiança={out.get('confidence_score')} / ferramentas={out.get('tools_invoked')}")
        print(f"MENSAGEM AO COLABORADOR: {out.get('user_message', '')}")


def find_by_ticket(ticket: str) -> Optional[Dict[str, Any]]:
    """
    O número do chamado (TCK-...) é criado pelo n8n e não chega ao Agente 1. A ligação é feita
    pelo horário: a execução do Agente 2 desse ticket guarda o horário; a triagem do Agente 1
    é a última que terminou antes dela.
    """
    a2 = next((e for e in read_log(AGENT2_LOG) if (e.get("request") or {}).get("ticket_id") == ticket), None)
    if a2 is None:
        return None
    a2_start = a2["timestamp"]
    before = [e for e in read_log(AGENT1_LOG) if e.get("timestamp", "") <= a2_start]
    return before[-1] if before else None


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description="Consulta os traces do Agente 1")
    ap.add_argument("--last", type=int, help="resumo das N últimas execuções")
    ap.add_argument("--run", help="trace completo de uma execução (run_id = task_id do Agente 1)")
    ap.add_argument("--ticket", help="trace pelo número do chamado TCK-...")
    ap.add_argument("--tool", help="execuções que usaram esta ferramenta")
    ap.add_argument("--text", help="execuções cujo chamado contém este texto")
    ap.add_argument("--json", action="store_true", help="imprime a linha bruta do log")
    args = ap.parse_args(argv)

    entries = list(read_log(AGENT1_LOG))
    if args.run or args.ticket:
        entry = (next((e for e in entries if e.get("run_id") == args.run), None) if args.run
                 else find_by_ticket(args.ticket))
        if not entry:
            print("Execução não encontrada.")
            return 1
        print(json.dumps(entry, indent=2, ensure_ascii=False)) if args.json else print_trace(entry)
        return 0

    selected = entries
    if args.tool:
        selected = [e for e in selected if args.tool in tools_used(e)]
    if args.text:
        selected = [e for e in selected if args.text.lower() in (e.get("user_prompt") or "").lower()]
    selected = selected[-(args.last or 10):]
    if not selected:
        print("Nenhuma execução encontrada.")
        return 1
    print(f"{len(selected)} execução(ões) — use --run <run_id> para ver o trace completo\n")
    for e in selected:
        print(summary_line(e))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
