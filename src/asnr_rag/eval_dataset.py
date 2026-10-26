"""Evaluation dataset: schema, loading and consistency checks against the indexed chunks."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from .chunking import Chunk
from .config import ROOT

QUESTIONS = ROOT / "data" / "eval" / "questions.yaml"
TYPES = ("lookup", "comparison", "no_answer")
STATUSES = ("draft", "validated")
REFUSAL = "Je n'ai pas trouvé d'élément dans les lettres."


@dataclass(frozen=True)
class Question:
    id: str
    type: str
    subtype: str
    question: str
    expected: tuple[tuple[str, str], ...]  # (letter_ref, item_id)
    reference_answer: str
    status: str
    split: str = ""  # "dev" | "test", assigned after validation
    notes: str = ""


def load_questions(path: Path = QUESTIONS) -> list[Question]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["questions"]
    return [
        Question(
            id=q["id"],
            type=q["type"],
            subtype=q.get("subtype", ""),
            question=q["question"].strip(),
            expected=tuple((e["letter_ref"], str(e["item_id"])) for e in q.get("expected") or []),
            reference_answer=q["reference_answer"].strip(),
            status=q["status"],
            split=q.get("split", ""),
            notes=q.get("notes", ""),
        )
        for q in raw
    ]


def check(questions: list[Question], chunks: list[Chunk] | None = None) -> list[str]:
    """Return the list of problems (empty when the dataset is consistent)."""
    problems: list[str] = []
    ids = Counter(q.id for q in questions)
    problems += [f"duplicate id {i}" for i, n in ids.items() if n > 1]
    texts = Counter(q.question for q in questions)
    problems += [f"duplicate question: {t[:60]}" for t, n in texts.items() if n > 1]
    known = {(c.letter_ref, c.item_id) for c in chunks} if chunks is not None else None

    for q in questions:
        if q.type not in TYPES:
            problems.append(f"{q.id}: unknown type {q.type}")
        if q.status not in STATUSES:
            problems.append(f"{q.id}: unknown status {q.status}")
        if q.split not in ("", "dev", "test"):
            problems.append(f"{q.id}: unknown split {q.split}")
        if q.type == "no_answer":
            if q.expected:
                problems.append(f"{q.id}: no_answer must not have expected references")
            if q.reference_answer != REFUSAL:
                problems.append(f"{q.id}: no_answer reference must be the refusal sentence")
        else:
            if not q.expected:
                problems.append(f"{q.id}: expected references missing")
            if q.type == "lookup" and len(q.expected) != 1:
                problems.append(f"{q.id}: a lookup has exactly one expected reference")
            if q.type == "comparison" and len(set(q.expected)) < 2:
                problems.append(f"{q.id}: a comparison needs at least two expected references")
            for ref, item in q.expected:
                if f"[{ref}, {item}]" not in q.reference_answer:
                    problems.append(f"{q.id}: [{ref}, {item}] is not cited in the reference answer")
                if known is not None and (ref, item) not in known:
                    problems.append(f"{q.id}: ({ref}, {item}) does not exist in the indexed chunks")
    return problems
