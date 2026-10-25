"""Wires settings, Azure clients and the CRAG loop together."""
from __future__ import annotations

from azure.identity import DefaultAzureCredential

from .config import Settings, env, load_settings
from .crag import Answer, answer_question
from .embeddings import Embedder
from .llm import Chat
from .retrieval import Retriever


class RagPipeline:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        credential = DefaultAzureCredential()  # az login locally, managed identity on Azure
        openai_endpoint = env("FOUNDRY_OPENAI_ENDPOINT")
        self._embedder = Embedder(openai_endpoint, self.settings.embedding_model, self.settings.embedding_dimensions, credential)
        self._retriever = Retriever(self.settings, env("AZURE_SEARCH_ENDPOINT"), credential, self._embedder)
        self._chat = Chat(openai_endpoint, credential)

    def warm_up(self) -> None:
        """Pay the one-off authentication cost (about 5 s per service on a laptop) before any timed question."""
        self._retriever.warm_up()
        self._embedder.embed(["warm-up"])
        self._chat.complete(self.settings.generator_model, "Réponds en JSON.", '{"ok": true}', effort="low", max_tokens=100)

    def ask(self, question: str) -> Answer:
        return answer_question(question, self._retriever, self._chat, self.settings)
