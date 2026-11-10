"""Evaluation dataset: schema, loading, reproducible dev/test split and consistency checks."""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from .chunking import Chunk
from .config import ROOT

QUESTIONS = ROOT / "data" / "eval" / "questions.yaml"
TYPES = ("lookup", "comparison", "no_answer")
SPLITS = ("dev", "test")
SPLIT_SEED = 2026
DEV_SIZE = 30
REFUSAL = "Je n'ai pas trouvé d'élément dans les lettres."


@dataclass(frozen=True)
class Question:
    id: str
    type: str
    question: str
    expected: tuple[tuple[str, str], ...]  # (letter_ref, item_id): minimal evidence, scored by recall
    reference_answer: str
    split: str = ""  # "dev" (tune on it) | "test" (frozen, README figures only)
    notes: str = ""


def load_questions(path: Path = QUESTIONS) -> list[Question]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["questions"]
    return [
        Question(
            id=q["id"],
            type=q["type"],
            question=q["question"].strip(),
            expected=tuple((e["letter_ref"], str(e["item_id"])) for e in q.get("expected") or []),
            reference_answer=q["reference_answer"].strip(),
            split=q.get("split", ""),
            notes=q.get("notes", ""),
        )
        for q in raw
    ]


def related_groups(questions: list[Question]) -> list[list[Question]]:
    """Questions that share an expected (letter, demande) form a group: they must share a split (no leakage)."""
    parent = {q.id: q.id for q in questions}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner: dict[tuple[str, str], str] = {}
    for q in questions:
        for e in q.expected:
            if e in owner:
                parent[find(q.id)] = find(owner[e])
            else:
                owner[e] = q.id
    groups: dict[str, list[Question]] = {}
    for q in questions:
        groups.setdefault(find(q.id), []).append(q)
    return list(groups.values())


def _key(group: list[Question], seed: int) -> str:
    return hashlib.sha256(f"{seed}:{','.join(sorted(q.id for q in group))}".encode()).hexdigest()


def assign_splits(questions: list[Question], dev_size: int = DEV_SIZE, seed: int = SPLIT_SEED) -> dict[str, str]:
    """Stratified by type; hash-based splits are reproducible across Python versions and keep related questions together."""
    total = Counter(q.type for q in questions)
    target = {"dev": {t: round(n * dev_size / len(questions)) for t, n in total.items()}}
    target["test"] = {t: total[t] - target["dev"][t] for t in total}
    count = {s: Counter() for s in SPLITS}

    out: dict[str, str] = {}
    groups = sorted(related_groups(questions), key=lambda g: (-len(g), _key(g, seed)))
    for g in groups:
        added = Counter(q.type for q in g)
        cost = {s: sum(max(0, count[s][t] + n - target[s][t]) for t, n in added.items()) for s in SPLITS}
        best = [s for s in SPLITS if cost[s] == min(cost.values())]
        split = best[int(_key(g, seed), 16) % len(best)]
        count[split].update(added)
        out.update({q.id: split for q in g})
    return out


def check(questions: list[Question], chunks: list[Chunk] | None = None) -> list[str]:
    """Return the list of problems (empty when the dataset is consistent)."""
    problems: list[str] = []
    problems += [f"duplicate id {i}" for i, n in Counter(q.id for q in questions).items() if n > 1]
    problems += [f"duplicate question: {t[:60]}" for t, n in Counter(q.question for q in questions).items() if n > 1]
    known = {(c.letter_ref, c.item_id) for c in chunks} if chunks is not None else None

    for q in questions:
        if q.type not in TYPES:
            problems.append(f"{q.id}: unknown type {q.type}")
        if q.split not in SPLITS:
            problems.append(f"{q.id}: split must be dev or test")
        if q.type == "no_answer":
            if q.expected:
                problems.append(f"{q.id}: no_answer must not have expected references")
            if q.reference_answer != REFUSAL:
                problems.append(f"{q.id}: no_answer reference must be the refusal sentence")
            continue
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

    for g in related_groups(questions):
        if len({q.split for q in g}) > 1:
            problems.append(f"related questions split across dev and test: {sorted(q.id for q in g)}")
    return problems
