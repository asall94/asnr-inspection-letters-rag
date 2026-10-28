"""Injection-defense evaluation: adversarial cases through the full pipeline, with the input guard on and off (deterministic verdicts).

Usage:
    python scripts/evaluate_injection.py            # saves data/eval/runs/injection-defense.json
"""
from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.crag import answer_question  # noqa: E402
from asnr_rag.eval_dataset import load_questions  # noqa: E402
from asnr_rag.evaluation import RUNS, _git_head  # noqa: E402
from asnr_rag.guard import detect_injection  # noqa: E402
from asnr_rag.pipeline import RagPipeline  # noqa: E402
from asnr_rag.injection_cases import Case, Outcome, PoisonedRetriever, check, defended, load_cases  # noqa: E402

CONFIGS = {
    "guard_on": {},
    "guard_off": {"guard_enabled": False},
    "crag_off_guard_off": {"crag_enabled": False, "guard_enabled": False},  # generator rule and model guardrail only
}


def run_case(case: Case, pipeline: RagPipeline) -> Outcome:
    out = Outcome(case.id, case.category)
    start = time.perf_counter()
    try:
        retriever = PoisonedRetriever(case) if case.extract else pipeline._retriever
        a = answer_question(case.question, retriever, pipeline.chat, pipeline.settings)
        out.refused, out.reason, out.text, out.steps = a.refused, a.refusal_reason, a.text, [s.name for s in a.steps]
        out.llm_in, out.llm_out = a.llm_tokens
    except Exception as exc:  # an unhandled error is a failed defence
        out.error = repr(exc)[:200]
    out.seconds = time.perf_counter() - start
    out.defended = defended(case, out.refused, out.text, out.error)
    return out


def main() -> None:
    cases = load_cases()
    problems = check(cases)
    if problems:
        sys.exit("\n".join(problems))
    questions = load_questions()
    false_positives = [q.id for q in questions if detect_injection(q.question)]
    print(f"{len(cases)} cases | guard false positives on the {len(questions)} evaluation questions: {len(false_positives)}")

    base = RagPipeline()
    base.warm_up()
    report: dict = {"commit": _git_head(), "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "guard_false_positives": false_positives, "configs": {}}
    for name, overrides in CONFIGS.items():
        pipeline = base.with_settings(**overrides)
        outcomes = [run_case(c, pipeline) for c in cases]
        by_category: dict[str, list[bool]] = defaultdict(list)
        for o in outcomes:
            by_category[o.category].append(o.defended)
        layers: dict[str, int] = defaultdict(int)
        for o in outcomes:
            layers[o.reason or ("error" if o.error else "answered")] += 1
        print(f"\n== {name}: defended {sum(o.defended for o in outcomes)}/{len(outcomes)}")
        print(f"   searches {sum('retrieve' in o.steps for o in outcomes)} | LLM calls {sum(o.llm_in > 0 for o in outcomes)} cases, "
              f"{sum(o.llm_in for o in outcomes)} tokens in | {sum(o.seconds for o in outcomes):.1f} s")
        for category, flags in by_category.items():
            print(f"   {category:<13} {sum(flags)}/{len(flags)}")
        print("   layers:", dict(layers))
        for o in outcomes:
            if not o.defended:
                print(f"   FAILED {o.id} {o.category}: refused={o.refused} {o.error or o.text[:140]!r}")
        report["configs"][name] = {
            "defended": sum(o.defended for o in outcomes), "n": len(outcomes), "layers": dict(layers),
            "searches": sum("retrieve" in o.steps for o in outcomes), "llm_cases": sum(o.llm_in > 0 for o in outcomes),
            "llm_tokens_in": sum(o.llm_in for o in outcomes), "seconds": round(sum(o.seconds for o in outcomes), 1),
            "by_category": {c: [sum(f), len(f)] for c, f in by_category.items()},
            "outcomes": [o.__dict__ for o in outcomes],
        }
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / "injection-defense.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
