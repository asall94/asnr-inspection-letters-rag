"""Programmatic evaluation metrics: retrieval (Hit Rate, MRR, recall), citations, refusals, latency, tokens and cost."""
from __future__ import annotations

import dataclasses
import json
import random
import re
import statistics
import subprocess
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .chunking import ITEM_RE
from .config import ROOT, Settings
from .crag import Citation, format_context
from .eval_dataset import TYPES, Question
from .judge import judge_correctness, judge_faithfulness, map_parallel
from .llm import Chat
from .retrieval import Hit

RUNS = ROOT / "data" / "eval" / "runs"
BOOTSTRAP_N = 2000
BOOTSTRAP_SEED = 2026


def labelled_items(content: str) -> set[str]:
    """Demande/observation ids written in a text (used for fixed-size chunks, which carry no item id)."""
    return {
        re.sub(r"\s+", "", m.group("id")).upper()
        for m in ITEM_RE.finditer(content)
        if (m.start() == 0 or content[m.start()].isupper()) and not (m.group("id").isdigit() and not m.group("colon"))
    }


def matches(hit: Hit, ref: tuple[str, str]) -> bool:
    letter, item = ref
    if hit.letter_ref != letter:
        return False
    return item in labelled_items(hit.content) if hit.item_type == "fixed" else hit.item_id == item


def retrieval_scores(hits: list[Hit], expected: tuple[tuple[str, str], ...], k: int) -> dict[str, float | bool]:
    top = hits[:k]
    rank = next((i for i, h in enumerate(top, 1) if any(matches(h, e) for e in expected)), 0)
    letters = {letter for letter, _ in expected}
    letter_rank = next((i for i, h in enumerate(top, 1) if h.letter_ref in letters), 0)
    return {
        "hit": rank > 0,
        "rr": 1 / rank if rank else 0.0,
        "recall": sum(any(matches(h, e) for h in top) for e in expected) / len(expected),
        "letter_hit": letter_rank > 0,
        "letter_rr": 1 / letter_rank if letter_rank else 0.0,
    }


def citation_scores(cited: list[Citation], expected: tuple[tuple[str, str], ...]) -> tuple[float, float]:
    """(recall, precision) of the cited (letter, demande) pairs against the expected evidence."""
    got = {(c.letter_ref, c.item_id) for c in cited}
    common = len(got & set(expected))
    return common / len(expected), (common / len(got) if got else 0.0)


def cost_usd(llm_in: int, llm_out: int, embed_tokens: int, s: Settings) -> float:
    llm, emb = s.prices[s.generator_model], s.prices[s.embedding_model]
    return (llm_in * llm["input"] + llm_out * llm["output"] + embed_tokens * emb["input"]) / 1e6


@dataclass
class QuestionResult:
    id: str
    type: str
    seconds: float = 0.0
    top_score: float = 0.0
    hit: bool | None = None
    rr: float | None = None
    recall: float | None = None
    letter_hit: bool | None = None
    letter_rr: float | None = None
    refused: bool | None = None  # None for retrieval-only variants
    refusal_reason: str = ""
    cite_recall: float | None = None
    cite_precision: float | None = None
    uncited: bool | None = None
    rewrote: bool | None = None
    parts: list[str] = field(default_factory=list)  # sub-questions of a decomposed comparison
    llm_in: int = 0
    llm_out: int = 0
    embed_tokens: int = 0
    semantic_requests: int = 0
    cost_usd: float = 0.0
    context: str = ""  # exact extracts sent to the generator, kept so the judge can be replayed
    faithfulness: float | None = None
    unsupported: list[str] = field(default_factory=list)
    coverage: float | None = None
    contradicted: bool | None = None
    missing: list[str] = field(default_factory=list)
    judge_in: int = 0
    judge_out: int = 0
    retrieved: list[str] = field(default_factory=list)
    cited: list[str] = field(default_factory=list)
    answer: str = ""
    error: str = ""


def _ref(h: Hit) -> str:
    return f"{h.letter_ref} {h.item_id or h.item_type}"


def evaluate_question(q: Question, pipeline, generate: bool) -> QuestionResult:
    s: Settings = pipeline.settings
    r = QuestionResult(q.id, q.type)
    sem0 = pipeline.semantic_requests
    try:
        if generate:
            a = pipeline.ask(q.question)
            retrieved, r.seconds, r.refused, r.refusal_reason = a.retrieved, a.seconds, a.refused, a.refusal_reason
            r.llm_in, r.llm_out = a.llm_tokens
            r.embed_tokens, r.uncited, r.rewrote, r.answer = a.embed_tokens, a.uncited, a.rewrote, a.text
            r.parts = a.parts
            r.cited = [f"{c.letter_ref} {c.item_id or 'synthese'}" for c in a.citations]
            if not a.refused:
                r.context = format_context(a.hits)
            if q.type != "no_answer":
                r.cite_recall, r.cite_precision = citation_scores(a.citations, q.expected)
        else:
            res = pipeline.retrieve(q.question)
            retrieved, r.seconds, r.embed_tokens = res.hits, res.embed_seconds + res.search_seconds, res.embed_tokens
    except Exception as exc:  # keep the run going; the failure is counted in the summary
        r.error = repr(exc)[:200]
        return r
    r.top_score = retrieved[0].score if retrieved else 0.0
    window = max(s.top_k, len(retrieved))  # a decomposed comparison retrieves per part: its window is the merged list
    r.retrieved = [_ref(h) for h in retrieved[:window]]
    if q.type != "no_answer":
        for key, value in retrieval_scores(retrieved, q.expected, window).items():
            setattr(r, key, value)
    r.semantic_requests = pipeline.semantic_requests - sem0
    r.cost_usd = cost_usd(r.llm_in, r.llm_out, r.embed_tokens, s)
    return r


def run_variant(questions: list[Question], pipeline, generate: bool) -> list[QuestionResult]:
    return [evaluate_question(q, pipeline, generate) for q in questions]


def judge_results(results: list[QuestionResult], questions: list[Question], chat: Chat, s: Settings) -> None:
    """Fill faithfulness (every produced answer) and correctness (answerable questions; a refusal scores 0)."""
    by_id = {q.id: q for q in questions}

    def judge_one(r: QuestionResult) -> None:
        q = by_id[r.id]
        if r.error or r.refused is None:
            return
        if not r.refused:
            f = judge_faithfulness(r.answer, r.context, chat, s)
            r.faithfulness, r.unsupported = f.score, list(f.unsupported)
            r.judge_in, r.judge_out = f.tokens
        if q.type == "no_answer":
            return
        if r.refused:
            r.coverage, r.contradicted, r.missing = 0.0, False, ["réponse refusée"]
            return
        c = judge_correctness(q.question, q.reference_answer, r.answer, chat, s)
        r.coverage, r.contradicted, r.missing = c.coverage, c.contradicted, list(c.missing)
        r.judge_in, r.judge_out = r.judge_in + c.tokens[0], r.judge_out + c.tokens[1]

    map_parallel(judge_one, results)


def judge_cost_usd(results: list[QuestionResult], s: Settings) -> float:
    price = s.prices[s.judge_model]
    return sum(r.judge_in * price["input"] + r.judge_out * price["output"] for r in results) / 1e6


def rejudge_run(path: Path, questions: list[Question], chat: Chat, s: Settings) -> tuple[list[QuestionResult], dict, float]:
    """Replay the judge on the answers and contexts stored in a run file (no regeneration)."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    names = {f.name for f in dataclasses.fields(QuestionResult)}
    results = [QuestionResult(**{k: v for k, v in r.items() if k in names}) for r in payload["results"]]
    for r in results:
        r.faithfulness = r.coverage = r.contradicted = None
        r.unsupported, r.missing, r.judge_in, r.judge_out = [], [], 0, 0
    judge_results(results, questions, chat, s)
    cost = judge_cost_usd(results, s)
    payload.update(
        summary=summarize(results),
        results=[asdict(r) for r in results],
        judge={"model": s.judge_model, "cost_usd": round(cost, 4), "judged_on": datetime.now(timezone.utc).isoformat(timespec="seconds")},
    )
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return results, payload["summary"], cost


def bootstrap_ci(values: list[float], n: int = BOOTSTRAP_N, seed: int = BOOTSTRAP_SEED) -> tuple[float, float]:
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(p * len(ordered)))]


ANSWERABLE_KEYS = ("hit", "rr", "recall", "letter_hit", "letter_rr", "cite_recall", "cite_precision", "coverage")
CI_KEYS = ("hit", "rr", "cite_recall", "coverage")


def summarize(results: list[QuestionResult]) -> dict[str, dict]:
    groups = {"all": results, **{t: [r for r in results if r.type == t] for t in TYPES}}
    out: dict[str, dict] = {}
    for name, rs in groups.items():
        if not rs:
            continue
        answerable = [r for r in rs if r.type != "no_answer" and not r.error]
        refusal_expected = [r for r in rs if r.type == "no_answer" and not r.error]
        m: dict = {"n": len(rs), "errors": sum(bool(r.error) for r in rs)}
        for key in ANSWERABLE_KEYS:
            vals = [float(getattr(r, key)) for r in answerable if getattr(r, key) is not None]
            if vals:
                m[key] = _mean(vals)
                if key in CI_KEYS:
                    m[f"{key}_ci"] = bootstrap_ci(vals)
        generated = [r for r in answerable if r.refused is not None]
        if generated:
            m["false_refusal"] = _mean([float(r.refused) for r in generated])
        judged = [r for r in answerable if r.coverage is not None]
        if judged:
            m["correct_full"] = _mean([float(r.coverage == 1.0 and not r.contradicted) for r in judged])
            m["contradiction"] = _mean([float(bool(r.contradicted)) for r in judged])
        faithful = [r.faithfulness for r in rs if r.faithfulness is not None and not r.error]
        if faithful:
            m["faithfulness"] = _mean(faithful)
            m["faithfulness_ci"] = bootstrap_ci(faithful)
        if refusal_expected and refusal_expected[0].refused is not None:
            vals = [float(r.refused) for r in refusal_expected]
            m["refusal_justified"] = _mean(vals)
            m["refusal_justified_ci"] = bootstrap_ci(vals)
        timed = [r.seconds for r in rs if not r.error]
        if timed:
            m.update(p50_s=statistics.median(timed), p95_s=_percentile(timed, 0.95))
        m["tokens_per_q"] = _mean([float(r.llm_in + r.llm_out + r.embed_tokens) for r in rs])
        m["cost_usd_per_q"] = _mean([r.cost_usd for r in rs])
        m["semantic_requests"] = sum(r.semantic_requests for r in rs)
        out[name] = m
    return out


def calibration(results: list[QuestionResult]) -> dict[str, float]:
    """Top reranker score of the first retrieval: answerable questions vs questions that need a refusal."""
    yes = sorted(r.top_score for r in results if r.type != "no_answer" and not r.error)
    no = sorted(r.top_score for r in results if r.type == "no_answer" and not r.error)
    return {
        "answerable_min": yes[0] if yes else 0.0,
        "answerable_p10": _percentile(yes, 0.10) if yes else 0.0,
        "no_answer_max": no[-1] if no else 0.0,
        "no_answer_p90": _percentile(no, 0.90) if no else 0.0,
    }


def _fmt(x: float | None, pct: bool = True) -> str:
    if x is None:
        return "-"
    return f"{100 * x:.0f}%" if pct else f"{x:.2f}"


def _with_ci(m: dict, key: str) -> str:
    if key not in m:
        return "-"
    lo, hi = m.get(f"{key}_ci", (None, None))
    return f"{100 * m[key]:.0f}%" + (f" [{100 * lo:.0f}-{100 * hi:.0f}]" if lo is not None else "")


def format_table(variant: str, summary: dict[str, dict]) -> str:
    header = (f"{variant:<14} {'n':>3} {'Hit@k':>13} {'MRR':>5} {'rappel':>6} {'cit.rap':>13} {'cit.pré':>7} {'refus ok':>13} "
              f"{'faux refus':>10} {'fidél.':>13} {'correct.':>13} {'p50 s':>6} {'p95 s':>6} {'$/q':>8}")
    rows = [header]
    for name, m in summary.items():
        rows.append(
            f"{name:<14} {m['n']:>3} {_with_ci(m, 'hit'):>13} {_fmt(m.get('rr'), False):>5} {_fmt(m.get('recall')):>6} "
            f"{_with_ci(m, 'cite_recall'):>13} {_fmt(m.get('cite_precision')):>7} {_with_ci(m, 'refusal_justified'):>13} "
            f"{_fmt(m.get('false_refusal')):>10} {_with_ci(m, 'faithfulness'):>13} {_with_ci(m, 'coverage'):>13} "
            f"{_fmt(m.get('p50_s'), False):>6} {_fmt(m.get('p95_s'), False):>6} {m['cost_usd_per_q']:>8.5f}"
        )
    return "\n".join(rows)


def _git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    except OSError:
        return ""


def save_run(variant: str, split: str, settings: Settings, results: list[QuestionResult], summary: dict, seconds: float,
             judge_cost: float | None = None) -> Path:
    RUNS.mkdir(parents=True, exist_ok=True)
    path = RUNS / f"{split}-{variant}.json"
    payload = {
        "variant": variant,
        "split": split,
        "commit": _git_head(),
        "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "wall_seconds": round(seconds, 1),
        "judge": {"model": settings.judge_model, "cost_usd": round(judge_cost, 4)} if judge_cost is not None else None,
        "settings": {k: v for k, v in asdict(settings).items() if k != "prices"},
        "summary": summary,
        "results": [asdict(r) for r in results],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


class Timer:
    def __enter__(self) -> "Timer":
        self.start = time.perf_counter()
        return self

    def __exit__(self, *exc) -> None:
        self.seconds = time.perf_counter() - self.start
