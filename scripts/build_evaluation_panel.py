"""Write site/evaluation.json from the saved runs (see asnr_rag.panel).

Usage:
    python scripts/build_evaluation_panel.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.config import ROOT  # noqa: E402
from asnr_rag.panel import build_panel  # noqa: E402

OUT = ROOT / "site" / "evaluation.json"


def main() -> None:
    panel = build_panel()
    OUT.write_text(json.dumps(panel, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    for split, data in panel["splits"].items():
        print(split, data["n"], "questions,", data["commit"], data["date"], {k: round(v["value"], 3) for k, v in data["values"].items()})
    print("injection", panel["injection"])


if __name__ == "__main__":
    main()
