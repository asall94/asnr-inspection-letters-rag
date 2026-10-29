"""Public demo gate: validation, per-visitor and global daily caps, then one call to the Foundry agent.

Foundry endpoints need an Entra identity, so anonymous visitors reach the agent through this gate (an Azure Function with its
own managed identity). The caps protect the shared free quotas (semantic ranker: 1 000 requests per month) and the budget;
when a cap or the quota is reached the page falls back to its recorded examples. No question is stored, visitors are only
counted through a salted hash of their address that changes every day.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Mapping, Protocol

from .guard import GUARD_REFUSAL, detect_injection

MIN_QUESTION_CHARS = 3
MAX_BODY_BYTES = 4096
UNKNOWN_VISITOR = "unknown"
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_PORT = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3}):\d+$")
_BRACKET_V6 = re.compile(r"^\[([0-9a-fA-F:]+)\](?::\d+)?$")

MESSAGES = {
    "limit_user": "Limite de {per_user} question(s) par jour atteinte pour ce visiteur. Les exemples ci-dessous restent disponibles ; "
                  "un accès complet est possible sur invitation.",
    "limit_global": "La limite quotidienne de la démonstration est atteinte. Revenez demain, consultez les exemples ci-dessous "
                    "ou demandez une invitation.",
    "disabled": "La démonstration en direct est suspendue. Les exemples ci-dessous restent disponibles.",
    "unavailable": "L'assistant ne répond pas pour le moment. Les exemples ci-dessous restent disponibles ; réessayez plus tard.",
    "invalid": "Question invalide : entre {min} et {max} caractères.",
    "too_large": "Requête trop volumineuse.",
}


@dataclass(frozen=True)
class Limits:
    per_user: int = 3
    per_day: int = 15
    max_chars: int = 400
    enabled: bool = True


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
        per_day=_positive_int(environ.get("PUBLIC_MAX_QUESTIONS_PER_DAY"), base.per_day),
        max_chars=max(_positive_int(environ.get("PUBLIC_MAX_QUESTION_CHARS"), base.max_chars), MIN_QUESTION_CHARS),
        enabled=str(environ.get("PUBLIC_DEMO_ENABLED", "true")).strip().lower() not in ("false", "0", "no", "off"),
    )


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


@dataclass(frozen=True)
class Usage:
    total: int
    visitor: int


class Counters(Protocol):
    def usage(self, day: str, visitor: str) -> Usage: ...
    def reserve(self, day: str, visitor: str, per_user: int, per_day: int) -> str | None:
        """Count one question; None when accepted, else "limit_user" or "limit_global"."""
    def release(self, day: str, visitor: str) -> None: ...


@dataclass
class InMemoryCounters:
    totals: dict[str, int] = field(default_factory=dict)
    visitors: dict[tuple[str, str], int] = field(default_factory=dict)

    def usage(self, day: str, visitor: str) -> Usage:
        return Usage(self.totals.get(day, 0), self.visitors.get((day, visitor), 0))

    def reserve(self, day: str, visitor: str, per_user: int, per_day: int) -> str | None:
        used = self.usage(day, visitor)
        if used.visitor >= per_user:
            return "limit_user"
        if used.total >= per_day:
            return "limit_global"
        self.totals[day] = used.total + 1
        self.visitors[(day, visitor)] = used.visitor + 1
        return None

    def release(self, day: str, visitor: str) -> None:
        self.totals[day] = max(self.totals.get(day, 0) - 1, 0)
        self.visitors[(day, visitor)] = max(self.visitors.get((day, visitor), 0) - 1, 0)


class TableCounters:
    """One Azure Table entity per day ({"total", "visitors" JSON}) updated with ETag concurrency: atomic without a lock.

    The visitors map holds at most per_day entries: every entry comes from an accepted question and the global cap stops them.
    """

    ROW = "demo"
    ATTEMPTS = 8

    def __init__(self, table) -> None:
        self._table = table

    def _load(self, day: str):
        from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError

        try:
            return self._table.get_entity(partition_key=day, row_key=self.ROW)
        except ResourceNotFoundError:
            try:
                self._table.create_entity({"PartitionKey": day, "RowKey": self.ROW, "total": 0, "visitors": "{}"})
            except ResourceExistsError:
                pass
            return self._table.get_entity(partition_key=day, row_key=self.ROW)

    @staticmethod
    def _read(entity) -> tuple[int, dict[str, int]]:
        return int(entity.get("total", 0)), json.loads(entity.get("visitors") or "{}")

    def usage(self, day: str, visitor: str) -> Usage:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            total, visitors = self._read(self._table.get_entity(partition_key=day, row_key=self.ROW))
        except ResourceNotFoundError:
            return Usage(0, 0)
        return Usage(total, visitors.get(visitor, 0))

    def _update(self, day: str, change: Callable[[int, dict[str, int]], tuple[str | None, int]]) -> str | None:
        """Apply change(total, visitors) -> (refusal, new_total), mutating visitors; commit with the ETag, retry on a concurrent write."""
        from azure.core import MatchConditions
        from azure.core.exceptions import ResourceModifiedError
        from azure.data.tables import UpdateMode

        for attempt in range(self.ATTEMPTS):
            entity = self._load(day)
            total, visitors = self._read(entity)
            refusal, new_total = change(total, visitors)
            if refusal:
                return refusal
            entity["total"], entity["visitors"] = new_total, json.dumps(visitors, separators=(",", ":"))
            try:
                self._table.update_entity(entity, mode=UpdateMode.REPLACE, etag=entity.metadata["etag"],
                                          match_condition=MatchConditions.IfNotModified)
                return None
            except ResourceModifiedError:
                time.sleep(random.uniform(0.02, 0.1) * (attempt + 1))
        raise RuntimeError("counters busy")

    def reserve(self, day: str, visitor: str, per_user: int, per_day: int) -> str | None:
        def change(total: int, visitors: dict[str, int]) -> tuple[str | None, int]:
            if visitors.get(visitor, 0) >= per_user:
                return "limit_user", total
            if total >= per_day:
                return "limit_global", total
            visitors[visitor] = visitors.get(visitor, 0) + 1
            return None, total + 1

        return self._update(day, change)

    def release(self, day: str, visitor: str) -> None:
        def change(total: int, visitors: dict[str, int]) -> tuple[str | None, int]:
            if visitors.get(visitor, 0) > 0:
                visitors[visitor] -= 1
                total = max(total - 1, 0)
            return None, total

        self._update(day, change)


@dataclass(frozen=True)
class Reply:
    status: int
    body: dict


def _body(state: str, limits: Limits, **extra) -> dict:
    message = MESSAGES.get(state, "").format(per_user=limits.per_user, min=MIN_QUESTION_CHARS, max=limits.max_chars)
    return {"status": state, **({"message": message} if message else {}), **extra}


def unavailable_reply(limits: Limits) -> Reply:
    return Reply(503, _body("unavailable", limits))


def _remaining(limits: Limits, used: Usage) -> dict:
    return {"remaining_user": max(limits.per_user - used.visitor, 0), "remaining_global": max(limits.per_day - used.total, 0),
            "max_per_user": limits.per_user, "max_per_day": limits.per_day}


def public_status(limits: Limits, counters: Counters, visitor: str, day: str) -> Reply:
    if not limits.enabled:
        return Reply(200, _body("disabled", limits, enabled=False))
    return Reply(200, {"status": "ok", "enabled": True, "max_chars": limits.max_chars, **_remaining(limits, counters.usage(day, visitor))})


def handle_ask(raw_body: bytes, limits: Limits, counters: Counters, visitor: str, day: str,
               ask_agent: Callable[[str], str]) -> Reply:
    """Validate, screen, reserve one question, call the agent; the reservation is released when the agent fails."""
    if not limits.enabled:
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
    refusal = counters.reserve(day, visitor, limits.per_user, limits.per_day)
    if refusal:
        return Reply(429, _body(refusal, limits, **_remaining(limits, counters.usage(day, visitor))))
    try:
        answer = ask_agent(question)
    except Exception:  # agent cold start failure, quota exhausted upstream, timeout: the visitor keeps the question
        counters.release(day, visitor)
        return Reply(503, _body("unavailable", limits, **_remaining(limits, counters.usage(day, visitor))))
    return Reply(200, {"status": "ok", "answer": answer, **_remaining(limits, counters.usage(day, visitor))})
