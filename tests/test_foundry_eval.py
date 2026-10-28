"""Foundry cloud evaluation: dataset items, evaluator definitions and result summary (pure code, no Azure call)."""
from __future__ import annotations

import json

import pytest

from asnr_rag.eval_dataset import Question
from asnr_rag.foundry_eval import ITEM_SCHEMA, build_items, evaluator_criteria, summarize_items


def question(qid: str) -> Question:
    return Question(qid, "lookup", f"question {qid} ?", (("L1", "II.1"),), f"référence {qid} [L1, II.1]")


def result(qid: str, **kw) -> dict:
    return {"id": qid, "error": "", "refused": False, "answer": f"réponse {qid}", "context": f"extraits {qid}", **kw}


def test_items_keep_answers_with_context_and_skip_refusals_and_errors(tmp_path):
    run = tmp_path / "run.json"
    run.write_text(json.dumps({"results": [
        result("A"), result("B", refused=True), result("C", error="boom"), result("D", context=""),
    ]}), encoding="utf-8")
    items = build_items(run, [question(x) for x in "ABCD"])
    assert items == [{"id": "A", "query": "question A ?", "response": "réponse A", "context": "extraits A",
                      "ground_truth": "référence A [L1, II.1]"}]
    assert set(items[0]) == set(ITEM_SCHEMA["properties"])


def test_criteria_map_each_evaluator_to_dataset_fields_with_the_judge_deployment():
    by_name = {c["name"]: c for c in evaluator_criteria("gpt-6-sol")}
    assert set(by_name) == {"groundedness", "relevance", "response_completeness"}
    assert by_name["groundedness"]["evaluator_name"] == "builtin.groundedness"
    assert by_name["groundedness"]["data_mapping"] == {"query": "{{item.query}}", "response": "{{item.response}}", "context": "{{item.context}}"}
    assert by_name["response_completeness"]["data_mapping"] == {"ground_truth": "{{item.ground_truth}}", "response": "{{item.response}}"}
    assert all(c["initialization_parameters"] == {"deployment_name": "gpt-6-sol"} for c in by_name.values())


def test_summary_averages_scores_and_counts_passes():
    out = summarize_items([
        {"datasource_item": {"id": "B"}, "results": [{"name": "groundedness", "score": 5.0, "passed": True}, {"name": "relevance", "score": 3.0, "passed": True}]},
        {"datasource_item": {"id": "A"}, "results": [{"name": "groundedness", "score": 3.0, "passed": True}, {"name": "relevance", "score": None, "passed": None}]},
    ])
    assert out["criteria"]["groundedness"] == {"n": 2, "passed": 2, "mean_score": 4.0}
    assert out["criteria"]["relevance"] == {"n": 1, "passed": 1, "mean_score": 3.0}
    assert [r["id"] for r in out["items"]] == ["A", "B"] and out["items"][1] == {"id": "B", "groundedness": 5.0, "relevance": 3.0}
