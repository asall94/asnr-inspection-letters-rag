"""Evaluation-only retrieval cache: a query already searched is replayed from disk, so comparing generator prompts costs no
reranker request (the free semantic ranker allows 1,000 requests per month).

The cache stores the retrieval result (hits, scores, timings, tokens, semantic requests used) under a key made of the retrieval
settings and the query text; the generator and the judge always run live. The file is append-only JSONL, written after every
search: an interrupted run (for example by a quota error) resumes where it stopped.
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import asdict
from pathlib import Path

from .config import ROOT, Settings
from .retrieval import Hit, RetrievalResult, Retriever

DEFAULT_PATH = ROOT / "data" / "processed" / "retrieval-cache.jsonl"  # data/processed/ is ignored by Git


def cache_key(s: Settings, query: str, top_k: int | None) -> str:
    parts = [s.index_name, s.retrieval_mode, str(s.semantic_reranker), str(s.candidates), str(s.max_chunks_per_letter),
             str(top_k or s.top_k), s.embedding_model, str(s.embedding_dimensions), query]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


class RetrievalCache:
    def __init__(self, path: Path = DEFAULT_PATH) -> None:
        self.path, self._lock = path, threading.Lock()
        self._entries: dict[str, dict] = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    entry = json.loads(line)
                    self._entries[entry["key"]] = entry

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: str) -> dict | None:
        return self._entries.get(key)

    def put(self, key: str, query: str, result: RetrievalResult, semantic: int) -> None:
        entry = {"key": key, "query": query, "semantic": semantic, "result": asdict(result)}
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self._entries[key] = entry


class CachedRetriever:
    """Same interface as Retriever (search, warm_up, semantic_requests)."""

    def __init__(self, inner: Retriever, cache: RetrievalCache, settings: Settings) -> None:
        self._inner, self._cache, self._s = inner, cache, settings
        self._replayed = 0
        self._lock = threading.Lock()
        self._live_lock = threading.Lock()  # a live search is measured alone: the requests it used are read from the shared counter

    @property
    def semantic_requests(self) -> int:
        """Requests the question needed, whether sent now or recorded earlier: the same figure a live run reports."""
        return self._inner.semantic_requests + self._replayed

    @property
    def live_requests(self) -> int:
        """Requests actually sent to the semantic ranker by this retriever."""
        return self._inner.semantic_requests

    def warm_up(self) -> None:
        self._inner.warm_up()

    def search(self, query: str, top_k: int | None = None) -> RetrievalResult:
        key = cache_key(self._s, query, top_k)
        entry = self._cache.get(key)
        if entry is not None:
            return self._replay(entry)
        with self._live_lock:
            entry = self._cache.get(key)  # another thread may have searched the same query meanwhile
            if entry is None:
                before = self._inner.semantic_requests
                result = self._inner.search(query, top_k=top_k)
                self._cache.put(key, query, result, self._inner.semantic_requests - before)
                return result
        return self._replay(entry)

    def _replay(self, entry: dict) -> RetrievalResult:
        with self._lock:
            self._replayed += entry["semantic"]
        data = entry["result"]
        return RetrievalResult(**{**data, "hits": [Hit(**h) for h in data["hits"]]})
