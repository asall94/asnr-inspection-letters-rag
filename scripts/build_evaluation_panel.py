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
    print("period", panel["period"], "|", panel["questions"], "questions | judge", panel["judge"])
    for metric in panel["highlights"]:
        if metric["kind"] == "fraction":
            value = f"{metric['numerator']}/{metric['denominator']}"
        elif metric["kind"] == "usd":
            value = f"{metric['value']:.5f} $"
        else:
            value = round(metric["value"], 3)
        print(metric["label"], value, "|", metric["sample_label"])


if __name__ == "__main__":
    main()
