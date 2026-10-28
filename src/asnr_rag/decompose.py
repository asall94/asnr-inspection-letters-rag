"""Query decomposition for comparison questions: a cheap lexical trigger, then one LLM call that splits the question.

Each part concerns one letter, supplier or period; the pipeline retrieves per part so that every compared element
is represented in the context sent to the generator.
"""
from __future__ import annotations

import re
import unicodedata

from .retrieval import parse_references

MIN_PARTS = 2

_CUES = re.compile(
    r"\b(compar\w*|differ\w*|similitude\w*|rapproch\w*|contraste\w*|versus|vs|respectivement|contrairement)\b"
    r"|\bpar rapport (?:a|aux?)\b|\bmet(?:s|tre)? en (?:regard|parallele)\b"
)


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def looks_like_comparison(question: str) -> bool:
    """Comparison wording, or at least two letter references in the question."""
    return bool(_CUES.search(_plain(question))) or len(parse_references(question)[0]) >= 2


def parse_parts(data: dict, max_parts: int) -> list[str]:
    """Sub-questions from the model verdict; fewer than two means the question is not decomposed."""
    raw = data.get("sous_questions")
    if not isinstance(raw, list):
        return []
    parts: list[str] = []
    for item in raw:
        text = str(item).strip()
        if text and text.casefold() not in {p.casefold() for p in parts}:
            parts.append(text)
    return parts[:max_parts] if len(parts) >= MIN_PARTS else []
