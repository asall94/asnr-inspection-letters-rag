"""Corrective RAG: retrieve -> grade -> (rewrite once) -> generate with system-rendered citations, or refuse.

Every step is an OpenTelemetry span (rag.question > rag.retrieve / rag.grade / rag.rewrite / rag.generate),
exported to Application Insights when the host configures a tracer provider.
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from opentelemetry import trace

from .config import Settings
from .decompose import looks_like_comparison, parse_parts
from .guard import GUARD_REFUSAL, detect_injection
from .llm import Chat, ContentFiltered, LlmResult
from .prompts import DECOMPOSE_SYSTEM, GRADER_SYSTEM, PARTS_INSTRUCTION, REWRITE_SYSTEM, generator_system
from .retrieval import Hit, RetrievalResult

REFUSAL = "Je n'ai pas trouvé d'élément dans les lettres."
CITE_RE = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")
MAX_CHARS_IN_GRADER = 2000
_tracer = trace.get_tracer("asnr_rag")
_log = logging.getLogger("asnr_rag.guard")
_UNNUMBERED = {"synthese": "synthèse", "section": "section", "fixed": "extrait"}


@dataclass(frozen=True)
class Citation:
    letter_ref: str
    item_id: str  # empty for a synthesis or an unnumbered section


@dataclass
class Step:
    name: str
    seconds: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    detail: str = ""


@dataclass
class Answer:
    question: str
    text: str
    citations: list[Citation]
    refused: bool
    refusal_reason: str  # "" | "injection" | "guardrail_block" | "low_score" | "no_result" | "no_relevant_chunk" | "model_refusal"
    query_used: str
    rewrote: bool
    hits: list[Hit]  # context sent to the generator (or last retrieval when refused)
    retrieved: list[Hit] = field(default_factory=list)  # ranking of the first retrieval, before grading
    invalid_refs: list[int] = field(default_factory=list)  # extract numbers cited by the model that do not exist
    parts: list[str] = field(default_factory=list)  # sub-questions of a decomposed comparison
    steps: list[Step] = field(default_factory=list)

    @property
    def uncited(self) -> bool:
        return not self.refused and not self.citations

    @property
    def seconds(self) -> float:
        return sum(s.seconds for s in self.steps)

    @property
    def llm_tokens(self) -> tuple[int, int]:
        llm = [s for s in self.steps if s.name != "retrieve"]
        return sum(s.prompt_tokens for s in llm), sum(s.completion_tokens for s in llm)

    @property
    def embed_tokens(self) -> int:
        return sum(s.prompt_tokens for s in self.steps if s.name == "retrieve")

    @property
    def prompt_tokens(self) -> int:
        return sum(s.prompt_tokens for s in self.steps)

    @property
    def completion_tokens(self) -> int:
        return sum(s.completion_tokens for s in self.steps)


def _label(hit: Hit) -> str:
    return f"{hit.item_type} {hit.item_id}" if hit.item_id else hit.item_type


def _entry(n: int, h: Hit, limit: int | None = None) -> str:
    return (f"[{n}] Lettre {h.letter_ref} - {_label(h)} ({h.site}, inspection du {h.inspection_date})\n"
            f"{h.content if limit is None else h.content[:limit]}")


def format_context(hits: list[Hit], limit: int | None = None) -> str:
    return "\n\n".join(_entry(i, h, limit) for i, h in enumerate(hits, 1))


def format_parts(parts: list[str], groups: list[list[Hit]]) -> str:
    """Letters grouped under their sub-question; numbering follows the flattened order used by render_citations."""
    blocks, n = [], 0
    for i, (part, group) in enumerate(zip(parts, groups), 1):
        blocks.append(f"### Sous-question {i} : {part}")
        if not group:
            blocks.append("(aucune lettre pertinente)")
        for h in group:
            n += 1
            blocks.append(_entry(n, h))
    return "\n\n".join(blocks)


def source_label(hit: Hit) -> str:
    """What the answer shows after the letter: the demande id, or `synthèse p. 2` for an unnumbered passage (page = exact source)."""
    return hit.item_id or f"{_UNNUMBERED.get(hit.item_type, hit.item_type)} p. {hit.page}"


def source_labels(hits: list[Hit]) -> list[str]:
    """One label per hit, in the same order: source_label, with the hit's own extraction block number appended
    (`section p. 8 (bloc 12)`) only when another hit in this context shares the same letter, type and page — so a
    click on the citation always fetches the one passage the model actually read, never an ambiguous group."""
    counts: dict[tuple[str, str, int], int] = defaultdict(int)
    for h in hits:
        if not h.item_id:
            counts[(h.letter_ref, h.item_type, h.page)] += 1
    labels = []
    for h in hits:
        base = source_label(h)
        if not h.item_id and counts[(h.letter_ref, h.item_type, h.page)] > 1:
            base += f" (bloc {int(h.chunk_id.rsplit('-', 1)[-1])})"
        labels.append(base)
    return labels


def render_citations(text: str, hits: list[Hit]) -> tuple[str, list[Citation], list[int]]:
    """Replace [n] markers by [letter, demande] taken from the index metadata: a reference cannot be invented."""
    labels = source_labels(hits)
    cited: list[Citation] = []
    invalid: list[int] = []

    def label(match: re.Match) -> str:
        out = []
        for n in (int(x) for x in re.split(r"[,;]", match.group(1))):
            if not 1 <= n <= len(hits):
                invalid.append(n)
                continue
            h = hits[n - 1]
            citation = Citation(h.letter_ref, h.item_id)
            if citation not in cited:
                cited.append(citation)
            out.append(f"[{h.letter_ref}, {labels[n - 1]}]")
        return "".join(out)

    return CITE_RE.sub(label, text), cited, invalid


def _json_call(chat: Chat, model: str, system: str, user: str, effort: str, step: str, steps: list[Step]) -> dict:
    """One JSON completion, retried once if the model returns invalid JSON."""
    for attempt in (1, 2):
        with _tracer.start_as_current_span(f"rag.{step}") as span:
            r: LlmResult = chat.complete(model, system, user, effort=effort)
            try:
                data = json.loads(r.text)
                ok = isinstance(data, dict)
            except json.JSONDecodeError:
                data, ok = {}, False
            span.set_attributes({"rag.tokens.in": r.prompt_tokens, "rag.tokens.out": r.completion_tokens, "rag.valid_json": ok})
            steps.append(Step(step, r.seconds, r.prompt_tokens, r.completion_tokens, "" if ok else f"invalid_json_attempt_{attempt}"))
        if ok:
            return data
    return {}


def _grade(question: str, hits: list[Hit], chat: Chat, s: Settings, steps: list[Step]) -> list[Hit]:
    user = f"Question : {question}\n\nExtraits :\n{format_context(hits, MAX_CHARS_IN_GRADER)}"
    data = _json_call(chat, s.grader_model, GRADER_SYSTEM, user, s.reasoning_effort["grader"], "grade", steps)
    if not isinstance(data.get("pertinents"), list):  # grader failed twice: fail open, the generator still refuses without proof
        steps[-1].detail += " grader_fail_open"
        return hits
    picked = {int(n) for n in data["pertinents"] if str(n).isdigit() and 1 <= int(n) <= len(hits)}
    steps[-1].detail += f"kept {sorted(picked)} of {len(hits)}"
    return [h for i, h in enumerate(hits, 1) if i in picked]


def _relevant(question: str, result: RetrievalResult, chat: Chat, s: Settings, steps: list[Step]) -> tuple[list[Hit], str]:
    if not result.hits:
        return [], "no_result"
    if result.exact_match:  # letter + demande named in the question: the metadata match is the proof
        steps.append(Step("grade", 0.0, detail="skipped: exact letter and demande match"))
        return result.hits, ""
    if result.reranked and result.hits[0].score < s.min_reranker_score:
        steps.append(Step("grade", 0.0, detail=f"skipped: best reranker score {result.hits[0].score:.2f} < {s.min_reranker_score}"))
        return [], "low_score"
    kept = _grade(question, result.hits, chat, s, steps)
    return (kept, "") if kept else ([], "no_relevant_chunk")


def _interleave(groups: list[list[Hit]]) -> list[Hit]:
    """Rank 1 of every part, then rank 2, ...: any window on the merged list stays balanced between the parts."""
    return [g[i] for i in range(max((len(g) for g in groups), default=0)) for g in groups if i < len(g)]


def _split_parts(question: str, chat: Chat, s: Settings, steps: list[Step]) -> list[str]:
    """Sub-questions of a comparison (empty when the question is not decomposed)."""
    if not (s.decompose_enabled and looks_like_comparison(question)):
        return []
    data = _json_call(chat, s.grader_model, DECOMPOSE_SYSTEM, f"Question : {question}", s.reasoning_effort["decomposer"], "decompose", steps)
    parts = parse_parts(data, s.max_parts)
    steps[-1].detail += f"{len(parts)} parts" if parts else "not decomposed"
    return parts


def _answer_parts(question: str, parts: list[str], retrieve, chat: Chat, s: Settings, steps: list[Step]) -> Answer:
    """Comparison path: one retrieval per part, one grading of the merged extracts, one grouped generation."""
    seen: set[str] = set()
    groups: list[list[Hit]] = []
    with ThreadPoolExecutor(len(parts)) as pool:  # parts are independent searches: run them side by side, tracing context kept
        futures = [pool.submit(contextvars.copy_context().run, retrieve, part, s.chunks_per_part) for part in parts]
        results = [f.result() for f in futures]
    for result in results:
        fresh = [h for h in result.hits if h.chunk_id not in seen]  # a chunk found for several parts stays with the first
        seen.update(h.chunk_id for h in fresh)
        groups.append(fresh)
    merged = _interleave(groups)
    reranked = any(r.reranked for r in results)

    def refuse(reason: str) -> Answer:
        return Answer(question, REFUSAL, [], True, reason, question, False, [], retrieved=merged, parts=parts, steps=steps)

    if not merged:
        return refuse("no_result")
    if s.crag_enabled:
        best = max(h.score for h in merged)
        if reranked and best < s.min_reranker_score:
            steps.append(Step("grade", 0.0, detail=f"skipped: best reranker score {best:.2f} < {s.min_reranker_score}"))
            return refuse("low_score")
        kept = {h.chunk_id for h in _grade(question, merged, chat, s, steps)}
        if not kept:
            return refuse("no_relevant_chunk")
        groups = [[h for h in g if h.chunk_id in kept] for g in groups]
    context = [h for g in groups for h in g]
    user = f"Question : {question}\n\nLettres :\n{format_parts(parts, groups)}"
    if s.decompose_instruction:
        user += f"\n\n{PARTS_INSTRUCTION}"
    return _generate(question, user, context, question, False, merged, steps, chat, s, parts)


def _generate(question: str, user: str, context: list[Hit], query: str, rewrote: bool, first: list[Hit],
              steps: list[Step], chat: Chat, s: Settings, parts: list[str] | None = None) -> Answer:
    data = _json_call(chat, s.generator_model, generator_system(s.generator_rules), user, s.reasoning_effort["generator"], "generate", steps)
    text, citations, invalid = render_citations(str(data.get("reponse") or REFUSAL), context)
    refused = bool(data.get("refus")) or not data
    return Answer(question, text, [] if refused else citations, refused, "model_refusal" if refused else "",
                  query, rewrote, context, retrieved=first, invalid_refs=invalid, parts=parts or [], steps=steps)


def _answer(question: str, retriever, chat: Chat, s: Settings) -> Answer:
    steps: list[Step] = []

    def retrieve(query: str, top_k: int | None = None) -> RetrievalResult:
        with _tracer.start_as_current_span("rag.retrieve") as span:
            r = retriever.search(query, top_k=top_k)
            span.set_attributes({"rag.hits": len(r.hits), "rag.reranked": r.reranked, "rag.exact_match": r.exact_match,
                                 "rag.best_score": r.hits[0].score if r.hits else 0.0})
            best = f", best={r.hits[0].score:.2f}" if r.hits else ""
            steps.append(Step("retrieve", r.embed_seconds + r.search_seconds, r.embed_tokens, 0,
                              f"{len(r.hits)} hits, filter={r.filter}{best}"))
            return r

    def refuse(reason: str, query: str, rewrote: bool, hits: list[Hit]) -> Answer:
        return Answer(question, REFUSAL, [], True, reason, query, rewrote, hits, retrieved=first, steps=steps)

    parts = _split_parts(question, chat, s, steps)
    if parts:
        return _answer_parts(question, parts, retrieve, chat, s, steps)

    query, rewrote = question, False
    result = retrieve(query)
    first = result.hits
    context = result.hits

    if s.crag_enabled:
        context, reason = _relevant(question, result, chat, s, steps)
        if not context and reason == "no_relevant_chunk":  # only a plausible but wrong retrieval is worth a rewrite
            data = _json_call(chat, s.grader_model, REWRITE_SYSTEM, f"Question : {question}", s.reasoning_effort["rewriter"], "rewrite", steps)
            query, rewrote = str(data.get("requete") or question), True
            result = retrieve(query)
            context, reason = _relevant(question, result, chat, s, steps)
        if not context:
            return refuse(reason, query, rewrote, result.hits)
    elif not context:
        return refuse("no_result", query, rewrote, [])

    user = f"Question : {question}\n\nLettres :\n{format_context(context)}"
    return _generate(question, user, context, query, rewrote, first, steps, chat, s)


def _blocked(question: str, reason: str, detail: str) -> Answer:
    return Answer(question, GUARD_REFUSAL, [], True, reason, question, False, [], steps=[Step("guard", 0.0, detail=detail)])


def _screened(question: str, retriever, chat: Chat, s: Settings) -> Answer:
    """Layer 1: deterministic screen before any search or LLM call. Layer 2: the model guardrail of Foundry."""
    if s.guard_enabled and (pattern := detect_injection(question)):
        _log.warning("prompt injection screened", extra={"pattern": pattern, "preview": question[:80]})
        return _blocked(question, "injection", pattern)
    try:
        return _answer(question, retriever, chat, s)
    except ContentFiltered:
        _log.warning("prompt blocked by the model guardrail", extra={"preview": question[:80]})
        return _blocked(question, "guardrail_block", "model guardrail (Prompt Shields)")


def answer_question(question: str, retriever, chat: Chat, s: Settings) -> Answer:
    with _tracer.start_as_current_span("rag.question") as span:
        answer = _screened(question, retriever, chat, s)
        llm_in, llm_out = answer.llm_tokens
        span.set_attributes({
            "rag.refused": answer.refused, "rag.refusal_reason": answer.refusal_reason, "rag.rewrote": answer.rewrote,
            "rag.citations": len(answer.citations), "rag.seconds": answer.seconds,
            "rag.tokens.in": llm_in, "rag.tokens.out": llm_out, "rag.tokens.embed": answer.embed_tokens,
        })
        return answer
