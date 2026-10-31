"""Decomposition of comparison questions: lexical trigger, verdict parsing, and the per-part CRAG flow (fakes, no Azure call)."""
from __future__ import annotations

import dataclasses
import json

import pytest

from asnr_rag.config import load_settings
from asnr_rag.crag import REFUSAL, answer_question, format_parts
from asnr_rag.decompose import looks_like_comparison, parse_parts
from asnr_rag.eval_dataset import load_questions
from asnr_rag.llm import LlmResult
from asnr_rag.prompts import DECOMPOSE_SYSTEM, GENERATOR_SYSTEM, GRADER_SYSTEM, PARTS_INSTRUCTION
from asnr_rag.retrieval import Hit, RetrievalResult

S = dataclasses.replace(load_settings(), crag_enabled=True, decompose_enabled=True, decompose_instruction=True, min_reranker_score=1.5,
                        generator_rules=True)
PARTS = ["Quelles demandes de surveillance pour ACME ?", "Quelles demandes de surveillance pour BETA ?"]


def hit(chunk, letter, item="II.1", score=2.5) -> Hit:
    return Hit(chunk, letter, item, "demande", "II", "Services centraux d'EDF", "titre", "12/06/2025", 1, f"contenu {chunk}", score)


class PerPartRetriever:
    """Returns the hits registered for the exact query text; records every (query, top_k)."""

    def __init__(self, by_query: dict[str, list[Hit]]):
        self.by_query, self.calls = by_query, []

    def search(self, query, top_k=None) -> RetrievalResult:
        self.calls.append((query, top_k))
        return RetrievalResult(query, self.by_query.get(query, []), None, True, 0.0, 0.0, 7)


class FakeChat:
    def __init__(self, decompose=None, grader=None, generator=None):
        self._by_system = {DECOMPOSE_SYSTEM: decompose, GRADER_SYSTEM: grader, GENERATOR_SYSTEM: generator}
        self.calls: list[tuple[str, str]] = []

    def complete(self, model, system, user, *, effort, max_tokens=0):
        name = {DECOMPOSE_SYSTEM: "decompose", GRADER_SYSTEM: "grade", GENERATOR_SYSTEM: "generate"}[system]
        self.calls.append((name, user))
        payload = self._by_system[system]
        return LlmResult(payload if isinstance(payload, str) else json.dumps(payload), 10, 5, 0.1)


QUESTION = "Compare les demandes de surveillance pour ACME et pour BETA."
TWO_PARTS = {"sous_questions": PARTS}
GOOD = {"reponse": "ACME doit transmettre [1]. BETA doit transmettre [2].", "refus": False}


@pytest.mark.parametrize("text", [
    "Compare les demandes pour ACME et pour BETA.",
    "Quelle différence entre la lettre A et la lettre B ?",
    "Quelles similitudes existent sur la métrologie ?",
    "Mets en regard les exigences de 2024 et de 2026.",
    "Que demande INSSN-DEP-2025-0363 et INSSN-DEP-2025-0995 ?",
])
def test_comparison_wording_or_two_letter_references_trigger(text):
    assert looks_like_comparison(text)


@pytest.mark.parametrize("text", [
    "Que demande la demande II.2 de la lettre INSSN-DEP-2025-0363 ?",
    "Quelles demandes concernent la surveillance des sous-traitants ?",
    "Quelle est la capitale de la France ?",
])
def test_other_questions_do_not_trigger(text):
    assert not looks_like_comparison(text)


def test_parts_need_two_distinct_entries_and_are_capped():
    assert parse_parts({"sous_questions": ["a", "b", "c", "d", "e"]}, 4) == ["a", "b", "c", "d"]
    assert parse_parts({"sous_questions": ["a"]}, 4) == []
    assert parse_parts({"sous_questions": ["A", "a "]}, 4) == []
    assert parse_parts({"sous_questions": []}, 4) == [] and parse_parts({}, 4) == [] and parse_parts({"sous_questions": "x"}, 4) == []


def test_trigger_rate_on_the_evaluation_set():
    qs = load_questions()
    by_type = {t: [looks_like_comparison(q.question) for q in qs if q.type == t] for t in ("lookup", "comparison", "no_answer")}
    assert all(by_type["comparison"])  # every comparison question reaches the decomposer
    assert sum(by_type["lookup"]) + sum(by_type["no_answer"]) <= 2  # almost no extra LLM call elsewhere


def test_each_part_is_retrieved_then_graded_once_and_generated_with_grouped_extracts():
    a_hit, b_hit = hit("a1", "L-A"), hit("b1", "L-B")
    retriever = PerPartRetriever({PARTS[0]: [a_hit], PARTS[1]: [b_hit]})
    chat = FakeChat(decompose=TWO_PARTS, grader={"pertinents": [1, 2]}, generator=GOOD)
    a = answer_question(QUESTION, retriever, chat, S)
    assert sorted(retriever.calls) == sorted([(PARTS[0], S.chunks_per_part), (PARTS[1], S.chunks_per_part)])
    assert [n for n, _ in chat.calls] == ["decompose", "grade", "generate"]
    assert a.parts == PARTS and not a.refused
    assert [(c.letter_ref, c.item_id) for c in a.citations] == [("L-A", "II.1"), ("L-B", "II.1")]
    generation = dict(chat.calls)["generate"]
    assert "### Sous-question 1 : " + PARTS[0] in generation and "### Sous-question 2" in generation and PARTS_INSTRUCTION in generation
    assert [h.chunk_id for h in a.retrieved] == ["a1", "b1"] and a.embed_tokens == 14


def test_instruction_can_be_switched_off():
    retriever = PerPartRetriever({PARTS[0]: [hit("a1", "L-A")], PARTS[1]: [hit("b1", "L-B")]})
    chat = FakeChat(decompose=TWO_PARTS, grader={"pertinents": [1, 2]}, generator=GOOD)
    answer_question(QUESTION, retriever, chat, dataclasses.replace(S, decompose_instruction=False))
    assert PARTS_INSTRUCTION not in dict(chat.calls)["generate"]


def test_chunk_found_for_two_parts_stays_with_the_first_and_parts_are_interleaved():
    shared, a2, b1 = hit("s", "L-A"), hit("a2", "L-A", "II.2"), hit("b1", "L-B")
    retriever = PerPartRetriever({PARTS[0]: [shared, a2], PARTS[1]: [shared, b1]})
    chat = FakeChat(decompose=TWO_PARTS, grader={"pertinents": [1, 2, 3]}, generator=GOOD)
    a = answer_question(QUESTION, retriever, chat, S)
    assert [h.chunk_id for h in a.retrieved] == ["s", "b1", "a2"]
    assert [h.chunk_id for h in a.hits] == ["s", "a2", "b1"]  # grouped by part for the generator


def test_part_without_relevant_extract_is_reported_to_the_generator():
    retriever = PerPartRetriever({PARTS[0]: [hit("a1", "L-A")], PARTS[1]: [hit("b1", "L-B")]})
    chat = FakeChat(decompose=TWO_PARTS, grader={"pertinents": [1]}, generator={"reponse": "ACME [1].", "refus": False})
    a = answer_question(QUESTION, retriever, chat, S)
    assert "(aucune lettre pertinente)" in dict(chat.calls)["generate"] and [h.chunk_id for h in a.hits] == ["a1"]


def test_nothing_relevant_or_no_result_refuses_without_generation():
    retriever = PerPartRetriever({PARTS[0]: [hit("a1", "L-A")], PARTS[1]: [hit("b1", "L-B")]})
    chat = FakeChat(decompose=TWO_PARTS, grader={"pertinents": []}, generator=GOOD)
    a = answer_question(QUESTION, retriever, chat, S)
    assert a.refused and a.refusal_reason == "no_relevant_chunk" and a.text == REFUSAL and "generate" not in [n for n, _ in chat.calls]
    empty = answer_question(QUESTION, PerPartRetriever({}), FakeChat(decompose=TWO_PARTS), S)
    assert empty.refused and empty.refusal_reason == "no_result"


def test_low_reranker_score_on_every_part_refuses_without_grading():
    retriever = PerPartRetriever({PARTS[0]: [hit("a1", "L-A", score=0.4)], PARTS[1]: [hit("b1", "L-B", score=1.0)]})
    chat = FakeChat(decompose=TWO_PARTS)
    a = answer_question(QUESTION, retriever, chat, S)
    assert a.refused and a.refusal_reason == "low_score" and [n for n, _ in chat.calls] == ["decompose"]


def test_single_part_verdict_falls_back_to_the_standard_flow():
    only = {PARTS[0]: [hit("a1", "L-A")]}
    retriever = PerPartRetriever({QUESTION: [hit("q1", "L-A")], **only})
    chat = FakeChat(decompose={"sous_questions": [PARTS[0]]}, grader={"pertinents": [1]}, generator=GOOD)
    a = answer_question(QUESTION, retriever, chat, S)
    assert retriever.calls == [(QUESTION, None)] and a.parts == [] and [n for n, _ in chat.calls] == ["decompose", "grade", "generate"]


def test_question_without_comparison_wording_costs_no_decomposer_call():
    retriever = PerPartRetriever({"Que demande la lettre X ?": [hit("q1", "L-A")]})
    chat = FakeChat(grader={"pertinents": [1]}, generator=GOOD)
    answer_question("Que demande la lettre X ?", retriever, chat, S)
    assert [n for n, _ in chat.calls] == ["grade", "generate"]


def test_switch_off_keeps_the_flat_flow():
    retriever = PerPartRetriever({QUESTION: [hit("q1", "L-A")]})
    chat = FakeChat(grader={"pertinents": [1]}, generator=GOOD)
    answer_question(QUESTION, retriever, chat, dataclasses.replace(S, decompose_enabled=False))
    assert retriever.calls == [(QUESTION, None)] and "decompose" not in [n for n, _ in chat.calls]


def test_format_parts_numbers_extracts_in_flattened_order():
    text = format_parts(PARTS, [[hit("a1", "L-A"), hit("a2", "L-A", "II.2")], []])
    assert text.index("[1]") < text.index("[2]") < text.index("### Sous-question 2") and "(aucune lettre pertinente)" in text
