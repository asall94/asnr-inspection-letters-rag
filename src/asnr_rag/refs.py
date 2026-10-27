"""Letter reference pattern, shared by chunking (letter detection) and retrieval (exact-reference filters)."""
import re

REF_RE = re.compile(
    r"\b((?:INS[A-Z]{2}|CODEP)[ -][A-Z]{3}[ -]\d{4}[ -]\d{4,6}|INSSN[ -]\d{4}[ -]\d{4})\b"
)
