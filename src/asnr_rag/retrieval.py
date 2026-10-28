"""Retrieval: question -> ranked chunks from Azure AI Search (keyword, vector or hybrid, optional semantic reranker)."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass

from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizedQuery

from .config import Settings
from .embeddings import Embedder
from .index import SEMANTIC_CONFIG
from .refs import REF_RE

VECTOR_K = 50  # neighbours fed to the fusion; the semantic ranker reranks at most the top 50
SELECT = [
    "chunk_id", "letter_ref", "item_id", "item_type", "section",
    "site", "title", "inspection_date", "page", "content",
]
ITEM_IN_QUESTION_RE = re.compile(
    r"\b(?:demande|observation|constat)\s*(?:n\s*[°o]\s*)?((?:III|II|I)\.\d+)", re.IGNORECASE
)


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    letter_ref: str
    item_id: str
    item_type: str
    section: str
    site: str
    title: str
    inspection_date: str
    page: int
    content: str
    score: float  # reranker score (0-4) when reranked, otherwise the raw search score


@dataclass
class RetrievalResult:
    query: str
    hits: list[Hit]
    filter: str | None
    reranked: bool
    embed_seconds: float
    search_seconds: float
    embed_tokens: int
    exact_match: bool = False  # the question names one letter and one demande, and that chunk was found


def parse_references(question: str) -> tuple[list[str], str | None]:
    """Letter refs and demande id written in the question; they become exact filters."""
    refs: list[str] = []
    for m in REF_RE.finditer(question.upper()):
        ref = re.sub(r"\s+", "-", m.group(1))
        if ref not in refs:
            refs.append(ref)
    item = ITEM_IN_QUESTION_RE.search(question)
    return refs, (item.group(1).upper() if item else None)


def build_filter(refs: list[str], item: str | None) -> str | None:
    if not refs:
        return None
    clause = f"search.in(letter_ref, '{','.join(refs)}', ',')"  # refs match a strict regex: no quote can appear
    if item and len(refs) == 1:
        clause += f" and item_id eq '{item}'"
    return clause


def cap_per_letter(hits: list[Hit], top_k: int, max_per_letter: int) -> list[Hit]:
    kept: list[Hit] = []
    counts: dict[str, int] = {}
    for h in hits:
        if counts.get(h.letter_ref, 0) >= max_per_letter:
            continue
        counts[h.letter_ref] = counts.get(h.letter_ref, 0) + 1
        kept.append(h)
        if len(kept) == top_k:
            break
    return kept


class Retriever:
    def __init__(self, settings: Settings, search_endpoint: str, credential, embedder: Embedder) -> None:
        self._s = settings
        self._client = SearchClient(search_endpoint, settings.index_name, credential)
        self._embedder = embedder
        self.semantic_requests = 0  # counts calls to the semantic ranker (monthly free quota)
        self._count_lock = threading.Lock()

    def search(self, query: str, top_k: int | None = None) -> RetrievalResult:
        s = self._s
        refs, item = parse_references(query)
        flt = build_filter(refs, item)

        vector_queries, embed_s, embed_tokens = None, 0.0, 0
        if s.retrieval_mode in ("vector", "hybrid"):
            start = time.perf_counter()
            vectors, embed_tokens = self._embedder.embed_counted([query])
            embed_s = time.perf_counter() - start
            vector_queries = [VectorizedQuery(vector=vectors[0], k_nearest_neighbors=VECTOR_K, fields="embedding")]

        reranked = s.semantic_reranker and s.retrieval_mode != "vector"
        start = time.perf_counter()
        hits = self._run(query, vector_queries, flt, reranked)
        if not hits and flt and item:  # the exact demande id may be formatted differently: keep the letter only
            flt = build_filter(refs, None)
            hits = self._run(query, vector_queries, flt, reranked)
        search_s = time.perf_counter() - start

        return RetrievalResult(
            query=query,
            hits=cap_per_letter(hits, top_k or s.top_k, s.max_chunks_per_letter),
            filter=flt,
            reranked=reranked,
            embed_seconds=embed_s,
            search_seconds=search_s,
            embed_tokens=embed_tokens,
            exact_match=bool(hits and flt and "item_id eq" in flt),
        )

    def warm_up(self) -> None:
        """Acquire the Entra tokens once so that measured latencies exclude authentication."""
        self._client.get_document_count()

    def _run(self, query: str, vector_queries, flt: str | None, reranked: bool) -> list[Hit]:
        kwargs: dict = {"top": self._s.candidates, "select": SELECT, "filter": flt}
        if vector_queries:
            kwargs["vector_queries"] = vector_queries
        if reranked:
            kwargs.update(query_type="semantic", semantic_configuration_name=SEMANTIC_CONFIG)
            with self._count_lock:
                self.semantic_requests += 1
        text = None if self._s.retrieval_mode == "vector" else query
        score_key = "@search.reranker_score" if reranked else "@search.score"
        return [
            Hit(**{k: r[k] for k in SELECT}, score=float(r.get(score_key) or 0.0))
            for r in self._client.search(search_text=text, **kwargs)
        ]
