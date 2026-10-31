"""Build site/glossary.json: the acronyms that the letters define themselves (see asnr_rag.glossary).

Usage:
    python scripts/build_glossary.py        # reads data/raw/<doc_id>.pdf listed in data/corpus.csv
Printed: the entries kept and the acronyms rejected because the letters give competing definitions.
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.config import ROOT  # noqa: E402
from asnr_rag.extract import extract_blocks  # noqa: E402
from asnr_rag.glossary import Definition, consolidate, find_definitions  # noqa: E402

OUT = ROOT / "site" / "glossary.json"


def main() -> None:
    with (ROOT / "data" / "corpus.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    definitions: list[Definition] = []
    scanned = 0
    for row in rows:
        pdf = ROOT / "data" / "raw" / f"{row['doc_id']}.pdf"
        if not pdf.exists():
            continue
        scanned += 1
        pages: dict[int, list[str]] = defaultdict(list)
        for block in extract_blocks(pdf):
            pages[block.page].append(block.text)
        for page, texts in pages.items():
            definitions += find_definitions(" ".join(texts), row["letter_ref"], page)
    if not scanned:
        sys.exit("data/raw/ is empty: run scripts/build_corpus.py --download first")
    entries, rejected = consolidate(definitions)
    OUT.write_text(json.dumps({"letters_scanned": scanned, "entries": entries}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{scanned} letters scanned, {len(definitions)} definitions found, {len(entries)} acronyms kept -> {OUT.relative_to(ROOT)}")
    for e in entries:
        print(f"  {e['acronym']:<7} {e['letters']:>3} lettres  {e['definition']}  [{e['source']['letter']} p. {e['source']['page']}]")
    for acronym, variants in rejected.items():
        print(f"  rejected {acronym}: {variants}")


if __name__ == "__main__":
    main()
