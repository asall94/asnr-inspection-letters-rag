"""Quality panel of the public page: the figures of the saved evaluation runs, shown as they were measured.

Everything comes from data/eval/runs/*.json; nothing is typed by hand. A test compares site/evaluation.json with these files.
"""
from __future__ import annotations

import json
from pathlib import Path

from .evaluation import RUNS

VARIANT = "crag_decomp"
# (key in the run summary, label, kind) ; kinds: pct, ratio, seconds, usd
METRICS = (
    ("hit", "Bonne lettre parmi les {k} premiers résultats", "pct"),
    ("rr", "Rang de la bonne source (MRR)", "ratio"),
    ("cite_recall", "Références exactes retrouvées", "pct"),
    ("cite_precision", "Précision des références citées", "pct"),
    ("faithfulness", "Fidélité aux lettres (juge LLM)", "pct"),
    ("coverage", "Faits attendus restitués (juge LLM)", "pct"),
    ("refusal_justified", "Refus justifié quand aucune lettre ne répond", "pct"),
    ("p50_s", "Temps de réponse médian", "seconds"),
    ("cost_usd_per_q", "Coût par question", "usd"),
)
INJECTION_ROWS = (("guard_on", "Détournements repoussés : pipeline complet"),
                  ("crag_off_guard_off", "Détournements repoussés : modèle seul, sans écran d'entrée ni CRAG"))


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _split(run: dict) -> dict:
    summary = run["summary"]["all"]
    return {"n": summary["n"], "commit": run["commit"], "date": run["date"][:10],
            "values": {key: {"value": summary[key], **({"ci": summary[f"{key}_ci"]} if f"{key}_ci" in summary else {})}
                       for key, _, _ in METRICS if summary.get(key) is not None}}


def build_panel(runs: Path = RUNS, variant: str = VARIANT) -> dict:
    test, dev = _load(runs / f"test-{variant}.json"), _load(runs / f"dev-{variant}.json")
    injection = _load(runs / "injection-defense.json")
    k = test["settings"]["top_k"]
    return {
        "judge": test["judge"]["model"],
        "metrics": [{"key": key, "label": label.format(k=k), "kind": kind} for key, label, kind in METRICS],
        "splits": {"test": _split(test), "dev": _split(dev)},
        "injection": {"cases": injection["cases"], "passes": injection["repeat"],
                      "rows": [{"label": label, "defended": injection["configs"][name]["defended"], "n": injection["configs"][name]["n"]}
                               for name, label in INJECTION_ROWS if name in injection["configs"]]},
    }
