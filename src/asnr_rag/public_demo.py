"""Public demo gate: validation, per-visitor daily cap, one call to the Foundry agent, and lookup of the sources behind an answer.

Foundry endpoints need an Entra identity, so anonymous visitors reach the agent through this gate (an Azure Function with its
own managed identity). A visitor is counted through a salted hash of their address that changes every day; no question and no
address is stored. When the cap or the service is unavailable the page falls back to its recorded examples.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import json
import random
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, Protocol

from .guard import GUARD_REFUSAL, detect_injection

MIN_QUESTION_CHARS = 3
MAX_BODY_BYTES = 4096
UNKNOWN_VISITOR = "unknown"
SOURCE_LOOKUPS_PER_VISITOR = 100  # per day: clicking sources is cheap, this only bounds scripted use
SOURCE_PASSAGES = 3
SOURCE_TEXT_CHARS = 6000
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_PORT = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3}):\d+$")
_BRACKET_V6 = re.compile(r"^\[([0-9a-fA-F:]+)\](?::\d+)?$")

LETTER = re.compile(r"[A-Z0-9][A-Z0-9-]{4,39}")
ITEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,11}")
UNNUMBERED = re.compile(r"(synthèse|section|extrait) p\. (\d{1,3}) \(bloc (\d{1,4})\)")
UNNUMBERED_WORDS = frozenset({"synthèse", "section", "extrait"})
UNNUMBERED_TYPES = {"synthèse": "synthese", "section": "section", "extrait": "fixed"}
CITATION = re.compile(r"\[([^\[\],]+),([^\[\],]+)\]")


def plural(n: int, one: str, many: str) -> str:
    """`1 question`, `5 questions`: French keeps the singular for 0 and 1."""
    return f"{n} {one if n < 2 else many}"


@dataclass(frozen=True)
class Limits:
    per_user: int = 5
    max_chars: int = 400
    enabled: bool = True

    @property
    def live(self) -> bool:
        return self.enabled and self.per_user > 0


def _positive_int(raw: str | None, default: int) -> int:
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return value if value >= 0 else default


def load_limits(environ: Mapping[str, str]) -> Limits:
    """Limits from PUBLIC_* settings; a missing or invalid value keeps its default."""
    base = Limits()
    return Limits(
        per_user=_positive_int(environ.get("PUBLIC_MAX_QUESTIONS_PER_USER"), base.per_user),
        max_chars=max(_positive_int(environ.get("PUBLIC_MAX_QUESTION_CHARS"), base.max_chars), MIN_QUESTION_CHARS),
        enabled=str(environ.get("PUBLIC_DEMO_ENABLED", "true")).strip().lower() not in ("false", "0", "no", "off"),
    )


def message(state: str, limits: Limits) -> str:
    if state == "limit_user":
        return (f"Vous avez atteint la limite de {plural(limits.per_user, 'question', 'questions')} par jour. "
                "Les exemples restent disponibles ; un accès complet est possible sur invitation.")
    return {
        "disabled": "La démonstration en direct est suspendue. Les exemples restent disponibles.",
        "unavailable": "L'assistant ne répond pas pour le moment. Les exemples restent disponibles ; réessayez plus tard.",
        "invalid": f"Question invalide : entre {MIN_QUESTION_CHARS} et {limits.max_chars} caractères.",
        "too_large": "Requête trop volumineuse.",
        "bad_source": "Source inconnue.",
    }.get(state, "")


def today(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).date().isoformat()


def client_ip(forwarded_for: str | None) -> str:
    """Address added by Azure's front end: the rightmost entry (earlier entries are client-controlled), without its port."""
    entries = [e.strip() for e in (forwarded_for or "").split(",") if e.strip()]
    if not entries:
        return UNKNOWN_VISITOR
    last = entries[-1]
    if m := _PORT.match(last):
        return m.group(1)
    if m := _BRACKET_V6.match(last):
        return m.group(1)
    return last


def visitor_key(ip: str, day: str, salt: str) -> str:
    """Salted daily hash: it counts a visitor within one day and links nothing across days."""
    return hmac.new(salt.encode(), f"{day}|{ip}".encode(), hashlib.sha256).hexdigest()[:24]


def clean_question(raw: object, max_chars: int) -> str | None:
    if not isinstance(raw, str):
        return None
    text = re.sub(r"\s+", " ", _CONTROL.sub(" ", raw)).strip()
    return text if MIN_QUESTION_CHARS <= len(text) <= max_chars else None


class Counters(Protocol):
    def usage(self, day: str, visitor: str) -> int: ...
    def reserve(self, day: str, visitor: str, per_user: int) -> str | None:
        """Count one use; None when accepted, "limit_user" when the visitor reached the cap."""
    def release(self, day: str, visitor: str) -> None: ...


class InMemoryCounters:
    def __init__(self) -> None:
        self.visitors: dict[tuple[str, str], int] = {}

    def usage(self, day: str, visitor: str) -> int:
        return self.visitors.get((day, visitor), 0)

    def reserve(self, day: str, visitor: str, per_user: int) -> str | None:
        if self.usage(day, visitor) >= per_user:
            return "limit_user"
        self.visitors[(day, visitor)] = self.usage(day, visitor) + 1
        return None

    def release(self, day: str, visitor: str) -> None:
        self.visitors[(day, visitor)] = max(self.usage(day, visitor) - 1, 0)


class TableCounters:
    """One Azure Table row per visitor and day, changed with the row's ETag: atomic without a lock and with no ceiling on the
    number of visitors (rows are independent, so there is no shared entity to outgrow or to contend for)."""

    ATTEMPTS = 8

    def __init__(self, table) -> None:
        self._table = table

    def usage(self, day: str, visitor: str) -> int:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            return int(self._table.get_entity(partition_key=day, row_key=visitor).get("count", 0))
        except ResourceNotFoundError:
            return 0

    def _change(self, day: str, visitor: str, decide: Callable[[int], tuple[str | None, int]]) -> str | None:
        """decide(count) -> (refusal, new_count); the new count is written only if nobody wrote the row in between."""
        from azure.core import MatchConditions
        from azure.core.exceptions import ResourceExistsError, ResourceModifiedError, ResourceNotFoundError
        from azure.data.tables import UpdateMode

        for attempt in range(self.ATTEMPTS):
            try:
                entity = self._table.get_entity(partition_key=day, row_key=visitor)
            except ResourceNotFoundError:
                refusal, new = decide(0)
                if refusal or new == 0:
                    return refusal
                try:
                    self._table.create_entity({"PartitionKey": day, "RowKey": visitor, "count": new})
                    return None
                except ResourceExistsError:  # created by a concurrent request: read it and decide again
                    continue
            refusal, new = decide(int(entity.get("count", 0)))
            if refusal:
                return refusal
            entity["count"] = new
            try:
                self._table.update_entity(entity, mode=UpdateMode.REPLACE, etag=entity.metadata["etag"],
                                          match_condition=MatchConditions.IfNotModified)
                return None
            except ResourceModifiedError:
                time.sleep(random.uniform(0.02, 0.1) * (attempt + 1))
        raise RuntimeError("counters busy")

    def reserve(self, day: str, visitor: str, per_user: int) -> str | None:
        return self._change(day, visitor, lambda n: ("limit_user", n) if n >= per_user else (None, n + 1))

    def release(self, day: str, visitor: str) -> None:
        self._change(day, visitor, lambda n: (None, max(n - 1, 0)))


@dataclass(frozen=True)
class Reply:
    status: int
    body: dict


def _body(state: str, limits: Limits, **extra) -> dict:
    text = message(state, limits)
    return {"status": state, **({"message": text} if text else {}), **extra}


def _remaining(limits: Limits, used: int) -> dict:
    return {"remaining_user": max(limits.per_user - used, 0), "max_per_user": limits.per_user}


def unavailable_reply(limits: Limits) -> Reply:
    return Reply(503, _body("unavailable", limits))


def public_status(limits: Limits, counters: Counters, visitor: str, day: str) -> Reply:
    if not limits.live:
        return Reply(200, _body("disabled", limits, enabled=False))
    return Reply(200, {"status": "ok", "enabled": True, "max_chars": limits.max_chars,
                       **_remaining(limits, counters.usage(day, visitor))})


def handle_ask(raw_body: bytes, limits: Limits, counters: Counters, visitor: str, day: str,
               ask_agent: Callable[[str], str]) -> Reply:
    """Validate, screen, reserve one question, call the agent; the reservation is released when the agent fails."""
    if not limits.live:
        return Reply(503, _body("disabled", limits))
    if len(raw_body) > MAX_BODY_BYTES:
        return Reply(413, _body("too_large", limits))
    try:
        payload = json.loads(raw_body or b"{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}
    question = clean_question(payload.get("question") if isinstance(payload, dict) else None, limits.max_chars)
    if question is None:
        return Reply(400, _body("invalid", limits))
    if detect_injection(question):  # costs no quota, no search and no model call
        return Reply(200, {"status": "ok", "answer": GUARD_REFUSAL, **_remaining(limits, counters.usage(day, visitor))})
    refusal = counters.reserve(day, visitor, limits.per_user)
    if refusal:
        return Reply(429, _body(refusal, limits, **_remaining(limits, counters.usage(day, visitor))))
    try:
        answer = ask_agent(question)
    except Exception:  # agent cold start failure, quota exhausted upstream, timeout: the visitor keeps the question
        counters.release(day, visitor)
        return Reply(503, _body("unavailable", limits, **_remaining(limits, counters.usage(day, visitor))))
    return Reply(200, {"status": "ok", "answer": answer, **_remaining(limits, counters.usage(day, visitor))})


# ---- sources behind an answer -------------------------------------------------------------------------------------------

def citations_in(text: str) -> list[tuple[str, str]]:
    """(letter, source) pairs written as [letter, source] in an answer, in order of appearance, without repeats."""
    seen: list[tuple[str, str]] = []
    for m in CITATION.finditer(text):
        pair = (m.group(1).strip(), m.group(2).strip())
        if LETTER.fullmatch(pair[0]) and pair not in seen:
            seen.append(pair)
    return seen


def source_filter(letter: str, item: str) -> str | None:
    """OData filter for one cited source, or None when the reference is not a well-formed citation (nothing is ever concatenated
    unless it matched a strict pattern made of letters, digits, dots and hyphens). An unnumbered passage must name its bloc: the
    filter then narrows to its page, and lookup_sources keeps the one chunk of that bloc."""
    letter, item = (letter or "").strip(), (item or "").strip()
    if not LETTER.fullmatch(letter):
        return None
    if m := UNNUMBERED.fullmatch(item):
        return f"letter_ref eq '{letter}' and item_type eq '{UNNUMBERED_TYPES[m.group(1)]}' and page eq {int(m.group(2))}"
    if ITEM.fullmatch(item) and item.casefold() not in UNNUMBERED_WORDS:  # a bare "section" names no demande
        return f"letter_ref eq '{letter}' and item_id eq '{item}'"
    return None


def chunk_number(chunk_id: str | None) -> int | None:
    """The `-NNN` of a chunk id: its bloc inside the letter."""
    m = re.search(r"-(\d+)$", chunk_id or "")
    return int(m.group(1)) if m else None



def safe_pdf_url(url: str | None) -> str:
    """Link to the full letter only when it is an https address of asnr.fr."""
    from urllib.parse import urlparse

    parsed = urlparse(url or "")
    host = parsed.hostname or ""
    return url if parsed.scheme == "https" and (host == "asnr.fr" or host.endswith(".asnr.fr")) and url else ""


def doc_urls_from_manifest(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8") as handle:
        return {row["doc_id"]: row["pdf_url"] for row in csv.DictReader(handle)}


def lookup_sources(search: Callable[[str], list[dict]], letter: str, item: str, doc_urls: Mapping[str, str]) -> list[dict] | None:
    """The cited passages themselves (never the whole letter), at most SOURCE_PASSAGES, by page; None for a malformed reference.
    An unnumbered reference returns only the chunk of its `(bloc N)`, never the other passages of the same page."""
    flt = source_filter(letter, item)
    if flt is None:
        return None
    rows = search(flt)
    if m := UNNUMBERED.fullmatch(item.strip()):
        rows = [r for r in rows if chunk_number(r.get("chunk_id")) == int(m.group(3))]
    rows = sorted(rows, key=lambda r: (r.get("page") or 0, r.get("chunk_id") or ""))[:SOURCE_PASSAGES]
    return [{
        "letter": r["letter_ref"], "item": r.get("item_id") or "", "type": r.get("item_type") or "", "page": r.get("page"),
        "block": None if r.get("item_id") else chunk_number(r.get("chunk_id")),
        "site": r.get("site") or "", "date": r.get("inspection_date") or "", "title": r.get("title") or "",
        "text": (r.get("content") or "")[:SOURCE_TEXT_CHARS], "url": safe_pdf_url(doc_urls.get(str(r.get("doc_id")))),
    } for r in rows]



def handle_source(letter: str, item: str, limits: Limits, counters: Counters, visitor: str, day: str,
                  search: Callable[[str], list[dict]], doc_urls: Mapping[str, str]) -> Reply:
    if source_filter(letter, item) is None:
        return Reply(400, _body("bad_source", limits))
    if counters.reserve(f"src-{day}", visitor, SOURCE_LOOKUPS_PER_VISITOR):
        return Reply(429, _body("limit_user", limits))
    try:
        found = lookup_sources(search, letter, item, doc_urls)
    except Exception:  # search unavailable: the page shows its own message, the lookup is not counted
        counters.release(f"src-{day}", visitor)
        return unavailable_reply(limits)
    return Reply(200, {"status": "ok", "sources": found or []})


def azure_search(endpoint: str, index: str, credential) -> Callable[[str], list[dict]]:
    """Filter-only query on the letters index (no semantic ranker, no quota): chunks matching an OData filter."""
    from azure.search.documents import SearchClient

    client = SearchClient(endpoint, index, credential)
    fields = ["chunk_id", "doc_id", "letter_ref", "item_id", "item_type", "page", "site", "inspection_date", "title", "content"]

    def search(flt: str) -> list[dict]:
        return [dict(r) for r in client.search(search_text="*", filter=flt, select=fields, top=SOURCE_PASSAGES * 2)]

    return search
