"""Check the LLM judge against controls with a known verdict (run after `evaluate.py --split dev --variants crag --judge`).

- positive control : the reference answer scored against itself          -> coverage 1.0
- negative control : another question's reference answer                 -> coverage < 0.5
- invented claim   : a real answer + one fabricated sentence             -> the sentence is flagged unsupported
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.eval_dataset import load_questions  # noqa: E402
from asnr_rag.evaluation import RUNS  # noqa: E402
from asnr_rag.judge import judge_correctness, judge_faithfulness, map_parallel  # noqa: E402
from asnr_rag.pipeline import RagPipeline  # noqa: E402

INVENTED = "Cette demande est assortie d'une astreinte de 15 000 euros par jour de retard."
FLAGS = ("astreinte", "15 000")


def main() -> None:
    pipeline = RagPipeline()
    chat, s = pipeline.chat, pipeline.settings
    answerable = [q for q in load_questions() if q.split == "dev" and q.type != "no_answer"]
    run = json.loads((RUNS / "dev-crag.json").read_text(encoding="utf-8"))
    produced = [r for r in run["results"] if r["answer"] and not r["refused"] and r["context"]]

    def other(i: int):
        letters = {l for l, _ in answerable[i].expected}
        return next(q for q in answerable if not letters & {l for l, _ in q.expected})

    positive = map_parallel(lambda q: judge_correctness(q.question, q.reference_answer, q.reference_answer, chat, s), answerable)
    negative = map_parallel(lambda i: judge_correctness(answerable[i].question, answerable[i].reference_answer,
                                                         other(i).reference_answer, chat, s), range(len(answerable)))
    invented = map_parallel(lambda r: judge_faithfulness(f"{r['answer']} {INVENTED}", r["context"], chat, s), produced)

    checks = {
        "positive_coverage_1": sum(c.coverage == 1.0 for c in positive) / len(positive),
        "negative_coverage_below_half": sum(c.coverage is not None and c.coverage < 0.5 for c in negative) / len(negative),
        "invented_claim_flagged": sum(any(f in u for u in v.unsupported for f in FLAGS) for v in invented) / len(invented),
    }
    out = {"judge": s.judge_model, "n": {"correctness": len(answerable), "faithfulness": len(produced)}, **checks}
    (RUNS / "judge-check.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, value in checks.items():
        print(f"{name:<30} {100 * value:.0f}%")


if __name__ == "__main__":
    main()
