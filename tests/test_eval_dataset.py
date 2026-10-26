"""Consistency of the evaluation dataset. The chunk check is skipped when the PDFs are not downloaded."""
from __future__ import annotations

from collections import Counter

import pytest

from asnr_rag.corpus import corpus_available, load_chunks
from asnr_rag.eval_dataset import Question, check, load_questions


def test_dataset_shape():
    qs = load_questions()
    assert Counter(q.type for q in qs) == {"lookup": 30, "comparison": 18, "no_answer": 12}
    assert check(qs) == []


def test_check_reports_problems():
    q = Question("X", "lookup", "", "q", (("A", "II.1"), ("B", "II.1")), "réponse", "draft")
    problems = check([q, q])
    assert any("duplicate id" in p for p in problems)
    assert any("exactly one" in p for p in problems)
    assert any("not cited" in p for p in problems)
    bad = Question("Y", "no_answer", "", "q2", (("A", "II.1"),), "autre", "draft")
    assert len(check([bad])) == 2


@pytest.mark.skipif(not corpus_available(), reason="corpus not downloaded")
def test_every_expected_reference_exists_in_the_chunks():
    chunks, _ = load_chunks("request")
    assert check(load_questions(), chunks) == []
