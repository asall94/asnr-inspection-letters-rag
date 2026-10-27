"""LLM judge: verdict parsing, scores and independence guard (a fake chat replaces the model)."""
from __future__ import annotations

import dataclasses
import json

import pytest

from asnr_rag.config import load_settings
from asnr_rag.evaluation import QuestionResult, judge_cost_usd, judge_results, summarize
from asnr_rag.eval_dataset import Question
from asnr_rag.judge import check_independent, judge_correctness, judge_faithfulness
from asnr_rag.llm import LlmResult


class FakeChat:
    def __init__(self, *payloads: str) -> None:
        self.payloads, self.calls = list(payloads), 0

    def complete(self, model, system, user, *, effort, max_tokens=2000) -> LlmResult:
        self.calls += 1
        return LlmResult(self.payloads.pop(0), 100, 20, 0.0)


S = load_settings()


def test_faithfulness_is_the_share_of_supported_claims():
    chat = FakeChat(json.dumps({"affirmations": [{"texte": "a", "soutenue": True}, {"texte": "b", "soutenue": False}]}))
    f = judge_faithfulness("réponse", "extraits", chat, S)
    assert f.score == 0.5 and f.unsupported == ("b",) and f.tokens == (100, 20)


def test_correctness_counts_present_facts_and_contradictions():
    chat = FakeChat(json.dumps({"faits": [{"fait": "x", "statut": "present"}, {"fait": "y", "statut": "contredit"},
                                          {"fait": "z", "statut": "absent"}, {"fait": "w", "statut": "present"}]}))
    c = judge_correctness("q", "ref", "rép", chat, S)
    assert c.coverage == 0.5 and c.contradicted and c.missing == ("y", "z")


def test_invalid_json_is_retried_once_then_gives_no_score():
    chat = FakeChat("pas du json", "{}")
    assert judge_faithfulness("r", "c", chat, S).score is None and chat.calls == 2


def test_the_judge_must_differ_from_the_generator():
    assert S.judge_model not in (S.generator_model, S.grader_model)
    check_independent(S)
    with pytest.raises(ValueError):
        check_independent(dataclasses.replace(S, judge_model=S.generator_model))


def question(qid: str, qtype: str) -> Question:
    expected = () if qtype == "no_answer" else (("L1", "II.1"),)
    return Question(qid, qtype, "question ?", expected, "référence [L1, II.1]")


def test_refusals_score_zero_correctness_and_skip_the_judge_calls():
    answered = QuestionResult("A", "lookup", refused=False, answer="rép", context="ctx")
    refused = QuestionResult("B", "lookup", refused=True)
    chat = FakeChat(json.dumps({"affirmations": [{"texte": "a", "soutenue": True}]}),
                    json.dumps({"faits": [{"fait": "x", "statut": "present"}]}))
    judge_results([answered, refused], [question("A", "lookup"), question("B", "lookup")], chat, S)
    assert (answered.faithfulness, answered.coverage, answered.contradicted) == (1.0, 1.0, False)
    assert (refused.faithfulness, refused.coverage) == (None, 0.0) and chat.calls == 2
    summary = summarize([answered, refused])["all"]
    assert summary["coverage"] == 0.5 and summary["correct_full"] == 0.5 and summary["faithfulness"] == 1.0


def test_unanswerable_questions_only_get_faithfulness():
    answered = QuestionResult("N", "no_answer", refused=False, answer="rép", context="ctx")
    judge_results([answered], [question("N", "no_answer")], FakeChat(json.dumps({"affirmations": [{"texte": "a", "soutenue": False}]})), S)
    assert answered.faithfulness == 0.0 and answered.coverage is None


def test_judge_cost_uses_the_judge_price():
    r = QuestionResult("A", "lookup", judge_in=1_000_000, judge_out=100_000)
    assert judge_cost_usd([r], S) == pytest.approx(2.0 + 1.0)
