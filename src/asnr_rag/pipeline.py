"""Wires settings, Azure clients and the CRAG loop together."""
from __future__ import annotations

import copy
from dataclasses import replace

from azure.identity import DefaultAzureCredential

from .config import Settings, env, load_settings
from .crag import Answer, answer_question
from .embeddings import Embedder
from .llm import Chat
from .retrieval import RetrievalResult, Retriever


class RagPipeline:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        self._credential = DefaultAzureCredential()  # az login locally, managed identity on Azure
        self._search_endpoint = env("AZURE_SEARCH_ENDPOINT")
        openai_endpoint = env("FOUNDRY_OPENAI_ENDPOINT")
        self._embedder = Embedder(openai_endpoint, self.settings.embedding_model, self.settings.embedding_dimensions, self._credential)
        self._chat = Chat(openai_endpoint, self._credential)
        self._retriever = self._new_retriever()

    def _new_retriever(self) -> Retriever:
        return Retriever(self.settings, self._search_endpoint, self._credential, self._embedder)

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
