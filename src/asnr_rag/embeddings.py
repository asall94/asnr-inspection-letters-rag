"""Embeddings through the Foundry OpenAI endpoint, authenticated with Entra ID (no API key)."""
from __future__ import annotations

from tenacity import retry, stop_after_attempt, wait_exponential

from .llm import make_client

API_VERSION = "2024-10-21"
BATCH_SIZE = 16


class Embedder:
    def __init__(self, endpoint: str, deployment: str, dimensions: int, credential) -> None:
        self._client = make_client(endpoint, API_VERSION, credential)
        self._deployment, self._dimensions = deployment, dimensions
        self.tokens_used = 0

    @retry(stop=stop_after_attempt(5), wait=wait_exponential(min=2, max=30))
    def _embed_batch(self, texts: list[str]) -> tuple[list[list[float]], int]:
        resp = self._client.embeddings.create(
            model=self._deployment, input=texts, dimensions=self._dimensions
        )
        return [d.embedding for d in resp.data], resp.usage.total_tokens

    def embed_counted(self, texts: list[str]) -> tuple[list[list[float]], int]:
        """Vectors and the tokens this call consumed (exact under concurrent calls, unlike a before/after difference)."""
        out: list[list[float]] = []
        tokens = 0
        for i in range(0, len(texts), BATCH_SIZE):
            vectors, used = self._embed_batch(texts[i : i + BATCH_SIZE])
            out.extend(vectors)
            tokens += used
        self.tokens_used += tokens
        return out, tokens

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.embed_counted(texts)[0]
