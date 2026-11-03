"""CRAG control flow with fake retriever and fake LLM (no Azure call)."""
from __future__ import annotations

import dataclasses
import json

from asnr_rag.config import load_settings
from asnr_rag.crag import REFUSAL, answer_question, render_citations
from asnr_rag.llm import LlmResult
from asnr_rag.prompts import GENERATOR_SYSTEM, GRADER_SYSTEM, REWRITE_SYSTEM
from asnr_rag.retrieval import Hit, RetrievalResult

SETTINGS = dataclasses.replace(load_settings(), crag_enabled=True, min_reranker_score=1.5, generator_rules=True)


def hit(letter="INSSN-DCN-2025-0351", item="II.1", score=2.5) -> Hit:
    return Hit("c1", letter, item, "demande", "II", "Services centraux d'EDF", "titre", "12/06/2025", 1, "contenu", score)


class FakeRetriever:
    def __init__(self, *results: list[Hit], exact=False):
        self._results, self._exact, self.queries = list(results), exact, []

    def search(self, query: str, top_k=None) -> RetrievalResult:
        self.queries.append(query)
        hits = self._results[min(len(self.queries), len(self._results)) - 1]
        return RetrievalResult(query, hits, None, True, 0.0, 0.0, 0, exact_match=self._exact and bool(hits))


class FakeChat:
    def __init__(self, grader=None, rewrite=None, generator=None):
        self._by_system = {GRADER_SYSTEM: grader, REWRITE_SYSTEM: rewrite, GENERATOR_SYSTEM: generator}
        self.calls = []

    def complete(self, model, system, user, *, effort, max_tokens=0):
        self.calls.append(system)
        queue = self._by_system[system]
        payload = queue.pop(0) if isinstance(queue, list) else queue
        return LlmResult(payload if isinstance(payload, str) else json.dumps(payload), 10, 5, 0.1)


GOOD = {"reponse": "Il faut transmettre la liste [1].", "refus": False}


def names(chat):
    return [{GRADER_SYSTEM: "grade", REWRITE_SYSTEM: "rewrite", GENERATOR_SYSTEM: "generate"}[c] for c in chat.calls]


def test_relevant_chunks_lead_to_a_cited_answer():
    chat = FakeChat(grader={"pertinents": [1]}, generator=GOOD)
    a = answer_question("q", FakeRetriever([hit()]), chat, SETTINGS)
    assert not a.refused and not a.rewrote and not a.uncited
    assert [(c.letter_ref, c.item_id) for c in a.citations] == [("INSSN-DCN-2025-0351", "II.1")]
    assert "[INSSN-DCN-2025-0351, II.1]" in a.text and "[1]" not in a.text
    assert names(chat) == ["grade", "generate"]


def test_citations_come_from_metadata_and_unknown_extracts_are_reported():
    text, cited, invalid = render_citations("a [1] b [2, 7] c [9]", [hit(), hit(item="II.2")])
    assert text == "a [INSSN-DCN-2025-0351, II.1] b [INSSN-DCN-2025-0351, II.2] c "
    assert [c.item_id for c in cited] == ["II.1", "II.2"] and invalid == [7, 9]


def test_unnumbered_passage_is_cited_with_its_page():
    synthese = dataclasses.replace(hit(item=""), item_type="synthese", page=4)
    assert render_citations("x [1]", [synthese])[0] == "x [INSSN-DCN-2025-0351, synthèse p. 4]"
    section = dataclasses.replace(hit(item=""), item_type="section", page=2)
    assert render_citations("y [1]", [section])[0] == "y [INSSN-DCN-2025-0351, section p. 2]"


def test_two_unnumbered_passages_on_the_same_page_get_distinct_labels():
    """Regression: two "section p. 8" citations used to collide on one marker, and a click fetched both, ambiguously."""
    a = dataclasses.replace(hit(item=""), chunk_id="100-003", item_type="section", page=8, content="premier bloc")
    b = dataclasses.replace(hit(item=""), chunk_id="100-007", item_type="section", page=8, content="second bloc")
    text, cited, _ = render_citations("x [1] y [2]", [a, b])
    assert text == "x [INSSN-DCN-2025-0351, section p. 8 (bloc 3)] y [INSSN-DCN-2025-0351, section p. 8 (bloc 7)]"
    assert len({c.item_id for c in cited}) == 1  # both still score as the same (letter, no item) for the dev/test metrics


def test_a_lone_unnumbered_passage_keeps_the_plain_label_even_with_a_sibling_elsewhere():
    on_page_8 = dataclasses.replace(hit(item=""), chunk_id="100-003", item_type="section", page=8)
    on_page_9 = dataclasses.replace(hit(item=""), chunk_id="100-004", item_type="section", page=9)
    other_letter = dataclasses.replace(hit(letter="INSSN-DEP-2025-0001", item=""), chunk_id="200-001", item_type="section", page=8)
    text = render_citations("x [1] y [2] z [3]", [on_page_8, on_page_9, other_letter])[0]
    assert "section p. 8]" in text and "section p. 9]" in text and "(bloc" not in text  # no collision: page or letter differs


def test_generator_prompt_speaks_of_letters_and_cites_at_the_end_of_the_sentence():
    from asnr_rag.prompts import GENERATOR_SYSTEM, PARTS_INSTRUCTION

    assert "les lettres mentionnent" in GENERATOR_SYSTEM and "à la fin de la phrase ou de la puce" in GENERATOR_SYSTEM
    assert "extrait" not in GENERATOR_SYSTEM.lower() and "extrait" not in PARTS_INSTRUCTION.lower()


def test_confinement_block_leads_the_generator_prompt_and_can_be_switched_off():
    from asnr_rag.prompts import GENERATOR_BODY, GENERATOR_RULES, GENERATOR_SYSTEM, GENERATOR_SYSTEM_OPEN, generator_system

    assert GENERATOR_SYSTEM.startswith("RÈGLES ABSOLUES") and GENERATOR_SYSTEM == GENERATOR_RULES + "\n" + GENERATOR_BODY
    assert GENERATOR_SYSTEM_OPEN == GENERATOR_BODY and "RÈGLES ABSOLUES" not in GENERATOR_SYSTEM_OPEN
    assert generator_system(True) is GENERATOR_SYSTEM and generator_system(False) is GENERATOR_SYSTEM_OPEN
    assert "extrait" not in GENERATOR_RULES.lower()  # same vocabulary as the rest of the prompt


def test_the_generator_receives_the_prompt_selected_by_the_setting():
    from asnr_rag.prompts import GENERATOR_SYSTEM_OPEN

    class RecordingChat(FakeChat):
        def __init__(self):
            super().__init__(grader={"pertinents": [1]}, generator=GOOD)
            self._by_system[GENERATOR_SYSTEM_OPEN] = GOOD
            self.systems = []

        def complete(self, model, system, user, *, effort, max_tokens=0):
            self.systems.append(system)
            return super().complete(model, system, user, effort=effort, max_tokens=max_tokens)

    for rules, expected in ((True, GENERATOR_SYSTEM), (False, GENERATOR_SYSTEM_OPEN)):
        chat = RecordingChat()
        answer_question("q", FakeRetriever([hit()]), chat, dataclasses.replace(SETTINGS, generator_rules=rules))
        assert chat.systems[-1] == expected


def test_answer_without_citation_is_flagged():
    chat = FakeChat(grader={"pertinents": [1]}, generator={"reponse": "sans source", "refus": False})
    assert answer_question("q", FakeRetriever([hit()]), chat, SETTINGS).uncited


def test_nothing_relevant_rewrites_once_then_refuses():
    chat = FakeChat(grader=[{"pertinents": []}, {"pertinents": []}], rewrite={"requete": "nouvelle requete"})
    retriever = FakeRetriever([hit()], [hit()])
    a = answer_question("q", retriever, chat, SETTINGS)
    assert a.refused and a.text == REFUSAL and a.rewrote and a.refusal_reason == "no_relevant_chunk"
    assert retriever.queries == ["q", "nouvelle requete"]
    assert names(chat) == ["grade", "rewrite", "grade"]  # no generation without proof


def test_rewrite_can_rescue_the_question():
    chat = FakeChat(grader=[{"pertinents": []}, {"pertinents": [1]}], rewrite={"requete": "r"}, generator=GOOD)
    a = answer_question("q", FakeRetriever([hit()], [hit()]), chat, SETTINGS)
    assert not a.refused and a.rewrote and a.query_used == "r"


def test_low_reranker_score_refuses_without_any_llm_call():
    chat = FakeChat()
    retriever = FakeRetriever([hit(score=1.0)])
    a = answer_question("q", retriever, chat, SETTINGS)
    assert a.refused and a.refusal_reason == "low_score" and not a.rewrote
    assert chat.calls == [] and len(retriever.queries) == 1


def test_exact_letter_and_demande_match_skips_the_grader():
    chat = FakeChat(generator=GOOD)
    a = answer_question("q", FakeRetriever([hit()], exact=True), chat, SETTINGS)
    assert not a.refused and names(chat) == ["generate"]


def test_unknown_letter_filter_returns_nothing_and_refuses_without_rewrite():
    chat = FakeChat()
    a = answer_question("q", FakeRetriever([]), chat, SETTINGS)
    assert a.refused and a.refusal_reason == "no_result" and chat.calls == []


def test_crag_disabled_goes_straight_to_generation():
    chat = FakeChat(generator=GOOD)
    a = answer_question("q", FakeRetriever([hit(score=0.1)]), chat, dataclasses.replace(SETTINGS, crag_enabled=False))
    assert not a.refused and names(chat) == ["generate"]


def test_model_refusal_is_reported_without_citations():
    refusal = {"reponse": REFUSAL, "refus": True}
    a = answer_question("q", FakeRetriever([hit()]), FakeChat(grader={"pertinents": [1]}, generator=refusal), SETTINGS)
    assert a.refused and a.refusal_reason == "model_refusal" and a.citations == []


def test_invalid_json_is_retried_then_grader_fails_open():
    chat = FakeChat(grader=["pas du json", "toujours pas"], generator=GOOD)
    a = answer_question("q", FakeRetriever([hit()]), chat, SETTINGS)
    assert not a.refused and names(chat) == ["grade", "grade", "generate"]
    assert "grader_fail_open" in "".join(s.detail for s in a.steps)
