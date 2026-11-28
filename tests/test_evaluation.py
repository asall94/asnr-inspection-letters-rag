"""Metric functions of the evaluation harness (pure code, no Azure call)."""
from __future__ import annotations

import dataclasses

import pytest

from asnr_rag.config import load_settings
from asnr_rag.crag import Answer, Citation
from asnr_rag.eval_dataset import Question
from asnr_rag.evaluation import (
    QuestionResult,
    bootstrap_ci,
    calibration,
    citation_scores,
    cost_usd,
    evaluate_question,
    labelled_items,
    matches,
    retrieval_scores,
    summarize,
)
from asnr_rag.retrieval import Hit


def hit(letter="L1", item="II.1", item_type="demande", content="texte", score=1.0) -> Hit:
    return Hit("c", letter, item, item_type, "II", "site", "titre", "01/01/2026", 1, content, score)


def test_fixed_chunks_match_on_the_labels_written_in_their_text():
    fixed = hit(item="", item_type="fixed", content="... Demande II.1 : Préciser. Observation III.2 : autre.")
    assert matches(fixed, ("L1", "II.1")) and matches(fixed, ("L1", "III.2"))
    assert not matches(fixed, ("L1", "II.3")) and not matches(fixed, ("L2", "II.1"))
    synthese = hit(item="", item_type="synthese", content="la synthèse cite la Demande II.1 : x")
    assert not matches(synthese, ("L1", "II.1"))  # only numbered chunks and fixed chunks count


def test_labelled_items_ignores_labels_quoted_mid_sentence():
    assert labelled_items("Demande II.1 : a. Voir la demande II.2 : b.") == {"II.1"}


def test_retrieval_scores_rank_recall_and_letter_level():
    hits = [hit("L2", "II.1"), hit("L1", "II.3"), hit("L1", "II.1")]
    s = retrieval_scores(hits, (("L1", "II.1"), ("L1", "II.9")), k=8)
    assert s == {"hit": True, "rr": 1 / 3, "recall": 0.5, "letter_hit": True, "letter_rr": 0.5}
    cut = retrieval_scores(hits, (("L1", "II.1"),), k=2)  # the expected chunk is below the cut-off
    assert cut["hit"] is False and cut["rr"] == 0.0 and cut["letter_hit"] is True
    assert retrieval_scores([], (("L1", "II.1"),), k=8)["letter_hit"] is False


@pytest.mark.parametrize(("k", "rank"), [(8, 8), (8, 9), (3, 4)])
def test_decomposed_comparison_metrics_use_top_k_and_keep_the_full_ranking(k, rank):
    hits = [hit(f"L{i}") for i in range(1, 13)]
    expected = (f"L{rank}", "II.1")
    question = Question("C1", "comparison", "Compare the letters.", (expected,), "reference")

    class Pipeline:
        settings = dataclasses.replace(load_settings(), top_k=k)
        semantic_requests = 0

        def ask(self, text: str) -> Answer:
            return Answer(
                question=text, text="answer", citations=[Citation(*expected)], refused=False,
                refusal_reason="", query_used=text, rewrote=False, hits=hits, retrieved=hits,
                parts=["first letter", "second letter", "third letter"],
            )

    result = evaluate_question(question, Pipeline(), generate=True)
    found = rank <= k
    assert result.error == ""
    assert result.hit is found and result.letter_hit is found
    assert result.rr == result.letter_rr == (1 / rank if found else 0.0)
    assert result.recall == float(found)
    assert result.retrieved == [f"L{i} II.1" for i in range(1, 13)]
    assert result.cite_recall == 1.0


def test_citation_scores():
    cited = [Citation("L1", "II.1"), Citation("L1", "II.2")]
    assert citation_scores(cited, (("L1", "II.1"), ("L2", "II.1"))) == (0.5, 0.5)
    assert citation_scores([], (("L1", "II.1"),)) == (0.0, 0.0)


def test_cost_uses_the_prices_of_settings():
    s = dataclasses.replace(load_settings(), generator_model="gpt-6-luna", embedding_model="text-embedding-3-small")
    expected = (1_000_000 * 0.10 + 1_000_000 * 0.50 + 1_000_000 * 0.02) / 1e6
    assert abs(cost_usd(1_000_000, 1_000_000, 1_000_000, s) - expected) < 1e-9


def test_bootstrap_is_reproducible_and_brackets_the_mean():
    values = [1.0] * 8 + [0.0] * 2
    lo, hi = bootstrap_ci(values)
    assert (lo, hi) == bootstrap_ci(values) and lo <= 0.8 <= hi


def test_summary_by_type_and_refusal_metrics():
    results = [
        QuestionResult("L1", "lookup", hit=True, rr=1.0, recall=1.0, letter_hit=True, letter_rr=1.0, refused=False,
                       cite_recall=1.0, cite_precision=1.0, seconds=2.0, top_score=2.8),
        QuestionResult("L2", "lookup", hit=False, rr=0.0, recall=0.0, letter_hit=True, letter_rr=0.5, refused=True,
                       cite_recall=0.0, cite_precision=0.0, seconds=4.0, top_score=1.9),
        QuestionResult("N1", "no_answer", refused=True, seconds=0.5, top_score=1.2),
        QuestionResult("N2", "no_answer", refused=False, seconds=3.0, top_score=2.0),
        QuestionResult("E", "lookup", error="boom"),
    ]
    summary = summarize(results)
    assert summary["lookup"]["hit"] == 0.5 and summary["lookup"]["false_refusal"] == 0.5
    assert summary["lookup"]["errors"] == 1 and summary["all"]["n"] == 5
    assert summary["no_answer"]["refusal_justified"] == 0.5
    cal = calibration(results)
    assert cal["answerable_min"] == 1.9 and cal["no_answer_max"] == 2.0


def test_retrieval_only_variants_report_no_refusal_metrics():
    r = QuestionResult("L1", "lookup", hit=True, rr=1.0, recall=1.0, letter_hit=True, letter_rr=1.0)
    m = summarize([r])["lookup"]
    assert "false_refusal" not in m and "refusal_justified" not in m
