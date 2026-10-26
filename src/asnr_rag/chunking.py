"""Letter -> chunks. Two modes: `fixed` (naive baseline) and `request` (one chunk per demande/observation)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .extract import Block, extract_blocks

REF_RE = re.compile(
    r"\b((?:INS[A-Z]{2}|CODEP)[ -][A-Z]{3}[ -]\d{4}[ -]\d{4,6}|INSSN[ -]\d{4}[ -]\d{4})\b"
)
SECTION_RE = re.compile(r"^(?:(?P<roman>III|II|I)\.|(?P<letter>[ABC])\.)\s+(?P<title>\S.*)$")
REF_PREFIXES = {"INSSN", "INSNP", "CODEP"}
REF_TYPO_FIXES = {"INSNN": "INSSN"}  # typo present in the text of one published letter
COURRIER_RE = re.compile(r"R[ée]f[ée]rence courrier\s*:\s*(CODEP-[A-Z]{3}-\d{4}-\d{4,6})")
SECTION_TITLE_RE = re.compile(r"demande|constat|observation|compl[ée]ment", re.IGNORECASE)
ITEM_RE = re.compile(
    r"(?P<kind>Demande|Observation|Constat)(?P<qual>[^:.\d\n]{0,60}?)\s*(?:n\s*[°o]\s*)?"
    r"(?P<id>(?:III|II|I)\.\d+|[A-C]\s*-\s*\d+|\d+)(?P<colon>\s*:)?",
    re.IGNORECASE,
)
# "II.5. Je vous demande de ..." : numbered item without a "Demande" label.
BARE_ITEM_RE = re.compile(
    r"^(?P<id>(?:III|II|I)\.\d+)\.?\s+(?:Je vous demande|Il vous est demand[ée]|Vous (?:voudrez|devrez)|Merci de)",
    re.IGNORECASE,
)
SYNTHESE_RE = re.compile(r"^SYNTH[ÈE]SE\b", re.IGNORECASE)
END_RE = re.compile(
    r"^(?:\*|⁂|Vous voudrez bien me faire part|Je vous prie d.agr[ée]er)", re.IGNORECASE
)
NO_CONTENT_RE = re.compile(r"^(?:sans objet|néant|/)\.?$", re.IGNORECASE)
SENTENCE_END_RE = re.compile(r"[.;:?!)»]\s*$")
_SENTENCE_ENDS = ".;:?!)»"
MAX_FREE_TEXT_CHARS = 1800
MAX_CONTEXT_CHARS = 2500
FIXED_SIZE, FIXED_OVERLAP = 1000, 150


@dataclass
class LetterMeta:
    doc_id: str
    letter_ref: str
    inspection_date: str
    site: str
    title: str
    pdf_url: str


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    letter_ref: str
    inspection_date: str
    site: str
    title: str
    section: str  # "synthese" | "I" | "II" | "III" | "A" | "B" | "C" | "unstructured" | "full"
    item_id: str  # "II.1", "A-1"; empty when the chunk is not a numbered item
    item_type: str  # "demande" | "observation" | "constat" | "synthese" | "section" | "fixed"
    content: str
    page: int

    @property
    def embed_text(self) -> str:
        return f"{self.letter_ref} - {self.title}\n{self.content}"

    def to_dict(self) -> dict:
        return {**asdict(self), "embed_text": self.embed_text}


def _clean_ref(raw: str) -> str:
    ref = re.sub(r"\s+", "-", raw.strip())
    prefix, _, rest = ref.partition("-")
    return f"{REF_TYPO_FIXES.get(prefix, prefix)}-{rest}"


def _is_valid_ref(ref: str) -> bool:
    return ref.split("-", 1)[0] in REF_PREFIXES and not ref.endswith("-0000")


def detect_letter_ref(blocks: list[Block], fallback: str) -> str:
    """Ref written in the letter body (inspection ref, else courrier ref); filenames are unreliable."""
    for b in blocks[:15]:
        m = re.search(r"Inspection\s*(?:n\s*[°o]\s*)?:?\s*", b.text)
        if m and (ref := REF_RE.search(b.text[m.end():])):
            cleaned = _clean_ref(ref.group(1))
            if _is_valid_ref(cleaned):
                return cleaned
    for b in blocks[:15]:
        if m := COURRIER_RE.search(b.text):
            return m.group(1)
    return fallback


def keep_latest_versions(chunks: list[Chunk]) -> tuple[list[Chunk], list[str]]:
    """A letter republished under the same ref keeps its most recent doc_id (highest site id)."""
    latest: dict[str, int] = {}
    for c in chunks:
        latest[c.letter_ref] = max(latest.get(c.letter_ref, 0), int(c.doc_id))
    dropped = sorted({c.doc_id for c in chunks if int(c.doc_id) != latest[c.letter_ref]})
    return [c for c in chunks if int(c.doc_id) == latest[c.letter_ref]], dropped


class _Item:
    def __init__(self, item_id: str, kind: str) -> None:
        self.item_id, self.kind = item_id, kind


def _find_item(text: str, section: str) -> _Item | None:
    m = ITEM_RE.search(text)
    if m and (m.start() == 0 or text[m.start()].isupper()):
        raw_id = re.sub(r"\s+", "", m.group("id")).upper()
        if raw_id.isdigit() and not m.group("colon"):
            return None  # a bare number only counts as an item id when followed by a colon
        return _Item(raw_id, m.group("kind").lower())
    b = BARE_ITEM_RE.match(text)
    if b:
        return _Item(b.group("id"), "observation" if b.group("id").startswith("III") else "demande")
    return None


def _is_section_heading(text: str) -> re.Match | None:
    m = SECTION_RE.match(text)
    if m and (m.group("title").isupper() or SECTION_TITLE_RE.search(m.group("title"))):
        return m
    return None


def split_inline_items(blocks: list[Block]) -> list[Block]:
    """A PDF block can hold several demandes ("... définies. Demande II.2 Tirer ..."): one block per item."""
    out: list[Block] = []
    for b in blocks:
        cuts = [
            m.start()
            for m in ITEM_RE.finditer(b.text)
            if m.start() > 0
            and b.text[m.start()].isupper()
            and b.text[:m.start()].rstrip()[-1:] in _SENTENCE_ENDS
            and (not m.group("id").isdigit() or m.group("colon"))
        ]
        bounds = [0, *cuts, len(b.text)]
        out.extend(Block(b.page, b.text[a:z].strip()) for a, z in zip(bounds, bounds[1:]))
    return out


class _Builder:
    def __init__(self, meta: LetterMeta, ref: str) -> None:
        self.meta, self.ref, self.chunks = meta, ref, []

    def add(self, section: str, item_id: str, item_type: str, content: str, page: int) -> None:
        m = self.meta
        self.chunks.append(Chunk(
            chunk_id=f"{m.doc_id}-{len(self.chunks) + 1:03d}", doc_id=m.doc_id, letter_ref=self.ref,
            inspection_date=m.inspection_date, site=m.site, title=m.title, section=section,
            item_id=item_id, item_type=item_type, content=content, page=page,
        ))

    def add_free_text(self, section: str, parts: list[Block]) -> None:
        """Unnumbered text (synthesis, sections without numbered items), split at block boundaries."""
        parts = [p for p in parts if not NO_CONTENT_RE.match(p.text)]
        if not parts:
            return
        kind = "synthese" if section == "synthese" else "section"
        buf, size, page = [], 0, parts[0].page
        for p in parts:
            if buf and size + len(p.text) > MAX_FREE_TEXT_CHARS:
                self.add(section, "", kind, " ".join(buf), page)
                buf, size, page = [], 0, p.page
            buf.append(p.text)
            size += len(p.text) + 1
        self.add(section, "", kind, " ".join(buf), page)


def chunk_by_request(blocks: list[Block], meta: LetterMeta) -> list[Chunk]:
    out = _Builder(meta, detect_letter_ref(blocks, meta.letter_ref))
    blocks = split_inline_items(blocks)
    section, started = "synthese", False
    pending: list[Block] = []

    def flush() -> None:
        out.add_free_text(section, pending)
        pending.clear()

    i = 0
    while i < len(blocks):
        b = blocks[i]
        if section != "synthese" and END_RE.match(b.text):
            break
        if SYNTHESE_RE.match(b.text):
            started = True
        elif (sm := _is_section_heading(b.text)) is not None:
            flush()
            section, started = sm.group("roman") or sm.group("letter"), True
            i += 1
            continue
        elif not started:
            i += 1  # letter header, references, salutation
            continue

        item = _find_item(b.text, section) if section != "synthese" else None
        if item is None:
            pending.append(b)
            i += 1
            continue

        # Blocks since the previous item/heading are the constat that motivates this item.
        text = b.text
        j = i
        while not SENTENCE_END_RE.search(blocks[j].text) and j + 1 < len(blocks):
            nxt = blocks[j + 1].text
            if _is_section_heading(nxt) or _find_item(nxt, section) or END_RE.match(nxt):
                break
            j += 1
            text += " " + nxt
        # Keep the nearest constat as context; older text stays searchable as a section chunk.
        size, keep = 0, len(pending)
        while keep > 0 and size + len(pending[keep - 1].text) <= MAX_CONTEXT_CHARS:
            keep -= 1
            size += len(pending[keep].text)
        out.add_free_text(section, pending[:keep])
        context = " ".join(p.text for p in pending[keep:])
        pending.clear()
        out.add(section, item.item_id, item.kind, f"{context} {text}".strip(), b.page)
        i = j + 1

    flush()
    if not out.chunks:
        # Letters with no I/II/III structure at all: keep the body as size-bounded free text.
        body = [b for b in blocks[5:] if not b.text.startswith("Modalités d")]
        out.add_free_text("unstructured", body)
    return out.chunks


def chunk_fixed(blocks: list[Block], meta: LetterMeta) -> list[Chunk]:
    out = _Builder(meta, detect_letter_ref(blocks, meta.letter_ref))
    text = " ".join(b.text for b in blocks)
    start = 0
    while start < len(text):
        out.add("full", "", "fixed", text[start:start + FIXED_SIZE], 1)
        if start + FIXED_SIZE >= len(text):
            break
        start += FIXED_SIZE - FIXED_OVERLAP
    return out.chunks


def chunk_letter(pdf_path: str | Path, meta: LetterMeta, mode: str = "request") -> list[Chunk]:
    blocks = extract_blocks(pdf_path)
    if mode == "fixed":
        return chunk_fixed(blocks, meta)
    if mode == "request":
        return chunk_by_request(blocks, meta)
    raise ValueError(f"Unknown chunking mode: {mode}")
