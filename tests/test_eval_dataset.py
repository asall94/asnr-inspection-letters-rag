"""Consistency of the evaluation dataset. The chunk check is skipped when the PDFs are not downloaded."""
from __future__ import annotations

from collections import Counter

import pytest

from asnr_rag.corpus import corpus_available, load_chunks
from asnr_rag.eval_dataset import Question, assign_splits, check, load_questions


def q(id_: str, type_: str = "lookup", expected=(("A", "II.1"),), split: str = "dev") -> Question:
    cited = " ".join(f"[{r}, {i}]" for r, i in expected)
    answer = "Je n'ai pas trouvé d'élément dans les lettres." if type_ == "no_answer" else f"réponse {cited}"
    return Question(id_, type_, f"question {id_}", tuple(expected), answer, split)


def test_final_dataset_shape_and_split():
    qs = load_questions()
    assert Counter(x.type for x in qs) == {"lookup": 25, "comparison": 15, "no_answer": 10}
    assert Counter(x.split for x in qs) == {"dev": 30, "test": 20}
    assert check(qs) == []


def test_stored_split_is_the_reproducible_assignment():
    qs = load_questions()
    assert assign_splits(qs) == {x.id: x.split for x in qs}


def test_split_is_stratified_and_keeps_related_questions_together():
    qs = [q(f"L{i}", expected=(("A", f"II.{i}"),)) for i in range(10)]
    qs += [q("C0", "comparison", (("A", "II.1"), ("A", "II.2")))]  # links L1, L2 and itself
    qs += [q(f"C{i}", "comparison", (("B", f"II.{i}"), ("B", f"II.{i + 10}"))) for i in range(1, 5)]
    qs += [q(f"N{i}", "no_answer", ()) for i in range(5)]
    split = assign_splits(qs, dev_size=12)
    assert split["C0"] == split["L1"] == split["L2"]
    assert Counter(split.values()) == {"dev": 12, "test": 8}
    for type_, dev in (("lookup", 6), ("comparison", 3), ("no_answer", 3)):
        assert sum(split[x.id] == "dev" for x in qs if x.type == type_) == dev
    assert assign_splits(qs, dev_size=12) == split  # same input gives the same split


def test_check_reports_problems():
    bad = Question("X", "lookup", "q", (("A", "II.1"), ("B", "II.1")), "réponse", "dev")
    problems = check([bad, bad])
    assert any("duplicate id" in p for p in problems)
    assert any("exactly one" in p for p in problems)
    assert any("not cited" in p for p in problems)
    refusal_with_evidence = Question("Y", "no_answer", "q2", (("A", "II.1"),), "autre", "test")
    assert len(check([refusal_with_evidence])) == 2
    assert any("split" in p for p in check([q("Z", split="")]))
    assert any("related" in p for p in check([q("P", split="dev"), q("R", split="test")]))


@pytest.mark.skipif(not corpus_available(), reason="corpus not downloaded")
def test_every_expected_reference_exists_in_the_chunks():
    chunks, _ = load_chunks("request")
    assert check(load_questions(), chunks) == []
