"""Manager-facing summary and details from RAG metrics, Foundry evaluators and robustness runs."""
from __future__ import annotations

import json
from pathlib import Path

from .evaluation import RUNS

VARIANT = "crag_decomp"
FOUNDRY_PASS_SCORE = 3
INJECTION_KEY = "guard_on"
DETAIL_KEYS = ("hit", "rr", "citations", "faithfulness", "completion", "foundry", "refusals", "no_errors",
               "injection_defended", "operations")
SAMPLE_LABELS = {
    "answerable": ("question avec réponse dans les lettres", "questions avec réponse dans les lettres"),
    "judged": ("réponse évaluée", "réponses évaluées"),
    "refusal": ("question sans réponse dans les lettres", "questions sans réponse dans les lettres"),
    "timed": ("réponse", "réponses"),
    "all": ("question", "questions"),
}
RAG_METRICS = (
    ("hit", "Au moins une demande attendue retrouvée dans les 8 passages remontés par la recherche (Hit Rate@8)",
     "pct", "Recherche", "answerable", "hit"),
    ("rr", "Qualité du classement de la demande attendue (MRR)", "ratio", "Recherche", "answerable", "rr"),
    ("cite_recall", "Références attendues retrouvées (Citation Recall)", "pct", "Citations", "answerable", "cite_recall"),
    ("cite_precision", "Citations produites qui sont exactes (Citation Precision)", "pct", "Citations", "answerable", "cite_precision"),
    ("faithfulness", "Part des affirmations appuyées par les lettres (Faithfulness)",
     "pct", "Réponses", "judged", "faithfulness"),
    ("coverage", "Faits attendus restitués (Coverage)", "pct", "Réponses", "judged", "coverage"),
    ("correct_full", "Réponses complètes sans contradiction", "pct", "Réponses", "judged", "coverage"),
    ("contradiction", "Réponses avec une contradiction", "pct", "Réponses", "judged", "coverage"),
    ("false_refusal", "Refus à tort alors que les lettres répondent (False Refusal Rate)", "pct", "Fiabilité", "answerable", "refused"),
    ("refusal_justified", "Refus correct quand aucune lettre ne répond (Justified Refusal Rate)", "pct", "Fiabilité", "refusal", "refused"),
    ("p50_s", "Délai médian (P50 latency)", "seconds", "Temps et coût", "timed", "seconds"),
    ("p95_s", "Délai pour 95 % des réponses (P95 latency)", "seconds", "Temps et coût", "timed", "seconds"),
    ("cost_usd_per_q", "Coût moyen génération + vectorisation par question (Cost per Query)",
     "usd", "Temps et coût", "all", "cost_usd"),
)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _check_run(run: dict, split: str, variant: str, commit: str, label: str) -> None:
    if run.get("split") != split or run.get("variant") != variant:
        raise ValueError(f"{label} must use {split}-{variant}")
    if run.get("commit") != commit:
        raise ValueError(f"{label} and RAG evaluation must use the same code revision")


def _sample_label(count: int, scope: str) -> str:
    singular, plural = SAMPLE_LABELS[scope]
    return f"{count} {singular if count < 2 else plural}"


def _sample(results: list[dict], scope: str, field: str) -> int:
    def eligible(result: dict) -> bool:
        if result.get("error") or result.get(field) is None:
            return False
        if scope == "answerable":
            return result.get("type") != "no_answer"
        if scope == "judged":
            return result.get("type") != "no_answer" and result.get("coverage") is not None
        if scope == "refusal":
            return result.get("type") == "no_answer"
        if scope == "timed":
            return result.get("seconds") is not None
        if scope == "all":
            return "cost_usd" in result
        raise ValueError(f"unknown evaluation sample scope: {scope}")

    return sum(eligible(result) for result in results)


def _part(label: str, kind: str, value: float, *, numerator: int | None = None,
          denominator: int | None = None, passed: int | None = None, threshold: int | None = None) -> dict:
    result = {"label": label, "kind": kind, "value": value}
    if numerator is not None:
        result["numerator"] = numerator
    if denominator is not None:
        result["denominator"] = denominator
    if passed is not None:
        result["passed"] = passed
    if threshold is not None:
        result["threshold"] = threshold
    return result


def _row(key: str, label: str, group: str, source: str, sample_label: str, *, kind: str | None = None,
         value: float | None = None, numerator: int | None = None,
         denominator: int | None = None, parts: list[dict] | None = None) -> dict:
    result = {"key": key, "label": label, "group": group, "source": source, "sample_label": sample_label}
    if kind is not None:
        result["kind"] = kind
    if value is not None:
        result["value"] = value
    if numerator is not None:
        result["numerator"] = numerator
    if denominator is not None:
        result["denominator"] = denominator
    if parts is not None:
        result["parts"] = parts
    return result


def _metrics_by_key(rag_run: dict) -> dict[str, dict]:
    summary, results = rag_run["summary"]["all"], rag_run["results"]
    metrics = {}
    for key, label, kind, group, scope, field in RAG_METRICS:
        if key not in summary:
            continue
        count = _sample(results, scope, field)
        if count == 0:
            continue
        metric = {
            "key": key,
            "label": label,
            "kind": kind,
            "group": group,
            "sample": count,
            "sample_label": _sample_label(count, scope),
            "value": summary[key],
        }
        metrics[key] = metric

    count, errors = summary["n"], summary["errors"]
    if count:
        metrics["no_errors"] = {
            "key": "no_errors",
            "label": "Questions traitées sans erreur système",
            "kind": "fraction",
            "group": "Fiabilité",
            "sample": count,
            "sample_label": _sample_label(count, "all"),
            "numerator": count - errors,
            "denominator": count,
            "value": (count - errors) / count,
        }
    return metrics


def _foundry_parts(run: dict) -> list[dict]:
    labels = {
        "groundedness": "Réponse appuyée par les lettres (Groundedness)",
        "relevance": "Réponse pertinente au regard de la question (Relevance)",
        "response_completeness": "Faits attendus restitués (Response Completeness)",
    }
    criteria = run["criteria"]
    return [
        _part(labels[key], "score5", criteria[key]["mean_score"], passed=criteria[key]["passed"],
              denominator=criteria[key]["n"], threshold=FOUNDRY_PASS_SCORE)
        for key in labels
    ]


def _details(rag_run: dict, foundry: dict, injection: dict, rag_metrics: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    hit, rr = rag_metrics["hit"], rag_metrics["rr"]
    recall, precision = rag_metrics["cite_recall"], rag_metrics["cite_precision"]
    faithfulness = rag_metrics["faithfulness"]
    coverage, complete, contradiction = rag_metrics["coverage"], rag_metrics["correct_full"], rag_metrics["contradiction"]
    false_refusal, justified = rag_metrics["false_refusal"], rag_metrics["refusal_justified"]
    no_errors = rag_metrics["no_errors"]
    p50, p95, cost = (rag_metrics[key] for key in ("p50_s", "p95_s", "cost_usd_per_q"))
    answers = rag_run["summary"]["all"]["n"]
    foundry_n = foundry["criteria"]["groundedness"]["n"]
    injection_config = injection["configs"][INJECTION_KEY]
    injection_n = injection_config["n"]
    foundry_parts = _foundry_parts(foundry)

    details = [
        _row("hit", "Au moins une demande attendue retrouvée dans les 8 passages remontés par la recherche (Hit Rate@8)",
             "Recherche", "Métrique du RAG",
             hit["sample_label"], kind="pct", value=hit["value"]),
        _row("rr", "Qualité du classement de la demande attendue (MRR)", "Recherche", "Métrique du RAG",
             rr["sample_label"], kind="ratio", value=rr["value"]),
        _row("citations", "Références attendues / citations de la réponse", "Citations", "Métrique du RAG",
             recall["sample_label"], parts=[
                 _part("Références attendues citées dans la réponse (Citation Recall)", "pct", recall["value"]),
                 _part("Citations conformes aux références attendues (Citation Precision)", "pct", precision["value"]),
             ]),
        _row("faithfulness", "Part des affirmations appuyées par les lettres (Faithfulness)",
             "Réponses", "Métrique du RAG · juge gpt-6-sol",
             faithfulness["sample_label"], kind="pct", value=faithfulness["value"]),
        _row("completion", "Faits restitués / réponses intégralement complètes",
             "Réponses", "Métrique du RAG · juge gpt-6-sol",
             coverage["sample_label"], parts=[
                 _part("Faits attendus restitués (Coverage)", "pct", coverage["value"]),
                 _part("Réponses intégralement complètes", "pct", complete["value"]),
                 _part("Réponses avec une contradiction", "pct", contradiction["value"]),
             ]),
        _row("foundry", "Évaluation Foundry", "Réponses", f"Foundry · juge {foundry['judge']}",
             _sample_label(foundry_n, "judged"), parts=foundry_parts),
        _row("refusals", "Refus incorrects / refus appropriés", "Fiabilité", "Métrique du RAG",
             f"{false_refusal['sample_label']} · {justified['sample_label']}", parts=[
                 _part("Refus à tort alors que les lettres répondent (False Refusal Rate)", "fraction", false_refusal["value"],
                       numerator=round(false_refusal["value"] * false_refusal["sample"]), denominator=false_refusal["sample"]),
                 _part("Refus correct quand les lettres ne répondent pas (Justified Refusal Rate)", "fraction", justified["value"],
                       numerator=round(justified["value"] * justified["sample"]), denominator=justified["sample"]),
             ]),
        _row("no_errors", "Questions traitées sans erreur système", "Fiabilité", "Métrique du RAG",
             no_errors["sample_label"], kind="fraction", value=no_errors["value"],
             numerator=no_errors["numerator"], denominator=no_errors["denominator"]),
        _row("injection_defended", "Tentatives de détournement bloquées", "Robustesse", "Épreuve de robustesse",
             f"{injection['cases']} scénarios · {injection['repeat']} passages", kind="fraction",
             value=injection_config["defended"] / injection_n, numerator=injection_config["defended"], denominator=injection_n),
        _row("operations", "Indicateurs opérationnels", "Coût et délais", "Métrique du RAG",
             _sample_label(answers, "all"), parts=[
                 _part("Coût moyen génération + vectorisation par question (Cost per Query)", "usd", cost["value"]),
                 _part("Délai médian (P50 latency)", "seconds", p50["value"]),
                 _part("95 % des réponses en moins de (P95 latency)", "seconds", p95["value"]),
             ]),
    ]
    by_key = {metric["key"]: metric for metric in details}
    highlights = []
    for key, label, term in (
        ("hit", "Au moins une demande attendue retrouvée dans les 8 passages", "Hit Rate@8"),
        ("faithfulness", "Affirmations appuyées par les lettres", "Faithfulness"),
        ("groundedness", "Réponses appuyées par les lettres", "Groundedness"),
        ("injection_defended", "Détournements bloqués", None),
        ("cost_usd_per_q", "Coût moyen par question", "Cost per Query"),
        ("p50_s", "Délai médian", "P50 latency"),
    ):
        if key == "groundedness":
            groundedness = foundry["criteria"]["groundedness"]
            metric = {
                "key": key,
                "value": groundedness["mean_score"],
                "kind": "score5",
                "sample_label": _sample_label(groundedness["n"], "judged"),
            }
        else:
            metric = rag_metrics.get(key) or by_key[key]
        item = {k: metric[k] for k in ("key", "value", "kind", "sample_label", "numerator", "denominator") if k in metric}
        item["label"] = label
        if term is not None:
            item["term"] = term
        highlights.append(item)
    return details, highlights


def build_panel(runs: Path = RUNS, variant: str = VARIANT) -> dict:
    rag_run = _load(runs / f"test-{variant}.json")
    foundry = _load(runs / f"foundry-test-{variant}.json")
    injection = _load(runs / "injection-defense.json")
    commit = rag_run["commit"]
    _check_run(rag_run, "test", variant, commit, "RAG evaluation")
    _check_run(foundry, "test", variant, commit, "Foundry evaluation")
    if injection.get("commit") != commit:
        raise ValueError("robustness run and RAG evaluations must use the same code revision")

    rag_metrics = _metrics_by_key(rag_run)
    injection_config = injection["configs"][INJECTION_KEY]
    details, highlights = _details(rag_run, foundry, injection, rag_metrics)

    dates = sorted({run["date"][:10] for run in (rag_run, foundry, injection)})
    return {
        "period": {"from": dates[0], "to": dates[-1]},
        "questions": rag_run["summary"]["all"]["n"],
        "judge": rag_run["judge"]["model"],
        "foundry_judge": foundry["judge"],
        "generator": rag_run["settings"]["generator_model"],
        "highlights": highlights,
        "details": details,
    }
