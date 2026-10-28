"""Chat completions through the Foundry OpenAI endpoint, authenticated with Entra ID (no API key)."""
from __future__ import annotations

import time
from dataclasses import dataclass

from azure.identity import get_bearer_token_provider
from openai import AzureOpenAI, BadRequestError

CHAT_API_VERSION = "2025-04-01-preview"
_SCOPE = "https://cognitiveservices.azure.com/.default"


class ContentFiltered(Exception):
    """The model guardrail of Foundry (content safety, Prompt Shields) blocked the prompt."""


def make_client(endpoint: str, api_version: str, credential) -> AzureOpenAI:
    token = get_bearer_token_provider(credential, _SCOPE)
    # Bounded latency: one slow call (observed once at 135 s) is cut at 45 s and retried twice.
    return AzureOpenAI(azure_endpoint=endpoint, api_version=api_version, azure_ad_token_provider=token,
                       timeout=45.0, max_retries=2)


@dataclass(frozen=True)
class LlmResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    seconds: float


class Chat:
    def __init__(self, endpoint: str, credential) -> None:
        self._client = make_client(endpoint, CHAT_API_VERSION, credential)

    def complete(self, model: str, system: str, user: str, *, effort: str, max_tokens: int = 2000) -> LlmResult:
        """JSON-mode completion. gpt-6 models reject `temperature`; `reasoning_effort` is the latency lever."""
        start = time.perf_counter()
        try:
            resp = self._client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_object"},
                max_completion_tokens=max_tokens,
                extra_body={"reasoning_effort": effort},
            )
        except BadRequestError as exc:
            if exc.code == "content_filter":
                raise ContentFiltered(str(exc)) from exc
            raise
        return LlmResult(
            text=resp.choices[0].message.content or "",
            prompt_tokens=resp.usage.prompt_tokens,
            completion_tokens=resp.usage.completion_tokens,
            seconds=time.perf_counter() - start,
        )
