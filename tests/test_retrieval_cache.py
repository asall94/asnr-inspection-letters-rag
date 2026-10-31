"""Evaluation retrieval cache: replay without search, per-setting keys, interrupted runs, request accounting (fakes, no Azure call)."""
from __future__ import annotations

import dataclasses
import threading

from asnr_rag.config import load_settings
from asnr_rag.retrieval import Hit, RetrievalResult
from asnr_rag.retrieval_cache import CachedRetriever, RetrievalCache, cache_key

S = load_settings()


def result(query: str) -> RetrievalResult:
    hit = Hit("c1", "INSSN-DEP-2025-0363", "II.2", "demande", "II", "Services centraux d'EDF", "titre", "12/06/2025", 3, f"contenu {query}", 3.2)
    return RetrievalResult(query, [hit], "search.in(letter_ref, 'X', ',')", True, 0.25, 0.5, 11, exact_match=True)


class FakeRetriever:
    def __init__(self, semantic_per_call: int = 1):
        self.semantic_requests, self.calls, self._per_call = 0, [], semantic_per_call

    def search(self, query, top_k=None):
        self.calls.append((query, top_k))
        self.semantic_requests += self._per_call
        return result(query)

    def warm_up(self):
        pass


def test_a_repeated_query_is_replayed_with_its_recorded_figures(tmp_path):
    cache, inner = RetrievalCache(tmp_path / "c.jsonl"), FakeRetriever()
    retriever = CachedRetriever(inner, cache, S)
    first, second = retriever.search("q"), retriever.search("q")
    assert inner.calls == [("q", None)] and first == second
    assert second.hits[0].content == "contenu q" and (second.embed_seconds, second.search_seconds, second.embed_tokens) == (0.25, 0.5, 11)
    assert retriever.live_requests == 1 and retriever.semantic_requests == 2  # the replay reports what the question needed


def test_a_new_process_reads_the_file_and_sends_no_request(tmp_path):
    path = tmp_path / "c.jsonl"
    CachedRetriever(FakeRetriever(semantic_per_call=2), RetrievalCache(path), S).search("q")
    inner = FakeRetriever()
    retriever = CachedRetriever(inner, RetrievalCache(path), S)
    assert retriever.search("q") == result("q") and inner.calls == []
    assert retriever.live_requests == 0 and retriever.semantic_requests == 2  # the filter fallback used two requests when it was recorded


def test_key_depends_on_the_retrieval_settings_and_the_query_only():
    base = cache_key(S, "q", None)
    assert cache_key(S, "q", S.top_k) == base and cache_key(dataclasses.replace(S, generator_rules=not S.generator_rules, crag_enabled=False), "q", None) == base
    for change in ({"semantic_reranker": not S.semantic_reranker}, {"retrieval_mode": "keyword"}, {"candidates": S.candidates + 1},
                   {"chunking_mode": "fixed"}, {"max_chunks_per_letter": S.max_chunks_per_letter + 1}):
        assert cache_key(dataclasses.replace(S, **change), "q", None) != base, change
    assert cache_key(S, "q2", None) != base and cache_key(S, "q", 3) != base


def test_a_failed_search_is_not_stored_and_the_run_resumes(tmp_path):
    class Failing(FakeRetriever):
        def search(self, query, top_k=None):
            if query == "boom":
                raise RuntimeError("quota")
            return super().search(query, top_k)

    path = tmp_path / "c.jsonl"
    retriever = CachedRetriever(Failing(), RetrievalCache(path), S)
    retriever.search("ok")
    try:
        retriever.search("boom")
    except RuntimeError:
        pass
    assert len(RetrievalCache(path)) == 1


def test_the_pipeline_wraps_its_retriever_even_when_the_cache_file_is_empty(tmp_path):
    """Regression: an empty cache is falsy (it defines __len__), and the first run then searched live without recording anything."""
    from asnr_rag.pipeline import RagPipeline

    class Credential:
        def get_token(self, *scopes, **kwargs):
            raise AssertionError("no token is requested when the client is built")

    pipeline = object.__new__(RagPipeline)
    pipeline.settings, pipeline._search_endpoint, pipeline._credential, pipeline._embedder = S, "https://example.search.windows.net", Credential(), object()
    pipeline._cache = RetrievalCache(tmp_path / "c.jsonl")
    assert len(pipeline._cache) == 0 and isinstance(pipeline._new_retriever(), CachedRetriever)
    pipeline._cache = None
    assert not isinstance(pipeline._new_retriever(), CachedRetriever)  # the deployed agent searches live


def test_parallel_parts_are_counted_without_mixing_their_requests(tmp_path):
    inner = FakeRetriever()
    retriever = CachedRetriever(inner, RetrievalCache(tmp_path / "c.jsonl"), S)
    threads = [threading.Thread(target=retriever.search, args=(f"q{i % 6}",)) for i in range(24)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(inner.calls) == 6 and retriever.live_requests == 6 and retriever.semantic_requests == 6 + 18
    assert len(RetrievalCache(tmp_path / "c.jsonl")) == 6
