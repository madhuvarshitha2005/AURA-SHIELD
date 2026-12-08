"""Optional semantic RAG for the existing AURA-SHIELD knowledge base.

The application already has a tested lexical retriever in ``assistant.py``.  This
module adds an upgrade path without making heavyweight ML packages a runtime
requirement: Sentence Transformers + FAISS are used when installed, while the
same curated documents remain searchable with a local TF-IDF fallback.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from .config import DATA_DIR


@dataclass(frozen=True)
class Chunk:
    id: str
    document_id: str
    title: str
    text: str
    source: str
    content_hash: str
    metadata: dict[str, Any]


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def chunk_text(text: str, chunk_size: int = 650, overlap: int = 100) -> list[str]:
    if chunk_size < 80 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("chunk_size must be >= 80 and overlap must be in [0, chunk_size)")
    words = clean_text(text).split()
    out: list[str] = []
    step = chunk_size - overlap
    for start in range(0, len(words), step):
        part = " ".join(words[start:start + chunk_size])
        if part:
            out.append(part)
        if start + chunk_size >= len(words):
            break
    return out


class RAGIndex:
    def __init__(self, kb_path: Path | None = None, chunk_size: int = 650, overlap: int = 100):
        self.kb_path = kb_path or (DATA_DIR / "safety_kb.json")
        self.chunk_size, self.overlap = chunk_size, overlap
        self.model_name = os.getenv("AURA_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
        self.requested_backend = os.getenv("AURA_RAG_BACKEND", "auto").strip().lower()
        self.backend = "tfidf"
        self.backend_error = None
        self._embedder = None
        self._faiss = None
        self._vectors = None
        self._tfidf = None
        self._build()

    def _build(self) -> None:
        payload = json.loads(self.kb_path.read_text(encoding="utf-8"))
        self.meta = payload.get("meta", {})
        chunks: list[Chunk] = []
        seen: set[str] = set()
        for doc in payload.get("documents", []):
            source = f"dataset://{self.kb_path.name}#{doc['id']}"
            text = clean_text(doc.get("text", ""))
            for idx, part in enumerate(chunk_text(text, self.chunk_size, self.overlap)):
                digest = hashlib.sha256(part.encode("utf-8")).hexdigest()
                if digest in seen:
                    continue
                seen.add(digest)
                chunks.append(Chunk(f"{doc['id']}:{idx}", doc["id"], doc["title"], part,
                                    source, digest, {"tags": doc.get("tags", ""), "verified": True}))
        self.chunks = chunks
        corpus = [f"{c.title} {c.metadata.get('tags', '')} {c.text}" for c in chunks]
        semantic_requested = self.requested_backend in ("semantic", "sentence-transformers", "faiss") or \
            (self.requested_backend == "auto" and os.getenv("AURA_USE_SEMANTIC_RAG", "0") == "1")
        if semantic_requested:
            try:
                from sentence_transformers import SentenceTransformer
                self._embedder = SentenceTransformer(self.model_name)
                self._vectors = np.asarray(self._embedder.encode(corpus, normalize_embeddings=True), dtype="float32")
                try:
                    import faiss
                    self._faiss = faiss.IndexFlatIP(self._vectors.shape[1])
                    self._faiss.add(self._vectors)
                    self.backend = "sentence-transformers+faiss"
                except Exception as exc:
                    # Python/platforms without a FAISS wheel can still verify
                    # semantic embeddings with exact NumPy cosine search.
                    self.backend_error = f"faiss unavailable: {type(exc).__name__}: {exc}"
                    self.backend = "sentence-transformers+numpy"
                return
            except Exception as exc:  # optional dependency/model/network failure is fail-closed
                self.backend_error = f"{type(exc).__name__}: {exc}"
        self._tfidf = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english")
        self._matrix = self._tfidf.fit_transform(corpus)

    def search(self, query: str, k: int = 4, threshold: float = 0.10, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        started = time.perf_counter()
        if not query.strip():
            return {"status": "no_match", "results": [], "latency_ms": 0.0, "backend": self.backend}
        if self.backend == "sentence-transformers+faiss":
            q = np.asarray(self._embedder.encode([query], normalize_embeddings=True), dtype="float32")
            search_k = len(self.chunks) if metadata else min(k, len(self.chunks))
            scores, indexes = self._faiss.search(q, search_k)
            pairs = zip(indexes[0].tolist(), scores[0].tolist())
        elif self.backend == "sentence-transformers+numpy":
            q = np.asarray(self._embedder.encode([query], normalize_embeddings=True), dtype="float32")[0]
            scores = self._vectors @ q
            order = np.argsort(-scores) if metadata else np.argsort(-scores)[:k]
            pairs = ((int(i), float(scores[i])) for i in order)
        else:
            scores = linear_kernel(self._tfidf.transform([query]), self._matrix).ravel()
            order = np.argsort(-scores) if metadata else np.argsort(-scores)[:k]
            pairs = ((int(i), float(scores[i])) for i in order)
        results = []
        for i, score in pairs:
            c = self.chunks[i]
            if metadata and any(c.metadata.get(key) != value for key, value in metadata.items()):
                continue
            if score < threshold:
                continue
            results.append({"id": c.document_id, "chunk_id": c.id, "title": c.title, "text": c.text,
                            "score": round(float(score), 4), "source": c.source, "metadata": c.metadata})
        return {"status": "ok" if results else "insufficient_context", "results": results,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2), "backend": self.backend,
                "threshold": threshold, "model": self.model_name if self.backend != "tfidf" else "tfidf-local"}

    def reindex(self) -> dict[str, Any]:
        self._build()
        return self.status()

    def status(self) -> dict[str, Any]:
        return {"backend": self.backend, "requested_backend": self.requested_backend,
                "model": self.model_name if self.backend != "tfidf" else "tfidf-local",
                "documents": len({c.document_id for c in self.chunks}), "chunks": len(self.chunks),
                "chunk_size": self.chunk_size, "overlap": self.overlap,
                "source": f"dataset://{self.kb_path.name}", "optional_semantic_enabled": os.getenv("AURA_USE_SEMANTIC_RAG", "0") == "1",
                "dependencies": {"sentence_transformers": find_spec("sentence_transformers") is not None,
                                 "faiss": find_spec("faiss") is not None}, "backend_error": self.backend_error}


_INDEX: RAGIndex | None = None


def rag_index() -> RAGIndex:
    global _INDEX
    if _INDEX is None:
        _INDEX = RAGIndex()
    return _INDEX


def retrieval_evaluation_cases() -> list[tuple[str, str]]:
    """Use only question labels already curated beside verified KB documents."""
    payload = json.loads((DATA_DIR / "safety_kb.json").read_text(encoding="utf-8"))
    seen: set[tuple[str, str]] = set()
    cases = []
    for document in payload.get("documents", []):
        for question in document.get("questions", []):
            item = (question.strip(), document["id"])
            if item[0] and item not in seen:
                seen.add(item)
                cases.append(item)
    return cases


def _percentiles(values: list[float]) -> dict[str, float]:
    out = {name: round(float(np.percentile(values, percentile)), 3)
           for name, percentile in (("p50", 50), ("p95", 95), ("p99", 99))}
    out["max"] = round(float(max(values)), 3)
    return out


def verify_citations(answer: str, retrieved: list[dict[str, Any]]) -> dict[str, Any]:
    """Check that cited identifiers/titles are drawn from retrieved documents.

    This is intentionally a deterministic attribution check, not a claim that
    the answer is factually correct. Provider output must still be reviewed by
    a stronger evaluator for production faithfulness claims.
    """
    answer = answer or ""
    allowed = {str(x.get("id")) for x in retrieved} | {str(x.get("title")) for x in retrieved} | {
        str(x.get("source")) for x in retrieved
    }
    citations = sorted({token.strip("[](){}.,:;") for token in re.findall(r"\[[^\]]+\]|dataset://[^\s)]+", answer)})
    normalized = [citation.strip("[]") for citation in citations]
    verified = [citation for citation in normalized if citation in allowed or any(citation in item for item in allowed)]
    return {"citations_found": normalized, "verified_citations": verified,
            "citation_precision": round(len(verified) / len(normalized), 4) if normalized else None,
            "citation_status": "verified" if normalized and len(verified) == len(normalized) else
            ("no_citations" if not normalized else "unverified_citation")}


def lexical_grounding(answer: str, retrieved: list[dict[str, Any]]) -> dict[str, Any]:
    """Return a transparent token-overlap signal for answer/context support.

    This is a screening metric only; it is not an LLM faithfulness judgment.
    """
    tokens = set(re.findall(r"[a-z0-9]{4,}", (answer or "").lower()))
    context = set(re.findall(r"[a-z0-9]{4,}", " ".join(str(x.get("text", "")) for x in retrieved).lower()))
    supported = tokens & context
    return {"answer_tokens": len(tokens), "supported_tokens": len(supported),
            "lexical_support_ratio": round(len(supported) / len(tokens), 4) if tokens else 0.0,
            "faithfulness_method": "lexical_overlap_screening_not_fact_verification"}


def evaluate_rag_answer(answer: str, retrieved: list[dict[str, Any]]) -> dict[str, Any]:
    """Combine attribution and transparent context-support diagnostics."""
    return {**verify_citations(answer, retrieved), **lexical_grounding(answer, retrieved)}


def evaluate_retrieval() -> dict[str, Any]:
    cases = retrieval_evaluation_cases()
    reciprocal, hits, latencies, ndcgs = [], 0, [], []
    for query, expected in cases:
        result = rag_index().search(query, k=3, threshold=0.0)
        ids = [x["id"] for x in result["results"]]
        rank = ids.index(expected) + 1 if expected in ids else 0
        hits += rank > 0
        reciprocal.append(1 / rank if rank else 0)
        ndcgs.append(1 / np.log2(rank + 1) if rank else 0.0)
        latencies.append(result["latency_ms"])
    n = len(cases)
    return {"cases": n, "recall_at_3": round(hits / n, 4), "precision_at_3": round(hits / (n * 3), 4),
            "mrr": round(sum(reciprocal) / n, 4), "ndcg_at_3": round(sum(ndcgs) / n, 4),
            "latency_ms_mean": round(float(np.mean(latencies)), 3),
            "latency_ms": _percentiles(latencies),
            "backend": rag_index().backend,
            "dataset_source": "backend/data/safety_kb.json document.questions",
            "note": "Curated verified-question benchmark; development evaluation, not production accuracy."}


def evaluate_resource_utilization() -> dict[str, Any]:
    """Measure process-independent peak Python allocations for a retrieval batch."""
    import tracemalloc
    tracemalloc.start()
    started = time.perf_counter()
    for query, _ in retrieval_evaluation_cases():
        rag_index().search(query, k=3, threshold=0.0)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"queries": len(retrieval_evaluation_cases()), "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
            "peak_python_allocations_kb": round(peak / 1024, 2), "backend": rag_index().backend}
