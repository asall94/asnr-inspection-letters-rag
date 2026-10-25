"""Corrective RAG: retrieve -> grade -> (rewrite once) -> generate with system-rendered citations, or refuse."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .config import Settings
from .llm import Chat, LlmResult
from .prompts import GENERATOR_SYSTEM, GRADER_SYSTEM, REWRITE_SYSTEM
from .retrieval import Hit, RetrievalResult

REFUSAL = "Je n'ai pas trouvé d'élément dans les lettres."
CITE_RE = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")
MAX_CHARS_IN_GRADER = 2000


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
    refusal_reason: str  # "" | "low_score" | "no_result" | "no_relevant_chunk" | "model_refusal"
    query_used: str
    rewrote: bool
    hits: list[Hit]
    invalid_refs: list[int] = field(default_factory=list)  # extract numbers cited by the model that do not exist
    steps: list[Step] = field(default_factory=list)

    @property
    def uncited(self) -> bool:
        return not self.refused and not self.citations

    @property
    def seconds(self) -> float:
        return sum(s.seconds for s in self.steps)

    @property
    def prompt_tokens(self) -> int:
        return sum(s.prompt_tokens for s in self.steps)

    @property
    def completion_tokens(self) -> int:
        return sum(s.completion_tokens for s in self.steps)


def _label(hit: Hit) -> str:
    return f"{hit.item_type} {hit.item_id}" if hit.item_id else hit.item_type


def format_context(hits: list[Hit], limit: int | None = None) -> str:
    return "\n\n".join(
        f"[{i}] Lettre {h.letter_ref} - {_label(h)} ({h.site}, inspection du {h.inspection_date})\n"
        f"{h.content if limit is None else h.content[:limit]}"
        for i, h in enumerate(hits, 1)
    )


def render_citations(text: str, hits: list[Hit]) -> tuple[str, list[Citation], list[int]]:
    """Replace [n] markers by [letter, demande] taken from the index metadata: a reference cannot be invented."""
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
            out.append(f"[{h.letter_ref}, {h.item_id or 'synthèse'}]")
        return "".join(out)

    return CITE_RE.sub(label, text), cited, invalid


def _json_call(chat: Chat, model: str, system: str, user: str, effort: str, step: str, steps: list[Step]) -> dict:
    """One JSON completion, retried once if the model returns invalid JSON."""
    for attempt in (1, 2):
        r: LlmResult = chat.complete(model, system, user, effort=effort)
        try:
            data = json.loads(r.text)
            ok = isinstance(data, dict)
        except json.JSONDecodeError:
            data, ok = {}, False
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


def answer_question(question: str, retriever, chat: Chat, s: Settings) -> Answer:
    steps: list[Step] = []

    def retrieve(query: str) -> RetrievalResult:
        r = retriever.search(query)
        best = f", best={r.hits[0].score:.2f}" if r.hits else ""
        steps.append(Step("retrieve", r.embed_seconds + r.search_seconds, r.embed_tokens, 0,
                          f"{len(r.hits)} hits, filter={r.filter}{best}"))
        return r

    def refuse(reason: str, query: str, rewrote: bool, hits: list[Hit]) -> Answer:
        return Answer(question, REFUSAL, [], True, reason, query, rewrote, hits, steps=steps)

    query, rewrote = question, False
    result = retrieve(query)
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

    user = f"Question : {question}\n\nExtraits :\n{format_context(context)}"
    data = _json_call(chat, s.generator_model, GENERATOR_SYSTEM, user, s.reasoning_effort["generator"], "generate", steps)
    text, citations, invalid = render_citations(str(data.get("reponse") or REFUSAL), context)
    refused = bool(data.get("refus")) or not data
    return Answer(question, text, [] if refused else citations, refused, "model_refusal" if refused else "",
                  query, rewrote, context, invalid, steps)
