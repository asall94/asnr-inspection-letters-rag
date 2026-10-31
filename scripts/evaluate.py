"""Evaluate pipeline variants on the dev split (the frozen test split needs --final).

Usage:
    python scripts/evaluate.py                                   # all variants, dev split
    python scripts/evaluate.py --variants crag --limit 5         # quick check, nothing saved
    python scripts/evaluate.py --variants rag,crag --judge       # + LLM judge (second model)
    python scripts/evaluate.py --variants crag,crag_decomp --type comparison --judge   # one question type
    python scripts/evaluate.py --variants rag,crag --rejudge     # replay the judge on saved answers
    python scripts/evaluate.py --variants keyword,vector --chunking fixed
    python scripts/evaluate.py --variants crag_decomp --cache     # replay searches already made: a new generator prompt costs no reranker request
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.eval_dataset import TYPES, load_questions  # noqa: E402
from asnr_rag.evaluation import (  # noqa: E402
    RUNS, Timer, calibration, format_table, judge_cost_usd, judge_results, rejudge_run, run_variant, save_run, summarize,
)
from asnr_rag.pipeline import RagPipeline  # noqa: E402
from asnr_rag.retrieval_cache import DEFAULT_PATH  # noqa: E402

HYBRID_RERANK = dict(retrieval_mode="hybrid", semantic_reranker=True)
FLAT = dict(decompose_enabled=False)
# name -> (settings overrides, end-to-end answer generation)
VARIANTS = {
    "keyword": (dict(retrieval_mode="keyword", semantic_reranker=False), False),
    "vector": (dict(retrieval_mode="vector", semantic_reranker=False), False),
    "hybrid": (dict(retrieval_mode="hybrid", semantic_reranker=False), False),
    "hybrid_rerank": (HYBRID_RERANK, False),
    "rag": ({**HYBRID_RERANK, **FLAT, "crag_enabled": False}, True),
    "crag": ({**HYBRID_RERANK, **FLAT, "crag_enabled": True}, True),  # V1: one retrieval per question
    "crag_decomp_plain": ({**HYBRID_RERANK, "crag_enabled": True, "decompose_enabled": True, "decompose_instruction": False}, True),
    "crag_decomp": ({**HYBRID_RERANK, "crag_enabled": True, "decompose_enabled": True, "decompose_instruction": True}, True),
    # same pipeline without the confinement block of the generator prompt: measures what the block changes
    "crag_decomp_open": ({**HYBRID_RERANK, "crag_enabled": True, "decompose_enabled": True, "decompose_instruction": True, "generator_rules": False}, True),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default=",".join(VARIANTS), help="comma separated: " + ", ".join(VARIANTS))
    ap.add_argument("--split", choices=["dev", "test"], default="dev")
    ap.add_argument("--final", action="store_true", help="required to score the frozen test split")
    ap.add_argument("--chunking", choices=["request", "fixed"], help="index to query (default: settings.yaml)")
    ap.add_argument("--limit", type=int, help="first N questions only (nothing is saved)")
    ap.add_argument("--type", choices=TYPES, help="only this question type (results saved as <split>-<type>-<variant>.json)")
    ap.add_argument("--judge", action="store_true", help="LLM judge (faithfulness, answer correctness) on rag/crag answers")
    ap.add_argument("--rejudge", action="store_true", help="replay the judge on the saved rag/crag runs (no generation)")
    ap.add_argument("--cache", action="store_true", help="replay searches already made and save the new ones (no reranker request for a repeated query)")
    args = ap.parse_args()
    if args.split == "test" and not args.final:
        sys.exit("The test split is scored once, for the README figures: add --final.")

    questions = [q for q in load_questions() if q.split == args.split and (not args.type or q.type == args.type)][: args.limit]
    split_label = args.split + (f"-{args.type}" if args.type else "")
    names = [v.strip() for v in args.variants.split(",")]
    unknown = [v for v in names if v not in VARIANTS]
    if unknown:
        sys.exit(f"Unknown variant{'s' if len(unknown) > 1 else ''}: {unknown}")

    if args.rejudge:  # replay the judge on saved answers: no generation, no search
        pipeline = RagPipeline()
        for name in names:
            if VARIANTS[name][1]:
                path = RUNS / f"{split_label}-{name}.json"
                _, summary, cost = rejudge_run(path, questions, pipeline.chat, pipeline.settings)
                print(f"\n== {name} (juge rejoué)\n{format_table(name, summary)}\njuge {pipeline.settings.judge_model} : {cost:.3f} $")
        return

    base = RagPipeline(cache_path=DEFAULT_PATH if args.cache else None)
    if args.chunking:
        base = base.with_settings(chunking_mode=args.chunking)
    print(f"{len(questions)} questions ({args.split}) | variants: {', '.join(names)}" + (" | cache de recherche" if args.cache else ""))
    base.warm_up()
    semantic = live = 0
    for name in names:
        overrides, generate = VARIANTS[name]
        if args.chunking:
            overrides = {**overrides, "chunking_mode": args.chunking}
        pipeline = base.with_settings(**overrides)
        with Timer() as t:
            results = run_variant(questions, pipeline, generate)
        judge_cost = None
        if args.judge and generate:
            judge_results(results, questions, pipeline.chat, pipeline.settings)
            judge_cost = judge_cost_usd(results, pipeline.settings)
        summary = summarize(results)
        label = name + (f"@{args.chunking}" if args.chunking else "")
        print(f"\n== {label} ({t.seconds:.0f}s)")
        print(format_table(label, summary))
        if generate:
            print("calibration (score reranker du 1er résultat):", {k: round(v, 2) for k, v in calibration(results).items()})
        if judge_cost is not None:
            print(f"juge {pipeline.settings.judge_model} : {judge_cost:.3f} $")
        semantic += pipeline.semantic_requests
        live += pipeline.live_semantic_requests
        if not args.limit:
            save_run(label, split_label, pipeline.settings, results, summary, t.seconds, judge_cost)
    print(f"\nrequêtes du reranker sémantique : {semantic} nécessaires, {live} envoyées")


if __name__ == "__main__":
    main()
