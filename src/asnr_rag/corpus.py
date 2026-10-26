"""Chunks of the whole corpus, from the manifest and the downloaded PDFs (shared by ingestion and tests)."""
from __future__ import annotations

import csv
import dataclasses
from pathlib import Path

from .chunking import Chunk, LetterMeta, chunk_letter, keep_latest_versions
from .config import ROOT

MANIFEST = ROOT / "data" / "corpus.csv"
RAW = ROOT / "data" / "raw"


def corpus_available() -> bool:
    return MANIFEST.exists() and RAW.exists() and any(RAW.glob("*.pdf"))


def load_chunks(mode: str, manifest: Path = MANIFEST, raw: Path = RAW) -> tuple[list[Chunk], list[str]]:
    """All chunks of the corpus, plus the doc_ids of older versions of republished letters (dropped)."""
    chunks: list[Chunk] = []
    for row in csv.DictReader(manifest.open(encoding="utf-8")):
        pdf = raw / f"{row['doc_id']}.pdf"
        if not pdf.exists():
            raise FileNotFoundError(f"{pdf} missing: run scripts/build_corpus.py --download")
        meta = LetterMeta(**{f.name: row[f.name] for f in dataclasses.fields(LetterMeta)})
        chunks += chunk_letter(pdf, meta, mode)
    return keep_latest_versions(chunks)
