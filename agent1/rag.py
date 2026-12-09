"""
Engine RAG do Agente 1: embeddings vetoriais densos (1536 dimensões) + similaridade de cosseno.

TP5 — o que mudou e por quê:
  * O modelo `text-embedding-3-small` não existe no proxy 9Router ("No credentials for provider:
    openai"). No TP4, toda chamada caía num `except` que gerava um vetor por hash SHA-256 dos
    tokens: na prática um RAG de palavras-chave disfarçado (o mesmo tipo de fallback penalizado
    no TP2). Agora usamos `gemini-embedding-001`, servido de verdade pelo proxy, reduzido a
    1536 dimensões (Matryoshka) — configurável por EMBEDDING_MODEL / EMBEDDING_DIMENSIONS.
  * Foi removido o fallback por hash. Se o endpoint de embeddings falhar, a busca devolve
    status KB_INDISPONIVEL e o agente é instruído a dizer isso (falha explícita, nunca simulada).
  * Foi removido o "bônus" de +0.08 por palavra-chave, que inflava scores artificialmente.
  * Limiar mínimo de similaridade (RAG_MIN_SIMILARITY, padrão 0.63), recalibrado com chunks em
    tests/results/rag_calibration.json: 10 consultas relevantes ficaram entre 0.657 e 0.794,
    e 5 irrelevantes ("impressora sem toner", "pedir férias"...) ficaram ≤ 0.598. Abaixo do
    limiar nenhum trecho é devolvido, evitando que o modelo cite um SOP sem relação com o chamado.
    (Antes do chunking: 7 relevantes entre 0.643 e 0.778, irrelevantes ≤ 0.593, limiar 0.62.)
  * Cada artigo ganhou "keywords" (termos que os usuários realmente escrevem, ex.: "home
    office", "esqueci a senha"), que entram no texto indexado — a busca segue 100% vetorial.
  * A base de conhecimento passou a ser fonte única: a tool `query_troubleshooting_kb`
    consulta este mesmo índice (antes ela tinha artigos fictícios próprios, KB-40301/KB-80802).
  * Os artigos ficam em arquivos Markdown (`agent1/kb/KB-101.md` ... `KB-104.md`) — o dado
    não estruturado do sistema — e são carregados por `load_kb_documents()`.
  * CHUNKING "small-to-big" (feedback do professor, dez/2026): os documentos são divididos em
    chunks (cada parágrafo de cada seção `##`); a busca é feita nos chunks e, depois do match,
    o agente recebe a SEÇÃO INTEIRA onde o parágrafo está. Os manuais maiores KB-201 (VPN) e
    KB-202 (Contas e Senhas) mostram o efeito; os artigos curtos KB-10x são um chunk cada.
    O documento inteiro fica disponível em `get_full_document()` (botão "ver manual" do chatbot).
"""
import math
import os
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"))

KB_DIR = os.getenv("KB_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kb"))


def load_kb_documents(kb_dir: str = KB_DIR) -> List[Dict[str, Any]]:
    """
    Carrega a Base de Conhecimento (DADO NÃO ESTRUTURADO) a partir de arquivos Markdown.

    Cada artigo é um arquivo `agent1/kb/KB-XXX.md`: um cabeçalho simples entre `---`
    (id, title, category, keywords) e o procedimento em texto livre no corpo. Para incluir
    um artigo novo basta criar o arquivo e reiniciar o agente (o índice de embeddings é
    recalculado na primeira busca). Ordem determinística por nome de arquivo.
    """
    documents: List[Dict[str, Any]] = []
    for name in sorted(os.listdir(kb_dir)):
        if not name.endswith(".md"):
            continue
        with open(os.path.join(kb_dir, name), encoding="utf-8") as f:
            raw = f.read()
        meta: Dict[str, str] = {}
        body = raw
        if raw.startswith("---"):
            _, header, body = raw.split("---", 2)
            for line in header.strip().splitlines():
                key, _, value = line.partition(":")
                meta[key.strip()] = value.strip()
        content = " ".join(line.strip() for line in body.strip().splitlines() if line.strip())
        documents.append({
            "id": meta.get("id", name[:-3]),
            "title": meta.get("title", name[:-3]),
            "category": meta.get("category", "Outros"),
            "keywords": meta.get("keywords", ""),
            "content": content,
            "body": body.strip(),
            "source_file": f"agent1/kb/{name}",
        })
    if not documents:
        raise FileNotFoundError(f"Nenhum artigo .md encontrado em {kb_dir}")
    return documents


def _split_paragraphs(text: str) -> List[str]:
    return [" ".join(p.split()) for p in text.split("\n\n") if p.strip()]


def build_chunks(documents: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Divide cada documento em CHUNKS para a busca (TP5, feedback do professor).

    Estratégia "small-to-big":
      * Documento com seções `## ...` (manual): cada SEÇÃO é uma unidade de contexto, e cada
        PARÁGRAFO da seção vira um chunk pesquisável. O embedding é do parágrafo (preciso);
        o que volta para o agente é a SEÇÃO INTEIRA onde o parágrafo está (contexto completo,
        sem cortar o procedimento no meio).
      * Documento sem seções (artigo curto KB-10x): o documento inteiro é um único chunk.
    Cada chunk tem um id estável: "KB-201#4" = seção 4 do KB-201 (ou "KB-104#1" para artigo curto).
    """
    chunks: List[Dict[str, Any]] = []
    for doc in documents:
        body = doc.get("body", doc["content"])
        if "\n## " not in "\n" + body:
            chunks.append({**_chunk_base(doc), "chunk_id": f"{doc['id']}#1", "section": doc["title"],
                           "text": doc["content"], "section_text": doc["content"]})
            continue
        parts = ("\n" + body).split("\n## ")[1:]
        for n, part in enumerate(parts, start=1):
            heading, _, rest = part.partition("\n")
            section_text = " ".join(rest.split())
            for p, paragraph in enumerate(_split_paragraphs(rest), start=1):
                chunks.append({**_chunk_base(doc), "chunk_id": f"{doc['id']}#{n}" + (f".{p}" if p > 1 else ""),
                               "section": heading.strip(), "text": paragraph, "section_text": section_text})
    return chunks


def _chunk_base(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": doc["id"], "title": doc["title"], "category": doc["category"],
            "keywords": doc["keywords"], "source_file": doc["source_file"]}


def get_full_document(article_id: str) -> Optional[Dict[str, Any]]:
    """Documento completo (para "ver o manual inteiro" no chatbot)."""
    return next((d for d in load_kb_documents() if d["id"] == article_id), None)


KB_DOCUMENTS: List[Dict[str, Any]] = load_kb_documents()


class RAGUnavailableError(RuntimeError):
    """O endpoint de embeddings não respondeu; a busca não pode ser feita."""


class VectorEmbeddingRAG:
    """Busca semântica nos artigos da KB por embeddings densos e similaridade de cosseno."""

    def __init__(
        self,
        embedding_model: Optional[str] = None,
        dimensions: Optional[int] = None,
        min_similarity: Optional[float] = None,
    ):
        self.embedding_model = embedding_model or os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")
        self.dimensions = int(dimensions or os.getenv("EMBEDDING_DIMENSIONS", "1536"))
        self.min_similarity = float(min_similarity if min_similarity is not None else os.getenv("RAG_MIN_SIMILARITY", "0.63"))
        self.api_key = os.getenv("OPENAI_API_KEY", "")
        self.base_url = os.getenv("OPENAI_BASE_URL", "http://localhost:20128/v1")
        self.documents = KB_DOCUMENTS
        self.chunks: List[Dict[str, Any]] = build_chunks(self.documents)
        self.doc_embeddings: List[List[float]] = []  # um embedding por CHUNK (mesma ordem de self.chunks)
        self.last_trace: Dict[str, Any] = {}          # detalhes da última busca (usado no trace de execução)
        self._client: Optional[OpenAI] = None

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=20.0)
        return self._client

    def _embed(self, texts: List[str]) -> List[List[float]]:
        """Gera embeddings reais em lote. Sem fallback simulado: falha vira RAGUnavailableError."""
        try:
            response = self.client.embeddings.create(
                input=texts, model=self.embedding_model, dimensions=self.dimensions
            )
        except Exception as exc:  # noqa: BLE001 - qualquer falha de rede/provedor
            raise RAGUnavailableError(f"Endpoint de embeddings indisponível ({self.embedding_model}): {exc}") from exc
        return [item.embedding for item in response.data]

    def _ensure_index(self) -> None:
        """Indexa os CHUNKS na primeira busca (lazy), para o serviço subir mesmo com o proxy fora do ar."""
        if self.doc_embeddings:
            return
        # Cada chunk é indexado com o título do documento e o nome da seção, para não perder o
        # contexto ("Manual da VPN > A VPN cai ou fica lenta: Quedas a cada poucos minutos...").
        texts = [f"{c['title']} > {c['section']}. {c['text']} Termos relacionados: {c['keywords']}" for c in self.chunks]
        self.doc_embeddings = self._embed(texts)

    @staticmethod
    def _cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
        dot = sum(a * b for a, b in zip(vec1, vec2))
        norm1 = math.sqrt(sum(a * a for a in vec1))
        norm2 = math.sqrt(sum(b * b for b in vec2))
        if norm1 == 0 or norm2 == 0:
            return 0.0
        return dot / (norm1 * norm2)

    def retrieve(self, query: str, top_k: int = 2) -> List[Tuple[Dict[str, Any], float]]:
        """
        Busca nos CHUNKS e devolve até top_k SEÇÕES distintas com similaridade >= min_similarity.

        Small-to-big: o match é feito no parágrafo (chunk); o resultado devolvido é a seção
        inteira onde ele está (`content` = texto completo da seção), com `chunk_id`, `section`
        e `matched_text` (o parágrafo exato que casou). Lança RAGUnavailableError sem embeddings.
        """
        self._ensure_index()
        query_embedding = self._embed([query])[0]
        scored = sorted(
            ((chunk, round(self._cosine_similarity(query_embedding, vec), 3))
             for chunk, vec in zip(self.chunks, self.doc_embeddings)),
            key=lambda x: x[1], reverse=True,
        )
        results: List[Tuple[Dict[str, Any], float]] = []
        seen_sections = set()
        for chunk, score in scored:
            if score < self.min_similarity or len(results) >= top_k:
                break
            section_key = (chunk["id"], chunk["section"])
            if section_key in seen_sections:  # dois parágrafos da mesma seção: devolve a seção uma vez
                continue
            seen_sections.add(section_key)
            results.append(({
                "id": chunk["id"], "title": chunk["title"], "category": chunk["category"],
                "section": chunk["section"], "chunk_id": chunk["chunk_id"], "matched_text": chunk["text"],
                "content": chunk["section_text"], "source_file": chunk["source_file"],
            }, score))
        self.last_trace = {
            "query": query,
            "indexed_chunks": len(self.chunks),
            "top_matches": [{"chunk_id": c["chunk_id"], "section": c["section"], "score": s} for c, s in scored[:5]],
            "returned": [{"chunk_id": d["chunk_id"], "section": d["section"], "score": s} for d, s in results],
            "min_similarity": self.min_similarity,
        }
        return results

    def format_rag_context(self, query: str, top_k: int = 2) -> str:
        """Formata os artigos recuperados como bloco de contexto para as instruções do agente."""
        header = "--- CONTEXTO PROCEDURAL (RAG KB RETRIEVAL VIA EMBEDDINGS) ---"
        try:
            results = self.retrieve(query, top_k=top_k)
        except RAGUnavailableError as exc:
            return f"{header}\nKB_INDISPONIVEL: {exc}. Informe no laudo que a Base de Conhecimento não pôde ser consultada."
        if not results:
            return (
                f"{header}\nSEM_ARTIGO_RELEVANTE: nenhum artigo atingiu similaridade >= {self.min_similarity}. "
                "Não cite IDs de artigo; recomende coleta de evidências e encaminhamento ao suporte do módulo."
            )
        lines = [header]
        for doc, score in results:
            lines.append(f"• Artigo ID: {doc['id']} | Título: {doc['title']} | Seção: {doc['section']} "
                         f"(chunk {doc['chunk_id']}, Similaridade Cosseno: {score})")
            lines.append(f"  Categoria: {doc['category']}")
            lines.append(f"  Procedimento: {doc['content']}\n")
        return "\n".join(lines)


_SHARED_RAG: Optional[VectorEmbeddingRAG] = None


def get_shared_rag() -> VectorEmbeddingRAG:
    """Instância única (o índice da KB é calculado uma vez por processo)."""
    global _SHARED_RAG
    if _SHARED_RAG is None:
        _SHARED_RAG = VectorEmbeddingRAG()
    return _SHARED_RAG
