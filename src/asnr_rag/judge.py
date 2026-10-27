"""LLM judge (a model other than the generator): claim-level faithfulness to the sources and answer correctness.

Verdicts are claim lists, so every score can be audited in the run files. Deterministic metrics stay primary.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .config import Settings
from .llm import Chat
from .prompts import CORRECTNESS_SYSTEM, FAITHFULNESS_SYSTEM

JUDGE_WORKERS = 4
JUDGE_MAX_TOKENS = 4000


@dataclass(frozen=True)
class Faithfulness:
    score: float | None  # supported claims / claims; None when the verdict is unusable
    unsupported: tuple[str, ...]
    tokens: tuple[int, int]


@dataclass(frozen=True)
class Correctness:
    coverage: float | None  # reference facts present in the answer / reference facts
    contradicted: bool
    missing: tuple[str, ...]
    tokens: tuple[int, int]


def check_independent(s: Settings) -> None:
    if s.judge_model in (s.generator_model, s.grader_model):
        raise ValueError(f"The judge ({s.judge_model}) must be another model than the generator and the grader.")


def _verdict(chat: Chat, s: Settings, system: str, user: str, key: str) -> tuple[list[dict], tuple[int, int]]:
    """One JSON verdict, retried once when the model returns invalid JSON."""
    tokens = [0, 0]
    for _ in (1, 2):
        r = chat.complete(s.judge_model, system, user, effort=s.reasoning_effort["judge"], max_tokens=JUDGE_MAX_TOKENS)
        tokens[0] += r.prompt_tokens
        tokens[1] += r.completion_tokens
        try:
            items = json.loads(r.text).get(key)
        except (json.JSONDecodeError, AttributeError):
            continue
        if isinstance(items, list) and items and all(isinstance(i, dict) for i in items):
            return items, (tokens[0], tokens[1])
    return [], (tokens[0], tokens[1])


def judge_faithfulness(answer: str, context: str, chat: Chat, s: Settings) -> Faithfulness:
    check_independent(s)
    claims, tokens = _verdict(chat, s, FAITHFULNESS_SYSTEM, f"Extraits :\n{context}\n\nRéponse :\n{answer}", "affirmations")
    if not claims:
        return Faithfulness(None, (), tokens)
    unsupported = tuple(str(c.get("texte", "")) for c in claims if c.get("soutenue") is not True)
    return Faithfulness(1 - len(unsupported) / len(claims), unsupported, tokens)


def judge_correctness(question: str, reference: str, answer: str, chat: Chat, s: Settings) -> Correctness:
    check_independent(s)
    user = f"Question : {question}\n\nRéponse de référence :\n{reference}\n\nRéponse à évaluer :\n{answer}"
    facts, tokens = _verdict(chat, s, CORRECTNESS_SYSTEM, user, "faits")
    if not facts:
        return Correctness(None, False, (), tokens)
    status = [str(f.get("statut", "")).lower() for f in facts]
    missing = tuple(str(f.get("fait", "")) for f, st in zip(facts, status) if st != "present")
    return Correctness(status.count("present") / len(facts), "contredit" in status, missing, tokens)


def map_parallel(fn, items: list) -> list:
    with ThreadPoolExecutor(JUDGE_WORKERS) as pool:
        return list(pool.map(fn, items))
