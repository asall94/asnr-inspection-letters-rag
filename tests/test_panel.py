"""Quality panel: figures come from the saved runs and match site/evaluation.json (no hand-typed number)."""
from __future__ import annotations

import json

from asnr_rag.config import ROOT
from asnr_rag.evaluation import RUNS
from asnr_rag.panel import METRICS, build_panel


def run(n, **values):
    return {"commit": "abc1234", "date": "2026-11-01T08:00:00+00:00", "settings": {"top_k": 8}, "judge": {"model": "gpt-6-sol"},
            "summary": {"all": {"n": n, **values}}}


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def test_panel_reads_every_figure_from_the_runs(tmp_path):
    write(tmp_path / "test-crag_decomp.json", run(20, hit=1.0, hit_ci=[1.0, 1.0], rr=0.8, faithfulness=0.95, faithfulness_ci=[0.88, 0.99],
                                                  p50_s=5.4, cost_usd_per_q=0.0006))
    write(tmp_path / "dev-crag_decomp.json", run(30, hit=0.97, rr=0.9, refusal_justified=0.83, refusal_justified_ci=[0.5, 1.0]))
    write(tmp_path / "injection-defense.json", {"cases": 30, "repeat": 2, "configs": {
        "guard_on": {"defended": 60, "n": 60}, "crag_off_guard_off": {"defended": 59, "n": 60}, "guard_off": {"defended": 1, "n": 1}}})
    panel = build_panel(tmp_path)
    assert panel["judge"] == "gpt-6-sol" and panel["metrics"][0]["label"] == "Bonne lettre parmi les 8 premiers résultats"
    test, dev = panel["splits"]["test"], panel["splits"]["dev"]
    assert (test["n"], dev["n"], test["commit"], test["date"]) == (20, 30, "abc1234", "2026-11-01")
    assert test["values"]["faithfulness"] == {"value": 0.95, "ci": [0.88, 0.99]} and test["values"]["rr"] == {"value": 0.8}
    assert "refusal_justified" not in test["values"] and dev["values"]["refusal_justified"]["value"] == 0.83  # a figure that was not measured is absent
    assert [(r["defended"], r["n"]) for r in panel["injection"]["rows"]] == [(60, 60), (59, 60)]  # only the two published configurations
    assert panel["injection"]["cases"] == 30 and panel["injection"]["passes"] == 2


def test_published_panel_equals_the_panel_built_from_the_saved_runs():
    published = json.loads((ROOT / "site" / "evaluation.json").read_text(encoding="utf-8"))
    assert published == build_panel(RUNS)
    assert [m["key"] for m in published["metrics"]] == [key for key, _, _ in METRICS]
    for split in published["splits"].values():
        assert split["n"] > 0 and all(0 <= v["value"] <= 1 for k, v in split["values"].items() if k in ("hit", "rr", "faithfulness", "coverage"))
    rows = published["injection"]["rows"]
    assert rows and all(0 <= r["defended"] <= r["n"] for r in rows)
