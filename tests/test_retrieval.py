"""Retrieval helpers: exact references in the question become filters; per-letter cap keeps coverage."""
from __future__ import annotations

import pytest

from asnr_rag.retrieval import Hit, build_filter, cap_per_letter, parse_references


def hit(letter: str, item: str = "II.1", score: float = 1.0) -> Hit:
    return Hit("c", letter, item, "demande", "II", "site", "titre", "01/01/2026", 1, "texte", score)


@pytest.mark.parametrize(
    "question, refs, item",
    [
        ("Que demande l'ASNR dans la demande II.1 de la lettre INSSN-DCN-2025-0351 ?", ["INSSN-DCN-2025-0351"], "II.1"),
        ("compare insnp-dep-2025-1103 et INSSN DEP 2025 0934", ["INSNP-DEP-2025-1103", "INSSN-DEP-2025-0934"], None),
        ("Quelles demandes concernent la surveillance des sous-traitants ?", [], None),
        ("Observation n° III.2 de CODEP-DEP-2025-069657", ["CODEP-DEP-2025-069657"], "III.2"),
    ],
)
def test_parse_references(question, refs, item):
    assert parse_references(question) == (refs, item)


def test_build_filter():
    assert build_filter([], "II.1") is None
    assert build_filter(["A-B-1-2"], None) == "search.in(letter_ref, 'A-B-1-2', ',')"
    assert build_filter(["X", "Y"], "II.1") == "search.in(letter_ref, 'X,Y', ',')"  # item only with a single letter
    assert build_filter(["X"], "II.1").endswith("and item_id eq 'II.1'")


def test_cap_per_letter_spreads_the_context_over_letters():
    hits = [hit("A"), hit("A"), hit("A"), hit("B"), hit("A"), hit("C")]
    kept = cap_per_letter(hits, top_k=5, max_per_letter=2)
    assert [h.letter_ref for h in kept] == ["A", "A", "B", "C"]
    assert len(cap_per_letter(hits, top_k=2, max_per_letter=9)) == 2
