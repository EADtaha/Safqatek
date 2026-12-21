"""Text, number and date normalization for verification (steering §9).

Rules implemented:
- NFKC, lowercase, soft-hyphen removal, line-break hyphenation joining,
  whitespace collapsing (including non-breaking spaces).
- Punctuation removed for fuzzy text matching, except decimal and thousands
  separators inside numbers.
- Numbers and dates are extracted from exact-normalized text and must appear
  verbatim (exact token boundaries) in the source.
"""

from __future__ import annotations

import re
import unicodedata

_SPACE_CLASS = r" \u00a0\u202f\u2009\u2007"

# Space-grouped thousands (1 500 000) or punctuation-grouped digits
# (1.500.000, 1,5, 1500000), with optional decimal part.
_NUMBER_CORE = (
    rf"(?:\d{{1,3}}(?:[{_SPACE_CLASS}]\d{{3}})+(?:[.,]\d+)?"
    rf"|\d+(?:[.,]\d+)*)"
)
NUMBER_RE = re.compile(rf"(?<!\d){_NUMBER_CORE}(?!\d)")

_MONTH_ALTERNATIVES = (
    "janvier", "février", "fevrier", "mars", "avril", "mai", "juin",
    "juillet", "août", "aout", "septembre", "octobre", "novembre",
    "décembre", "decembre",
)
_MONTH_ALT = "|".join(sorted(_MONTH_ALTERNATIVES, key=len, reverse=True))

# dd/mm/yyyy, dd.mm.yyyy, dd-mm-yyyy, yyyy-mm-dd (same separator twice).
NUMERIC_DATE_RE = re.compile(
    r"(?<!\d)(\d{1,4})([/.\-])(\d{1,2})\2(\d{2,4})(?!\d)"
)
# 15 mars 2026, 1er janvier 2026 (French month names, accented or not).
TEXT_DATE_RE = re.compile(
    rf"(?<!\w)(\d{{1,2}})(?:er)?\s+(?:{_MONTH_ALT})\s+(\d{{4}})(?!\w)"
)


def basic_normalize(text: str) -> str:
    """NFKC + lowercase + soft-hyphen/line-break hyphen handling + whitespace."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.replace("\u00ad", "")
    # Join a word split across lines with a hyphen: "règle-\nment" -> "règlement"
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_exact(text: str) -> str:
    """Exact-match normalization: keeps punctuation and number separators."""
    return basic_normalize(text)


def _strip_punctuation(segment: str) -> str:
    segment = segment.replace("_", " ")
    return re.sub(r"[^\w\s]+", " ", segment)


def normalize_text(text: str) -> str:
    """Fuzzy-match normalization: punctuation removed, number tokens kept intact."""
    basic = basic_normalize(text)
    parts: list[str] = []
    pos = 0
    for match in NUMBER_RE.finditer(basic):
        parts.append(_strip_punctuation(basic[pos:match.start()]))
        parts.append(match.group(0))
        pos = match.end()
    parts.append(_strip_punctuation(basic[pos:]))
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def extract_numbers(text: str) -> list[str]:
    """Return numeric tokens from *text* (exact-normalized, order preserved)."""
    return [m.group(0) for m in NUMBER_RE.finditer(normalize_exact(text))]


def extract_dates(text: str) -> list[str]:
    """Return date expressions (numeric or French textual) in *text*."""
    norm = normalize_exact(text)
    matches: list[tuple[int, str]] = []
    for pattern in (NUMERIC_DATE_RE, TEXT_DATE_RE):
        for match in pattern.finditer(norm):
            matches.append((match.start(), match.group(0)))
    matches.sort(key=lambda item: item[0])
    return [token for _, token in matches]


def boundaries_ok(text: str, start: int, end: int) -> bool:
    """True when text[start:end] is not embedded in a larger word/number."""
    if start > 0:
        prev = text[start - 1]
        if prev.isalnum():
            return False
        if prev in ".," and start >= 2 and text[start - 2].isdigit():
            return False
    if end < len(text):
        nxt = text[end]
        if nxt.isalnum():
            return False
        if nxt in ".," and end + 1 < len(text) and text[end + 1].isdigit():
            return False
    return True


def contains_exact_phrase(haystack: str, phrase: str) -> bool:
    """True if *phrase* occurs in *haystack* with clean token boundaries.

    Both arguments are expected to be exact-normalized.
    """
    if not phrase:
        return False
    start = 0
    while True:
        idx = haystack.find(phrase, start)
        if idx == -1:
            return False
        if boundaries_ok(haystack, idx, idx + len(phrase)):
            return True
        start = idx + 1
