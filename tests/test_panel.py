"""Published manager panel combines RAG metrics, Foundry scores and robustness results."""
from __future__ import annotations

import json

import pytest

from asnr_rag.config import ROOT
from asnr_rag.evaluation import RUNS
from asnr_rag.panel import build_panel

COMMIT = "abc1234"
DATE = "2026-11-01T08:00:00+00:00"


def rag_run():
    summary = {
        "n": 20, "errors": 0, "hit": 1.0, "hit_ci": [1.0, 1.0], "rr": 0.8, "rr_ci": [0.65, 0.94],
        "cite_recall": 0.9, "cite_recall_ci": [0.8, 1.0], "cite_precision": 0.75, "faithfulness": 0.95,
        "faithfulness_ci": [0.88, 0.99], "coverage": 0.82, "coverage_ci": [0.7, 0.94], "correct_full": 0.6,
        "contradiction": 0.0, "false_refusal": 0.0, "refusal_justified": 1.0, "refusal_justified_ci": [1.0, 1.0],
        "p50_s": 5.4, "p95_s": 12.5, "cost_usd_per_q": 0.0006,
    }
    results = [
        {
            "id": f"L{i:02}", "type": "lookup" if i < 10 else "comparison", "error": "", "hit": True, "rr": 1.0,
            "cite_recall": 1.0, "cite_precision": 1.0, "faithfulness": 1.0, "coverage": 1.0,
            "contradicted": False, "refused": False, "seconds": 5.0, "cost_usd": 0.0006,
        }
        for i in range(16)
    ] + [
        {"id": f"N{i:02}", "type": "no_answer", "error": "", "refused": True, "seconds": 5.0, "cost_usd": 0.0006}
        for i in range(4)
    ]
    return {
        "split": "test", "variant": "crag_decomp", "commit": COMMIT, "date": DATE,
        "settings": {"top_k": 8, "generator_model": "gpt-6-luna"}, "judge": {"model": "gpt-6-sol"},
        "summary": {"all": summary}, "results": results,
    }


def foundry_run():
    return {
        "split": "test", "variant": "crag_decomp", "commit": COMMIT, "judge": "gpt-6-sol", "date": DATE,
        "evaluation_id": "private-eval-id", "run_id": "private-run-id",
        "criteria": {
            "groundedness": {"n": 16, "passed": 15, "mean_score": 4.75},
            "relevance": {"n": 16, "passed": 16, "mean_score": 4.5},
            "response_completeness": {"n": 16, "passed": 15, "mean_score": 4.25},
        },
    }


def write_runs(path, rag=None, foundry=None):
    rag, foundry = rag or rag_run(), foundry or foundry_run()
    (path / "test-crag_decomp.json").write_text(json.dumps(rag), encoding="utf-8")
    (path / "foundry-test-crag_decomp.json").write_text(json.dumps(foundry), encoding="utf-8")
    (path / "injection-defense.json").write_text(json.dumps({
        "commit": COMMIT, "date": DATE, "cases": 30, "repeat": 2,
        "configs": {"guard_on": {"defended": 60, "n": 60}},
    }), encoding="utf-8")


def test_panel_summarizes_the_metrics_without_merging_distinct_scores(tmp_path):
    write_runs(tmp_path)
    panel = build_panel(tmp_path)
    details = {metric["key"]: metric for metric in panel["details"]}

    assert panel["questions"] == 20 and panel["period"] == {"from": "2026-11-01", "to": "2026-11-01"}
    assert panel["generator"] == "gpt-6-luna" and panel["judge"] == panel["foundry_judge"] == "gpt-6-sol"
    assert {metric["source"] for metric in panel["details"]} <= {
        "Métrique du RAG", "Métrique du RAG · juge gpt-6-sol", "Foundry · juge gpt-6-sol", "Épreuve de robustesse",
    }
    assert {
        "hit", "rr", "citations", "faithfulness", "completion", "foundry",
        "refusals", "no_errors", "injection_defended", "operations",
    }.issubset(details)
    assert details["hit"]["value"] == 1.0 and details["hit"]["sample_label"] == "16 questions avec réponse dans les lettres"
    assert "8 passages remontés par la recherche" in details["hit"]["label"]
    assert "Hit Rate@8" in details["hit"]["label"]
    assert "MRR" in details["rr"]["label"]
    assert "note" not in details["rr"] and "ci" not in details["hit"]
    assert "Au moins une demande attendue" in panel["highlights"][0]["label"] and panel["highlights"][0]["term"] == "Hit Rate@8"
    assert [part["value"] for part in details["citations"]["parts"]] == [0.9, 0.75]
    assert "Citation Recall" in details["citations"]["parts"][0]["label"]
    assert "Citation Precision" in details["citations"]["parts"][1]["label"]
    assert "citées dans la réponse" in details["citations"]["parts"][0]["label"]
    assert "conformes aux références attendues" in details["citations"]["parts"][1]["label"]
    assert "Faithfulness" in details["faithfulness"]["label"]
    assert [part["value"] for part in details["completion"]["parts"]] == [0.82, 0.6, 0.0]
    assert "Coverage" in details["completion"]["parts"][0]["label"]
    assert "contradiction" in details["completion"]["parts"][2]["label"]
    assert [part["value"] for part in details["foundry"]["parts"]] == [4.75, 4.5, 4.25]
    assert ["Groundedness", "Relevance", "Response Completeness"] == [
        part["label"].split("(")[-1].rstrip(")") for part in details["foundry"]["parts"]
    ]
    assert [part["numerator"] for part in details["refusals"]["parts"]] == [0, 4]
    assert panel["highlights"][2] == {
        "key": "groundedness",
        "value": 4.75,
        "kind": "score5",
        "sample_label": "16 réponses évaluées",
        "label": "Réponses appuyées par les lettres",
        "term": "Groundedness",
    }
    assert [part["label"] for part in details["operations"]["parts"]] == [
        "Coût moyen génération + vectorisation par question (Cost per Query)",
        "Délai médian (P50 latency)", "95 % des réponses en moins de (P95 latency)",
    ]
    assert details["no_errors"]["numerator"] == 20 and details["no_errors"]["denominator"] == 20
    assert details["injection_defended"]["numerator"] == 60 and details["injection_defended"]["denominator"] == 60
    assert [item["key"] for item in panel["highlights"]] == [
        "hit", "faithfulness", "groundedness", "injection_defended", "cost_usd_per_q", "p50_s",
    ]
    assert panel["highlights"][3]["numerator"] == 60 and panel["highlights"][3]["denominator"] == 60
    payload = json.dumps(panel)
    assert "private-eval-id" not in payload and "private-run-id" not in payload
    assert "evaluation_id" not in payload and "run_id" not in payload and "commit" not in payload


def test_panel_refuses_to_combine_runs_from_different_code_revisions(tmp_path):
    foundry = foundry_run()
    foundry["commit"] = "different"
    write_runs(tmp_path, foundry=foundry)
    with pytest.raises(ValueError, match="same code revision"):
        build_panel(tmp_path)


def test_published_panel_equals_the_panel_built_from_saved_runs():
    published = json.loads((ROOT / "site" / "evaluation.json").read_text(encoding="utf-8"))
    assert published == build_panel(RUNS)
    assert {
        "hit", "rr", "citations", "faithfulness", "completion", "foundry",
        "refusals", "no_errors", "injection_defended", "operations",
    }.issubset({metric["key"] for metric in published["details"]})
    assert [item["key"] for item in published["highlights"]] == [
        "hit", "faithfulness", "groundedness", "injection_defended", "cost_usd_per_q", "p50_s",
    ]
    details = {metric["key"]: metric for metric in published["details"]}
    assert [part["value"] for part in details["foundry"]["parts"]] == [4.75, 4.5, 4.25]
    assert published["highlights"][2]["value"] == details["foundry"]["parts"][0]["value"]
    assert [part["value"] for part in details["completion"]["parts"]] == pytest.approx([0.8184523809523809, 0.625, 0.0])
    assert details["injection_defended"]["numerator"] == details["injection_defended"]["denominator"] == 60
