"""Wires settings, Azure clients and the CRAG loop together."""
from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path

from azure.identity import DefaultAzureCredential

from .config import Settings, env, load_settings
from .crag import Answer, answer_question
from .embeddings import Embedder
from .llm import Chat
from .retrieval import RetrievalResult, Retriever
from .retrieval_cache import CachedRetriever, RetrievalCache


class RagPipeline:
    def __init__(self, settings: Settings | None = None, cache_path: Path | None = None) -> None:
        """cache_path: evaluation only, replays searches already made (see retrieval_cache); the deployed agent always searches live."""
        self.settings = settings or load_settings()
        self._credential = DefaultAzureCredential()  # Azure CLI credentials for development; managed identity when hosted
        self._search_endpoint = env("AZURE_SEARCH_ENDPOINT")
        openai_endpoint = env("FOUNDRY_OPENAI_ENDPOINT")
        self._embedder = Embedder(openai_endpoint, self.settings.embedding_model, self.settings.embedding_dimensions, self._credential)
        self._chat = Chat(openai_endpoint, self._credential)
        self._cache = RetrievalCache(cache_path) if cache_path else None
        self._retriever = self._new_retriever()

    def _new_retriever(self) -> Retriever | CachedRetriever:
        retriever = Retriever(self.settings, self._search_endpoint, self._credential, self._embedder)
        return CachedRetriever(retriever, self._cache, self.settings) if self._cache is not None else retriever  # an empty cache is falsy

    def with_settings(self, **overrides) -> "RagPipeline":
        """Same Azure clients and credential, other behaviour switches (used to compare variants)."""
        other = copy.copy(self)
        other.settings = replace(self.settings, **overrides)
        other._retriever = other._new_retriever()
        return other

    @property
    def semantic_requests(self) -> int:
        return self._retriever.semantic_requests

    @property
    def live_semantic_requests(self) -> int:
        """Requests actually sent to the semantic ranker (lower than semantic_requests when searches are replayed from the cache)."""
        return getattr(self._retriever, "live_requests", self._retriever.semantic_requests)

    @property
    def chat(self) -> Chat:
        return self._chat

    def warm_up(self) -> None:
        """Pay the one-off authentication cost (about 5 s per service on a laptop) before any timed question."""
        self._retriever.warm_up()
        self._embedder.embed(["warm-up"])
        self._chat.complete(self.settings.generator_model, "Réponds en JSON.", '{"ok": true}', effort="low", max_tokens=100)

    def retrieve(self, question: str) -> RetrievalResult:
        return self._retriever.search(question)

    def ask(self, question: str) -> Answer:
        return answer_question(question, self._retriever, self._chat, self.settings)
