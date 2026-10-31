"""Acronyms defined by the letters themselves.

A definition is kept only when it appears in a letter next to its acronym, when its words spell the acronym (initials, small
words skipped) and when the letters agree on it. Nothing comes from outside the corpus: every entry carries the letter and the
page where it is written.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache

SMALL_WORDS = frozenset("de des du d la le les l et ou a au aux en pour un une par dans".split())
MAX_WORDS = 12
MAX_EXTRA_WORDS = 3  # "protection des intérêts (EIP)": a complement of the long form that the acronym does not spell
MIN_SHARE = 0.8  # share of the defining letters that must give the same definition
MIN_LEAD = 3.0  # and the leading definition has at least this many times the letters of the next one
STEM = 5
WORD = re.compile(r"[^\W\d_]+")
SIMPLE_REF = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*")
DEFINED_AFTER = re.compile(r"\(\s*(?:ci-après\s*,?\s*)?[«\"“]?\s*([A-Z]{2,8})\d{0,2}\*?\s*[»\"”]?\s*\)")  # phrase (ACR)
DEFINED_BEFORE = re.compile(r"\b([A-Z]{2,8})\d{0,2}\*?\s*\(([^()]{6,140})\)")  # ACR (phrase)
DEFINED_LISTED = re.compile(r"\b([A-Z]{2,8})\s*:\s*([^.;:()\n]{6,140})")  # ACR : phrase
CLEAN = re.compile(r"[^\d\[\](){}«»\"“”:;]+")  # a definition holds words, hyphens, apostrophes and commas only


def fold(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c)).casefold()


def spells(words: tuple[str, ...], acronym: str) -> bool:
    """The initials of the words, small words skipped when they are not part of it, give the acronym; the first and last words count."""
    letters = acronym.casefold()

    @lru_cache(maxsize=None)
    def go(i: int, j: int) -> bool:
        if i == len(words):
            return j == len(letters)
        if j < len(letters) and words[i][0] == letters[j] and go(i + 1, j + 1):
            return True
        return words[i] in SMALL_WORDS and i > 0 and go(i + 1, j)  # the first word always counts

    return bool(words) and words[0] not in SMALL_WORDS and words[-1] not in SMALL_WORDS and go(0, 0)


@dataclass(frozen=True)
class Definition:
    acronym: str
    text: str  # verbatim, as written in the letter
    letter: str
    page: int

    @property
    def key(self) -> tuple[str, ...]:
        """Same words in singular or plural, with or without accents or capitals, are the same definition."""
        return tuple(fold(w).rstrip("s") for w in WORD.findall(self.text))

    @property
    def stems(self) -> frozenset[str]:
        return frozenset(fold(w)[:STEM] for w in WORD.findall(self.text) if fold(w) not in SMALL_WORDS)


def _slice(text: str, words: list[re.Match]) -> str | None:
    span = " ".join(text[words[0].start():words[-1].end()].split())
    return span if CLEAN.fullmatch(span) and not span.isupper() else None


def _folded(words: list[re.Match]) -> tuple[str, ...]:
    return tuple(fold(w.group()) for w in words)


def _phrase_before(words: list[re.Match], acronym: str) -> list[re.Match] | None:
    """The shortest run of words ending right before the parenthesis that spells the acronym, else one that spells it with a
    short complement introduced by a small word ("... pour la protection des intérêts")."""
    for k in range(2, len(words) + 1):
        if spells(_folded(words[-k:]), acronym):
            return words[-k:]
    for k in range(3, len(words) + 1):
        tail = words[-k:]
        for extra in range(1, MAX_EXTRA_WORDS + 1):
            if k - extra >= 2 and fold(tail[k - extra].group()) in SMALL_WORDS and spells(_folded(tail[:k - extra]), acronym):
                return tail
    return None


def find_definitions(text: str, letter: str, page: int) -> list[Definition]:
    found: list[Definition] = []
    for m in DEFINED_AFTER.finditer(text):  # "activités importantes pour la protection (AIP)"
        base = text[max(0, m.start() - 160):m.start()]
        words = list(WORD.finditer(base))[-MAX_WORDS:]
        if (tail := _phrase_before(words, m.group(1))) and (span := _slice(base, tail)):
            found.append(Definition(m.group(1), span, letter, page))
    for pattern in (DEFINED_BEFORE, DEFINED_LISTED):  # "AIP (activités ...)" and "AIP : activités ..."
        for m in pattern.finditer(text):
            words = list(WORD.finditer(m.group(2)))[:MAX_WORDS]
            for k in range(2, len(words) + 1):
                if spells(_folded(words[:k]), m.group(1)):
                    if span := _slice(m.group(2), words[:k]):
                        found.append(Definition(m.group(1), span, letter, page))
                    break
    return found


def _clusters(defs: list[Definition]) -> list[list[Definition]]:
    """Wordings of one definition (singular or plural, 'centre' or 'centrale') form a cluster: the same significant stems,
    or the stems of one wording contained in the other."""
    clusters: list[list[Definition]] = []
    for d in sorted(defs, key=lambda d: (-sum(x.key == d.key for x in defs), d.key)):
        for cluster in clusters:
            lead = cluster[0].stems
            if d.stems <= lead or lead <= d.stems:
                cluster.append(d)
                break
        else:
            clusters.append([d])
    return clusters


def consolidate(definitions: list[Definition]) -> tuple[list[dict], dict[str, list[str]]]:
    """Entries for the acronyms on which the letters agree, and the rejected ones with the competing definitions."""
    by_acronym: dict[str, list[Definition]] = defaultdict(list)
    for d in definitions:
        by_acronym[d.acronym].append(d)
    entries: list[dict] = []
    rejected: dict[str, list[str]] = {}
    for acronym, defs in sorted(by_acronym.items()):
        total = len({d.letter for d in defs})
        ranked = sorted(((len({d.letter for d in c}), c) for c in _clusters(defs)), key=lambda x: -x[0])
        lead_letters, lead = ranked[0]
        runner_up = ranked[1][0] if len(ranked) > 1 else 0
        if lead_letters / total < MIN_SHARE or lead_letters < MIN_LEAD * runner_up:
            rejected[acronym] = sorted({" ".join(d.key) for d in defs})
            continue
        verbatim = Counter(d.text for d in lead).most_common(1)[0][0]
        source = min((d for d in lead if d.text == verbatim), key=lambda d: (not SIMPLE_REF.fullmatch(d.letter), d.letter, d.page))
        entries.append({"acronym": acronym, "definition": verbatim, "letters": lead_letters,
                        "source": {"letter": source.letter, "page": source.page}})
    return entries, rejected
