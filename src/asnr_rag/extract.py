"""PDF -> ordered text blocks, with page headers/footers removed."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import fitz  # PyMuPDF

# Running header/footer lines repeated on every page of an ASNR letter.
_NOISE = re.compile(
    r"^(?:"
    r"R[ÉE]PUBLIQUE FRAN[ÇC]AISE"
    r"|Version\s+[\d.]+"
    r"|\d+\s*/\s*\d+"
    r"|T[ée]l(?:[ée]phone)?\s*\.?\s*:.*"
    r"|Courriel\s*:.*"
    r"|\d+\s+(?:bd|boulevard|rue|avenue|place)\b.*"
    r")\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Block:
    page: int
    text: str


def _clean(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and not _NOISE.match(ln)]
    # Re-join hard-wrapped lines; a trailing hyphen is kept (compound words are common).
    return re.sub(r"[ \t]+", " ", " ".join(lines)).strip()


def extract_blocks(pdf_path: str | Path) -> list[Block]:
    blocks: list[Block] = []
    with fitz.open(pdf_path) as doc:
        for page in doc:
            for x0, y0, x1, y1, text, _no, kind in page.get_text("blocks", sort=True):
                if kind != 0:  # image block
                    continue
                cleaned = _clean(text)
                if cleaned:
                    blocks.append(Block(page.number + 1, cleaned))
    return blocks
