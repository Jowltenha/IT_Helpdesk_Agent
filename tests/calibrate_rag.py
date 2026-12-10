"""
Calibração do limiar de similaridade do RAG do Agente 1 (embeddings reais via proxy).

Desde o chunking (dez/2026) a busca é feita nos CHUNKS (seções dos manuais e artigos curtos).
Para cada consulta relevante, aceita-se como acerto qualquer chunk de um conjunto esperado
(ex.: o artigo curto KB-104 OU a seção "Esqueci minha senha" do manual KB-202).

Grava tests/results/rag_calibration.json. Uso: python tests/calibrate_rag.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from agent1.rag import VectorEmbeddingRAG

RELEVANT = [
    # Consulta curta e genérica: qualquer trecho de VPN é um acerto aceitável no 1º lugar
    ("vpn caindo home office", {"KB-102#1", "KB-201#4", "KB-201#1", "KB-201#3"}),
    ("A VPN corporativa cai a cada 5 minutos desde cedo", {"KB-102#1", "KB-201#4"}),
    ("a VPN não conecta, aparece TLS handshake failed", {"KB-201#3"}),
    ("como instalo a VPN no notebook novo", {"KB-201#2"}),
    ("computador nao liga tela preta LED apagado", {"KB-103#1"}),
    ("erro 403 folha conta bloqueada", {"KB-101#1", "KB-202#5", "KB-202#4"}),
    ("Nao consigo acessar a folha de pagamento, erro 403", {"KB-101#1", "KB-202#5"}),
    ("esqueci minha senha do outlook", {"KB-104#1", "KB-202#3"}),
    ("minha conta foi bloqueada depois de errar a senha", {"KB-202#4", "KB-104#1"}),
    ("qual o tamanho mínimo da senha", {"KB-202#2"}),
    ("como configurar a VPN no Linux", {"KB-201#6"}),
]
IRRELEVANT = [
    "impressora do terceiro andar sem toner",
    "como pedir ferias no RH",
    "quero trocar meu mouse por um sem fio",
    "o cafe da copa acabou",
    "excel travando ao abrir planilha grande",
]


def main():
    rag = VectorEmbeddingRAG(min_similarity=0.0)
    out = {"embedding_model": rag.embedding_model, "dimensions": rag.dimensions,
           "indexed_chunks": len(rag.chunks), "relevant": [], "irrelevant": []}
    for q, expected in RELEVANT:
        rag.retrieve(q, top_k=4)
        top = rag.last_trace["top_matches"][0]
        out["relevant"].append({"query": q, "expected": sorted(expected), "top1": top["chunk_id"],
                                "section": top["section"], "score": top["score"],
                                "correct": top["chunk_id"] in expected})
    for q in IRRELEVANT:
        rag.retrieve(q, top_k=4)
        top = rag.last_trace["top_matches"][0]
        out["irrelevant"].append({"query": q, "top1": top["chunk_id"], "score": top["score"]})
    rel_min = min(r["score"] for r in out["relevant"])
    irr_max = max(r["score"] for r in out["irrelevant"])
    out["summary"] = {"relevant_min": rel_min, "irrelevant_max": irr_max,
                      "chosen_threshold": round((rel_min + irr_max) / 2, 2),
                      "top1_accuracy": sum(r["correct"] for r in out["relevant"]) / len(RELEVANT)}
    path = os.path.join(os.path.dirname(__file__), "results", "rag_calibration.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(json.dumps(out["summary"], ensure_ascii=False))
    for r in out["relevant"]:
        if not r["correct"]:
            print("  ERRO top1:", r["query"], "->", r["top1"], "esperado", r["expected"])


if __name__ == "__main__":
    main()
