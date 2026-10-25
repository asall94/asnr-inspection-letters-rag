"""Build the corpus manifest from the ASNR listing and download the PDFs.

Usage:
    python scripts/build_corpus.py                 # manifest only
    python scripts/build_corpus.py --download      # manifest + PDFs

PDFs are written to data/raw (git-ignored). Only data/corpus.csv is versioned.
Respects the site's robots.txt Crawl-delay (10 s).
"""
from __future__ import annotations

import argparse
import csv
import re
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://reglementation-controle.asnr.fr"
LIST_URL = (
    f"{BASE}/controle/actualites-du-controle/installations-nucleaires/"
    "lettres-de-suite-d-inspection-des-installations-nucleaires"
)
PARAMS = {
    "publication_date_year[from]": 2024,
    "publication_date_year[to]": 2026,
    "nuclear_installation_name[]": "Services centraux d'EDF",
}
USER_AGENT = "asnr-rag-portfolio/0.1 (research; contact: see repository README)"
CRAWL_DELAY_S = 10

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
MANIFEST = ROOT / "data" / "corpus.csv"
FIELDS = ["doc_id", "letter_ref", "inspection_date", "site", "title", "pdf_url", "filename", "size_ko"]


def doc_id_from_url(url: str) -> str:
    """Unique site-side download id (/content/download/<id>/...); filenames are not unique."""
    m = re.search(r"/content/download/(\d+)/", url)
    if not m:
        raise ValueError(f"Unexpected PDF URL: {url}")
    return m.group(1)


def normalize_ref(filename: str) -> str:
    """INSSN 2026-0985.pdf -> INSSN-2026-0985 (provisional: the authoritative ref is re-read from the PDF text)."""
    stem = re.sub(r"\.pdf$", "", filename, flags=re.I)
    return re.sub(r"\s+", "-", stem.strip())


def parse_page(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for art in soup.select("article.Teaser"):
        link = art.select_one("a.Download")
        if link is None:
            continue
        filename = link.select_one(".Download-label").get_text(strip=True)
        size = re.search(r"([\d.,]+)\s*Ko", link.select_one(".Download-info").get_text(" ", strip=True))
        rows.append(
            {
                "doc_id": doc_id_from_url(link["href"]),
                "letter_ref": normalize_ref(filename),
                "inspection_date": art.select_one(".Teaser-date").get_text(" ", strip=True).removeprefix("Inspection du "),
                "site": art.select_one(".Tooltip-title").get_text(strip=True),
                "title": art.select_one(".Teaser-title").get_text(" ", strip=True),
                "pdf_url": urljoin(BASE, link["href"]),
                "filename": filename,
                "size_ko": size.group(1).replace(",", ".") if size else "",
            }
        )
    return rows


def build_manifest(session: requests.Session) -> list[dict]:
    rows: list[dict] = []
    page = 1
    last_page = 1
    while page <= last_page:
        resp = session.get(LIST_URL, params={**PARAMS, "page": page}, timeout=30)
        resp.raise_for_status()
        batch = parse_page(resp.text)
        if not batch:
            break
        rows.extend(batch)
        last_page = max([last_page, *(int(m) for m in re.findall(r"[?&;]page=(\d+)", resp.text))])
        print(f"page {page}/{last_page}: {len(batch)} letters")
        page += 1
        if page <= last_page:
            time.sleep(CRAWL_DELAY_S)

    seen, unique = set(), []
    for r in rows:
        if r["doc_id"] not in seen:
            seen.add(r["doc_id"])
            unique.append(r)
    return unique


def download(session: requests.Session, rows: list[dict]) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for i, r in enumerate(rows, 1):
        target = RAW_DIR / f"{r['doc_id']}.pdf"
        if target.exists() and target.stat().st_size > 0:
            continue
        resp = session.get(r["pdf_url"], timeout=60)
        resp.raise_for_status()
        if not resp.content.startswith(b"%PDF"):
            raise ValueError(f"Not a PDF: {r['pdf_url']}")
        target.write_bytes(resp.content)
        print(f"[{i}/{len(rows)}] {target.name}")
        time.sleep(CRAWL_DELAY_S)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true", help="also download the PDFs")
    args = ap.parse_args()

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    rows = build_manifest(session)
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} letters -> {MANIFEST}")

    if args.download:
        download(session, rows)


if __name__ == "__main__":
    main()
