"""Chunking tests. Real-PDF tests are skipped when data/raw is absent (PDFs are not versioned)."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from asnr_rag.chunking import (
    Block,
    Chunk,
    LetterMeta,
    chunk_by_request,
    chunk_fixed,
    chunk_letter,
    detect_letter_ref,
    keep_latest_versions,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "corpus.csv"
RAW = ROOT / "data" / "raw"
META = LetterMeta("1", "FILE-REF", "01/01/2026", "Services centraux d'EDF", "Titre", "http://x")


def blocks(*texts: str) -> list[Block]:
    return [Block(1, t) for t in texts]


def test_request_chunking_keeps_constat_with_demande():
    chunks = chunk_by_request(
        blocks(
            "Inspection : INSSN-DEP-2026-0001",
            "SYNTHESE DE L’INSPECTION",
            "Résumé.",
            "I. DEMANDES A TRAITER PRIORITAIREMENT",
            "Sans objet",
            "II. AUTRES DEMANDES",
            "Surveillance des essais",
            "Un écart a été relevé.",
            "Demande II.1 : Justifier l’écart.",
            "III. CONSTATS OU OBSERVATIONS N’APPELANT PAS DE REPONSE A L’ASNR",
            "Observation III.1 : Le registre est incomplet.",
            "*",
            "Vous voudrez bien me faire part de vos remarques.",
        ),
        META,
    )
    by_id = {c.item_id: c for c in chunks if c.item_id}
    assert set(by_id) == {"II.1", "III.1"}
    assert "Un écart a été relevé" in by_id["II.1"].content
    assert by_id["II.1"].section == "II" and by_id["II.1"].item_type == "demande"
    assert by_id["III.1"].section == "III" and by_id["III.1"].item_type == "observation"
    assert all("Vous voudrez bien" not in c.content for c in chunks)
    assert all("Sans objet" not in c.content for c in chunks)
    assert {c.letter_ref for c in chunks} == {"INSSN-DEP-2026-0001"}


@pytest.mark.parametrize(
    "line, expected",
    [
        ("Demande n°II.1 : Préciser.", "II.1"),
        ("Demande n°A-1 : Préciser.", "A-1"),
        ("Demande d’action complémentaire II.3 : Clarifier.", "II.3"),
        ("Demande de compléments N°II.2 : Analyser.", "II.2"),
        ("Constat n° III.1 En application de l’article 8.", "III.1"),
        ("Sujet Observation III.2 : le PV est absent.", "III.2"),
        ("II.5. Je vous demande de transmettre la liste.", "II.5"),
    ],
)
def test_item_label_variants(line, expected):
    section = "III" if expected.startswith("III") else "II"
    heading = {
        "II": "II. AUTRES DEMANDES",
        "III": "III. CONSTATS OU OBSERVATIONS N’APPELANT PAS DE REPONSE",
    }[section]
    chunks = chunk_by_request(blocks("SYNTHESE DE L’INSPECTION", "Texte.", heading, line), META)
    assert [c.item_id for c in chunks if c.item_id] == [expected]


def test_numbered_constat_heading_is_not_an_item():
    chunks = chunk_by_request(
        blocks(
            "SYNTHESE DE L’INSPECTION",
            "Texte.",
            "II. AUTRES DEMANDES",
            "II.1 Traçabilité des décisions L’article 2.5.6 dispose que ...",
            "Demande II.1. : définir les modes de preuve.",
        ),
        META,
    )
    items = [c for c in chunks if c.item_id]
    assert len(items) == 1 and "Traçabilité" in items[0].content


def test_several_demandes_in_one_pdf_block_become_one_chunk_each():
    chunks = chunk_by_request(
        blocks(
            "SYNTHESE DE L’INSPECTION",
            "Texte.",
            "II. AUTRES DEMANDES",
            "Demande II.1 : Veiller à la traçabilité des actions. Demande II.2 Tirer le retour d’expérience. "
            "Demande II.3 : Préciser les dispositions.",
        ),
        META,
    )
    items = {c.item_id: c.content for c in chunks if c.item_id}
    assert list(items) == ["II.1", "II.2", "II.3"]
    assert "retour d’expérience" in items["II.2"] and "traçabilité" not in items["II.2"]


def test_a_demande_quoted_in_running_text_is_not_split():
    chunks = chunk_by_request(
        blocks("SYNTHESE DE L’INSPECTION", "Texte.", "II. AUTRES DEMANDES",
               "Demande II.1 : Répondre à la demande II.2 de la lettre précédente et à la Demande II.3 mentionnée plus haut."),
        META,
    )
    assert [c.item_id for c in chunks if c.item_id] == ["II.1"]


def test_unstructured_letter_falls_back_to_free_text():
    body = [Block(1, f"Paragraphe {i} " + "x" * 500) for i in range(12)]
    chunks = chunk_by_request(body, META)
    assert chunks and all(c.section == "unstructured" for c in chunks)
    assert all(len(c.content) <= 2600 for c in chunks)


def test_fixed_chunking_overlaps_and_covers_everything():
    text = "mot " * 1000
    chunks = chunk_fixed([Block(1, text)], META)
    assert len(chunks) > 3
    assert all(c.item_type == "fixed" and c.item_id == "" for c in chunks)
    assert chunks[0].content[-150:] == chunks[1].content[:150]


def test_detect_letter_ref_prefers_text_over_fallback():
    assert detect_letter_ref(blocks("N° dossier : Inspection n° INSSN-DEP-2024-0334 Références"), "X") == "INSSN-DEP-2024-0334"
    assert detect_letter_ref(blocks("rien"), "FALLBACK") == "FALLBACK"


def test_detect_letter_ref_fixes_known_typo_and_rejects_placeholders():
    assert detect_letter_ref(blocks("Objet : Inspection INSNN-DEP-2025-0359 du 24 juin"), "X") == "INSSN-DEP-2025-0359"
    courrier = blocks("Référence courrier : CODEP-DCN-2025-001722")
    assert detect_letter_ref(courrier, "INSSN-DCN-2025-0000") == "CODEP-DCN-2025-001722"
    assert detect_letter_ref(blocks("Inspection INSSN-DCN-2025-0000"), "FALLBACK") == "FALLBACK"


def test_republished_letter_keeps_latest_version_only():
    def chunk(doc_id: str, ref: str) -> Chunk:
        return Chunk(f"{doc_id}-001", doc_id, ref, "d", "s", "t", "II", "II.1", "demande", "c", 1)

    kept, dropped = keep_latest_versions([chunk("198948", "R1"), chunk("199175", "R1"), chunk("200000", "R2")])
    assert [c.doc_id for c in kept] == ["199175", "200000"] and dropped == ["198948"]


needs_corpus = pytest.mark.skipif(not (MANIFEST.exists() and RAW.exists()), reason="corpus not downloaded")


@needs_corpus
def test_every_downloaded_letter_produces_chunks_with_unique_ids():
    rows = list(csv.DictReader(MANIFEST.open(encoding="utf-8")))
    seen: set[str] = set()
    without_items = []
    for r in rows:
        pdf = RAW / f"{r['doc_id']}.pdf"
        if not pdf.exists():
            continue
        meta = LetterMeta(r["doc_id"], r["letter_ref"], r["inspection_date"], r["site"], r["title"], r["pdf_url"])
        chunks = chunk_letter(pdf, meta, "request")
        assert chunks, f"no chunk for {r['doc_id']}"
        ids = [c.chunk_id for c in chunks]
        assert len(ids) == len(set(ids)) and not seen & set(ids)
        seen.update(ids)
        if not any(c.item_id for c in chunks):
            without_items.append(r["doc_id"])
    # Known unstructured letters: 205105, 200622. A regression above this bound means a new label variant.
    assert len(without_items) <= 3, without_items
