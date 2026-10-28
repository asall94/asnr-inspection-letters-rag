"""Send a saved evaluation run to Foundry cloud evaluation (built-in evaluators run in Foundry, judge = our gpt-6-sol deployment).

Usage:
    python scripts/foundry_eval.py --split dev  --variant crag_decomp
    python scripts/foundry_eval.py --split test --variant crag_decomp
Results: Evaluation tab of the Foundry project; the report URL is printed.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from azure.ai.projects import AIProjectClient  # noqa: E402
from azure.identity import DefaultAzureCredential  # noqa: E402

from asnr_rag.config import env, load_settings  # noqa: E402
from asnr_rag.eval_dataset import load_questions  # noqa: E402
from asnr_rag.evaluation import RUNS, _git_head  # noqa: E402
from asnr_rag.foundry_eval import ITEM_SCHEMA, build_items, evaluator_criteria, summarize_items  # noqa: E402

POLL_SECONDS = 10
TIMEOUT_SECONDS = 1800


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--variant", default="crag_decomp")
    args = ap.parse_args()

    settings = load_settings()
    path = RUNS / f"{args.split}-{args.variant}.json"
    items = build_items(path, load_questions())
    print(f"{len(items)} answers from {path.name} | judge deployment: {settings.judge_model}")

    project = AIProjectClient(endpoint=env("FOUNDRY_PROJECT_ENDPOINT"), credential=DefaultAzureCredential())
    client = project.get_openai_client()
    evaluation = client.evals.create(
        name=f"asnr-rag-{args.split}-{args.variant}",
        data_source_config={"type": "custom", "item_schema": ITEM_SCHEMA},
        testing_criteria=evaluator_criteria(settings.judge_model),
    )
    run = client.evals.runs.create(
        eval_id=evaluation.id,
        name=f"{args.variant}@{_git_head()}",
        data_source={"type": "jsonl", "source": {"type": "file_content", "content": [{"item": item} for item in items]}},
    )
    deadline = time.time() + TIMEOUT_SECONDS
    while run.status not in ("completed", "failed", "canceled") and time.time() < deadline:
        time.sleep(POLL_SECONDS)
        run = client.evals.runs.retrieve(run_id=run.id, eval_id=evaluation.id)
        print(f"  status: {run.status}")
    if run.status != "completed":
        sys.exit(f"Evaluation run ended in {run.status}: {getattr(run, 'error', '')}")
    output_items = list(client.evals.runs.output_items.list(run_id=run.id, eval_id=evaluation.id))
    summary = summarize_items([item.to_dict() for item in output_items])
    for name, m in summary["criteria"].items():
        print(f"  {name:<22} mean {m['mean_score']:.2f}/5 | passed {m['passed']}/{m['n']}")
    out = RUNS / f"foundry-{args.split}-{args.variant}.json"
    out.write_text(json.dumps({
        "split": args.split, "variant": args.variant, "commit": _git_head(), "judge": settings.judge_model,
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "evaluation_id": evaluation.id, "run_id": run.id,
        **summary,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved:", out.name)
    print("report:", run.report_url)  # not saved: the URL embeds the subscription identifier


if __name__ == "__main__":
    main()
