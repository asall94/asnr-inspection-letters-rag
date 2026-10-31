"""Glossary of acronyms defined by the letters: spelling check, definition patterns, agreement between letters, real letters."""
from __future__ import annotations

import csv
import json
import re

import pytest

from asnr_rag.config import ROOT
from asnr_rag.glossary import Definition, consolidate, find_definitions, fold, spells


def words(text: str) -> tuple[str, ...]:
    return tuple(fold(w) for w in re.findall(r"[^\W\d_]+", text))


@pytest.mark.parametrize("phrase, acronym", [
    ("activités importantes pour la protection", "AIP"),  # 'pour' counts or is skipped, as the acronym needs
    ("corrosion sous contrainte", "CSC"),  # 'sous' is part of the acronym
    ("Direction de la qualité industrielle", "DQI"),
    ("Procès-Verbaux", "PV"),
    ("Autorité de sûreté nucléaire et de radioprotection", "ASNR"),
])
def test_a_phrase_spells_its_acronym_with_small_words_optional(phrase, acronym):
    assert spells(words(phrase), acronym)


@pytest.mark.parametrize("phrase, acronym", [
    ("système d'injection de sécurité", "RIS"),  # the letters do not match
    ("de la direction technique", "DT"),  # starts with a small word
    ("direction technique de", "DT"),  # ends with a small word
    ("direction technique générale", "DT"),  # more words than letters
])
def test_a_phrase_that_does_not_spell_the_acronym_is_refused(phrase, acronym):
    assert not spells(words(phrase), acronym)


def one(text: str) -> list[tuple[str, str]]:
    return [(d.acronym, d.text) for d in find_definitions(text, "L1", 2)]


def test_phrase_then_acronym_in_parentheses_takes_the_shortest_spelling_phrase():
    assert one("Les activités importantes pour la protection (AIP) sont définies.") == [("AIP", "activités importantes pour la protection")]
    assert one("des Contrôles Techniques (CT) et") == [("CT", "Contrôles Techniques")]
    assert one("ci-après (« CT »)") == []  # nothing to spell


def test_a_complement_introduced_by_a_small_word_can_follow_the_spelled_words():
    assert one("fournisseur d’éléments importants pour la protection des intérêts (EIP) du site") == [
        ("EIP", "éléments importants pour la protection des intérêts")]
    assert one("la prévention du risque de contrefaçon, falsification ou suspicion de fraude (CFS) est") == [
        ("CFS", "contrefaçon, falsification ou suspicion de fraude")]
    assert one("le plan de surveillance renforcée du fournisseur actuel (PSR)") == [  # 'du' opens a complement of the long form
        ("PSR", "plan de surveillance renforcée du fournisseur actuel")]
    assert one("le plan de surveillance renforcée fournisseur actuel (PSR)") == []  # trailing words without a small word


def test_footnote_markers_and_quotes_around_the_acronym_are_ignored():
    assert one("éléments importants pour la protection (EIP1)") == [("EIP", "éléments importants pour la protection")]
    assert one("la corrosion sous contrainte (« CSC »)") == [("CSC", "corrosion sous contrainte")]


def test_acronym_first_and_listed_definitions():
    assert one("Le CNPE (centre nucléaire de production d’électricité) de Golfech") == [("CNPE", "centre nucléaire de production d’électricité")]
    assert one("Glossaire. FAS : fiche d’action de surveillance") == [("FAS", "fiche d’action de surveillance")]


def test_references_digits_and_capitals_never_become_a_definition():
    assert one("le dossier de référence [3] (DR)") == [("DR", "dossier de référence")]  # a reference mark after the phrase is not part of it
    assert one("le dossier [3] de référence (DR)") == []  # a reference mark inside the phrase is
    assert one("DIRECTION QUALITÉ INDUSTRIELLE (DQI)") == []  # all capitals read badly in a tooltip


def d(acronym, text, letter, page=1):
    return Definition(acronym, text, letter, page)


def test_wordings_of_one_definition_count_together_and_the_most_frequent_is_shown():
    defs = [d("CNPE", "centre nucléaire de production d’électricité", "A"), d("CNPE", "centre nucléaire de production d’électricité", "B"),
            d("CNPE", "centre nucléaire de production électrique", "C"), d("CNPE", "centrales nucléaires de production d’électricité", "D")]
    entries, rejected = consolidate(defs)
    assert not rejected and entries[0]["definition"] == "centre nucléaire de production d’électricité" and entries[0]["letters"] == 4


def test_an_acronym_with_competing_meanings_is_rejected():
    defs = [d("DT", "direction technique", "A"), d("DT", "direction technique", "B"), d("DT", "disposition transitoire", "C"),
            d("DT", "demande de travaux", "D")]
    entries, rejected = consolidate(defs)
    assert entries == [] and set(rejected) == {"DT"}


def test_a_clear_majority_is_kept_with_its_letter_count():
    defs = [d("FCE", "fiche de constat d’écart", f"L{i}") for i in range(8)] + [d("FCE", "fiche de communication EDF", "X")]
    entries, _ = consolidate(defs)
    assert entries[0]["definition"] == "fiche de constat d’écart" and entries[0]["letters"] == 8
    two_against_one = [d("FCE", "fiche de constat d’écart", f"L{i}") for i in range(2)] + [d("FCE", "fiche de communication EDF", "X")]
    assert consolidate(two_against_one)[0] == []


def test_the_source_is_a_clean_letter_reference_and_the_first_page_in_order():
    defs = [d("CTC", "Contrôle Technique et Challenge", "INSSN-DCN-2024-0300-(003)", 4), d("CTC", "Contrôle Technique et Challenge", "INSSN-DCN-2024-0300", 9),
            d("CTC", "Contrôle Technique et Challenge", "INSSN-DCN-2024-0300", 5)]
    source = consolidate(defs)[0][0]["source"]
    assert source == {"letter": "INSSN-DCN-2024-0300", "page": 5}


GLOSSARY = ROOT / "site" / "glossary.json"


def test_the_published_glossary_is_consistent():
    data = json.loads(GLOSSARY.read_text(encoding="utf-8"))
    entries = data["entries"]
    assert len(entries) >= 100 and [e["acronym"] for e in entries] == sorted(e["acronym"] for e in entries)
    for e in entries:
        assert re.fullmatch(r"[A-Z]{2,8}", e["acronym"]) and e["letters"] >= 1 and e["source"]["page"] >= 1
        w = words(e["definition"])  # the first words spell the acronym; a short complement may follow ("des intérêts", "de fraude")
        assert any(spells(w[:m], e["acronym"]) for m in range(2, len(w) + 1)), e
        assert not e["definition"].isupper() and not re.search(r"[\d\[\](){}«»\"“”:;]", e["definition"])
    by = {e["acronym"]: e for e in entries}
    assert by["AIP"]["definition"] == "activités importantes pour la protection" and by["AIP"]["letters"] >= 50


@pytest.mark.skipif(not (ROOT / "data" / "raw").exists(), reason="data/raw/ (the letters) is absent")
def test_every_entry_is_written_in_its_letter_on_its_page():
    from asnr_rag.extract import extract_blocks

    with (ROOT / "data" / "corpus.csv").open(encoding="utf-8") as handle:
        doc_by_letter = {}
        for row in csv.DictReader(handle):
            doc_by_letter.setdefault(row["letter_ref"], []).append(row["doc_id"])
    entries = json.loads(GLOSSARY.read_text(encoding="utf-8"))["entries"]
    pages: dict[str, dict[int, str]] = {}
    for e in entries:
        letter = e["source"]["letter"]
        if letter not in pages:
            texts: dict[int, list[str]] = {}
            for doc in doc_by_letter[letter]:
                for block in extract_blocks(ROOT / "data" / "raw" / f"{doc}.pdf"):
                    texts.setdefault(block.page, []).append(block.text)
            pages[letter] = {p: " ".join(" ".join(t).split()) for p, t in texts.items()}
        page_text = pages[letter][e["source"]["page"]]
        assert " ".join(e["definition"].split()) in page_text and re.search(rf"\b{e['acronym']}\d?\b", page_text), e
