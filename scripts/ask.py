"""Ask questions through the full pipeline; prints the answer, citations and per-step latency/tokens.

Usage:
    python scripts/ask.py                          # interactive session (authentication paid once)
    python scripts/ask.py "Quelles demandes concernent la surveillance des sous-traitants ?"
    python scripts/ask.py "..." --no-crag --mode keyword --no-rerank
"""
from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.config import load_settings  # noqa: E402
from asnr_rag.crag import Answer  # noqa: E402
from asnr_rag.pipeline import RagPipeline  # noqa: E402


def show(a: Answer) -> None:
    print(f"\n{a.text}\n")
    print("citations :", ", ".join(f"{c.letter_ref} {c.item_id or 'synthèse'}" for c in a.citations) or "-")
    if a.invalid_refs:
        print("numéros d'extrait inexistants écartés :", a.invalid_refs)
    if a.uncited:
        print("ATTENTION : réponse sans citation")
    print(f"refus : {a.refused} ({a.refusal_reason or '-'}) | requête reformulée : {a.rewrote}")
    print(f"\n{'étape':10} {'s':>6} {'in':>7} {'out':>6}  détail")
    for st in a.steps:
        print(f"{st.name:10} {st.seconds:6.2f} {st.prompt_tokens:7} {st.completion_tokens:6}  {st.detail}")
    print(f"{'TOTAL':10} {a.seconds:6.2f} {a.prompt_tokens:7} {a.completion_tokens:6}")


def prompts():
    while True:
        try:
            question = input("\nQuestion (vide pour quitter) > ").strip()
        except EOFError:
            return
        if not question:
            return
        yield question


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?", help="omit to start an interactive session")
    ap.add_argument("--no-crag", action="store_true")
    ap.add_argument("--no-rerank", action="store_true")
    ap.add_argument("--mode", choices=["keyword", "vector", "hybrid"])
    args = ap.parse_args()

    overrides = {}
    if args.no_crag:
        overrides["crag_enabled"] = False
    if args.no_rerank:
        overrides["semantic_reranker"] = False
    if args.mode:
        overrides["retrieval_mode"] = args.mode
    settings = dataclasses.replace(load_settings(), **overrides)

    pipeline = RagPipeline(settings)
    pipeline.warm_up()
    for question in [args.question] if args.question else prompts():
        show(pipeline.ask(question))


if __name__ == "__main__":
    main()
