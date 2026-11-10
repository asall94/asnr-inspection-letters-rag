"""Foundry cloud evaluation: saved runs -> dataset items and built-in evaluators (Groundedness, Relevance, Response Completeness).

Foundry executes the evaluators in the cloud with one of our model deployments as judge; results appear in the Evaluation
tab of the project. Only the data (question, answer, extracts, reference answer) from saved evaluation runs is sent to Foundry.
"""
from __future__ import annotations

import json
from pathlib import Path

from .eval_dataset import Question

ITEM_SCHEMA = {
    "type": "object",
    "properties": {name: {"type": "string"} for name in ("id", "query", "response", "context", "ground_truth")},
    "required": ["id", "query", "response", "context", "ground_truth"],
}


def build_items(run_path: Path, questions: list[Question]) -> list[dict[str, str]]:
    """One item per answer that cites extracts: refusals have no context to be grounded in and are scored by the code metrics."""
    by_id = {q.id: q for q in questions}
    payload = json.loads(run_path.read_text(encoding="utf-8"))
    items = []
    for r in payload["results"]:
        if r["error"] or r["refused"] or not r["context"]:
            continue
        q = by_id[r["id"]]
        items.append({"id": q.id, "query": q.question, "response": r["answer"], "context": r["context"], "ground_truth": q.reference_answer})
    return items


def summarize_items(output_items: list[dict]) -> dict:
    """Mean score (1-5) and pass count per evaluator, plus the score of every item (ids come from our dataset)."""
    criteria: dict[str, dict] = {}
    per_item = []
    for item in output_items:
        row = {"id": item["datasource_item"]["id"]}
        for r in item["results"]:
            if r.get("score") is None:
                continue
            row[r["name"]] = r["score"]
            m = criteria.setdefault(r["name"], {"n": 0, "passed": 0, "_sum": 0.0})
            m["n"] += 1
            m["passed"] += bool(r.get("passed"))
            m["_sum"] += float(r["score"])
        per_item.append(row)
    for m in criteria.values():
        m["mean_score"] = m.pop("_sum") / m["n"]
    return {"criteria": criteria, "items": sorted(per_item, key=lambda r: r["id"])}


def evaluator_criteria(judge_deployment: str) -> list[dict]:
    def criterion(name: str, evaluator: str, mapping: dict[str, str]) -> dict:
        return {
            "type": "azure_ai_evaluator",
            "name": name,
            "evaluator_name": f"builtin.{evaluator}",
            "initialization_parameters": {"deployment_name": judge_deployment},
            "data_mapping": {key: f"{{{{item.{field}}}}}" for key, field in mapping.items()},
        }

    return [
        criterion("groundedness", "groundedness", {"query": "query", "response": "response", "context": "context"}),
        criterion("relevance", "relevance", {"query": "query", "response": "response"}),
        criterion("response_completeness", "response_completeness", {"ground_truth": "ground_truth", "response": "response"}),
    ]
