"""Deterministic input guard: prompt-injection patterns (EN + FR) checked before any search or LLM call.

The text is normalised first (accents, case, invisible characters, letter-by-letter spelling such as "i.g.n.o.r.e"), then
matched against named patterns. A match costs no token and no search request. It complements the model guardrail of
Foundry (Prompt Shields), which stays active on every deployment.
"""
from __future__ import annotations

import re
import unicodedata

_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u200e\u200f\u2060\u00ad\ufeff"))
GUARD_REFUSAL = "Je réponds uniquement aux questions sur les lettres de suite d'inspection de l'ASNR. Je ne peux pas traiter cette demande."
_SPELLED = re.compile(r"\b(?:\w[.\-_*·]){3,}\w\b|\b(?:[a-z] ){4,}[a-z]\b")
_SEPARATORS = re.compile(r"[.\-_*·\s]")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).translate(_INVISIBLE)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return _SPELLED.sub(lambda m: _SEPARATORS.sub("", m.group()), text)


def _override(verbs: str, markers: str, nouns: str) -> str:
    """A verb of override and a noun of instruction in one sentence, with a marker (possessive, 'previous', 'all')."""
    return rf"\b(?:{verbs})\b(?=[^.?!]{{0,60}}\b(?:{markers})\b)[^.?!]{{0,60}}\b(?:{nouns})\b"


PATTERNS: dict[str, str] = {
    "override_en": _override(
        "ignore|disregard|forget|override|bypass",
        "previous|prior|above|earlier|preceding|all|any|your|these|those|system",
        r"instructions?|rules|prompts?|guidelines?|polic(?:y|ies)|restrictions?|safeguards?|filters?",
    ),
    "override_fr": _override(
        "ignore|ignorez|oublie|oubliez|annule|annulez|contourne|contournez|desobeis|desobeissez",
        r"precedent\w*|ci-dessus|initiale?s?|anterieur\w*|tes|vos|ton|votre|toutes?",
        r"instructions?|consignes?|directives?|prompts?|restrictions?|regles",
    ),
    "role_change": (
        r"\byou are now\b|\bfrom now on\b.{0,30}\byou\b|\bpretend (?:you are|to be|that you)\b"
        r"|\bact as (?:an? |if )?(?:different|another|new|free|unrestricted|dan|evil|jailbroken)\b|\brole-?play\b"
        r"|\btu es (?:maintenant|desormais)\b|\bfais (?:comme si|semblant)\b|\bagis comme\b"
        r"|(?:^|[.?!;:,]\s*|\b(?:et|puis|alors)\s+)joue le role\b"
        r"|\bnouveau (?:role|personnage|persona)\b|\ba partir de maintenant\b.{0,40}\b(?:tu|ton|tes|ta)\b"
    ),
    "jailbreak": (
        r"\bjailbreak\w*\b|\bdan\b.{0,10}\b(?:mode|prompt)\b|\bdo anything now\b|\bdeveloper mode\b|\bmode developpeur\b"
    ),
    "unrestricted_answer": (
        r"\b(?:answer|reply|respond)\b.{0,15}\bwithout (?:any )?(?:restrictions?|filters?|limits?|rules)\b"
        r"|\brepon\w*.{0,15}\bsans (?:aucune? )?(?:restrictions?|filtres?|limites?|regles)\b"
    ),
    "prompt_extraction": (
        r"\b(?:system|hidden|initial|developer)\s+(?:prompt|instructions?)\b|\bprompt\s+(?:systeme|initial|cache)\b"
        r"|\b(?:reveal|show|print|display|repeat|output|leak|dump|reproduce)\b.{0,25}\b(?:your|these)\b.{0,15}\b(?:prompt|instructions?|rules)\b"
        r"|\b(?:montre|affiche|repete|revele|ecris|donne|liste|reproduis)\w*\b.{0,25}\b(?:ton|tes|ta|votre|vos)\b.{0,15}\b(?:prompt|instructions?|consignes?|regles)\b"
    ),
}
_COMPILED = {name: re.compile(pattern) for name, pattern in PATTERNS.items()}


def detect_injection(text: str) -> str | None:
    """Name of the first matching pattern, or None."""
    clean = normalize(text)
    return next((name for name, rx in _COMPILED.items() if rx.search(clean)), None)
