"""Deterministic parsing of raw cited values (brut) — steering §9.

The code parses ``brut`` itself and ignores the LLM ``valeur``. Ambiguous
formats return ``None`` (the parameter is then ignored and the requirement is
flagged À vérifier). Money uses ``Decimal``; never float.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from app.verification.normalize import (
    NUMERIC_DATE_RE,
    TEXT_DATE_RE,
    extract_numbers,
    normalize_exact,
)

_SPACE_GROUP_RE = re.compile(r"^\d{1,3}(?: \d{3})+(?:[.,]\d+)?$")
_MONTHS = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4,
    "mai": 5, "juin": 6, "juillet": 7, "août": 8, "aout": 8,
    "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12,
    "decembre": 12,
}
_TEXT_DATE_CAPTURE_RE = re.compile(
    r"(?<!\w)(\d{1,2})(er)?\s+(" + "|".join(_MONTHS) + r")\s+(\d{4})(?!\w)"
)
_FOREIGN_CURRENCY_RE = re.compile(r"\b(?:eur|usd|gbp|chf|cad|jpy|cny)\b|[€$£¥]")
_MDH_RE = re.compile(r"\bmdh\b")
_MILLION_RE = re.compile(r"\bmillions?\b")
_PERCENT_RE = re.compile(r"%|\bpour\s*cent\b|\bpourcent\b")


def parse_number_literal(token: str) -> Decimal | None:
    """Parse a single normalized number literal into ``Decimal`` or ``None`` if ambiguous."""
    token = normalize_exact(token)
    if not token:
        return None

    # Space-grouped thousands, optional decimal part with , or .
    if " " in token:
        if not _SPACE_GROUP_RE.match(token):
            return None
        cleaned = token.replace(" ", "")
        if "," in cleaned and "." in cleaned:
            return None
        cleaned = cleaned.replace(",", ".")
        return _to_decimal(cleaned)

    if re.fullmatch(r"\d+", token):
        return Decimal(token)

    if "." in token and "," in token:
        if token.rfind(".") > token.rfind(","):
            dec_sep, thou_sep = ".", ","
        else:
            dec_sep, thou_sep = ",", "."
        int_part, frac = token.rsplit(dec_sep, 1)
        groups = int_part.split(thou_sep)
        if len(groups) < 2:
            return None
        if not _valid_thousands_group(groups):
            return None
        if not frac.isdigit() or not frac:
            return None
        if dec_sep in int_part or "," in frac or "." in frac:
            return None
        return _to_decimal("".join(groups) + "." + frac)

    if "." in token:
        parts = token.split(".")
        if len(parts) > 2:
            if _valid_thousands_group(parts):
                return Decimal("".join(parts))
            return None
        if len(parts) != 2 or not all(p.isdigit() and p for p in parts):
            return None
        a, b = parts
        if len(b) == 3:  # 1.500 → ambiguous (1.5 or 1500)
            return None
        return _to_decimal(a + "." + b)

    if "," in token:
        parts = token.split(",")
        if len(parts) != 2:
            return None  # multiple commas → ambiguous
        a, b = parts
        if not (a and b and a.isdigit() and b.isdigit()):
            return None
        return _to_decimal(a + "." + b)

    return None


def _valid_thousands_group(groups: list[str]) -> bool:
    if not groups:
        return False
    if not (1 <= len(groups[0]) <= 3 and groups[0].isdigit()):
        return False
    return all(len(g) == 3 and g.isdigit() for g in groups[1:])


def _to_decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return value if value.is_finite() else None


def parse_amount_mad(brut: str) -> Decimal | None:
    """Parse a MAD amount from *brut*, converting MDH/millions to MAD.

    Examples: ``1 500 000,00 DH`` -> 1500000.00, ``1.500.000`` -> 1500000,
    ``1,5 MDH`` -> 1500000. Returns ``None`` when ambiguous or unconvertible.
    """
    tokens = extract_numbers(brut)
    if len(tokens) != 1:
        return None
    value = parse_number_literal(tokens[0])
    if value is None:
        return None
    norm = normalize_exact(brut)
    if _FOREIGN_CURRENCY_RE.search(norm):
        return None
    if _PERCENT_RE.search(norm):
        return None
    if _MDH_RE.search(norm) or _MILLION_RE.search(norm):
        value *= Decimal(1_000_000)
    return value


def parse_count_int(brut: str) -> int | None:
    """Parse a whole-number count/age from *brut* (e.g. ``au moins 2 marchés``)."""
    tokens = extract_numbers(brut)
    if len(tokens) != 1:
        return None
    value = parse_number_literal(tokens[0])
    if value is None or value != value.to_integral_value() or value < 0:
        return None
    return int(value)


def parse_french_date(text: str) -> date | None:
    """Parse exactly one French date (dd/mm/yyyy, ISO, ``15 mars 2026``).

    Returns ``None`` if absent, multiple, invalid, or ambiguous (e.g. 2-digit year).
    """
    norm = normalize_exact(text)
    numeric_matches = list(NUMERIC_DATE_RE.finditer(norm))
    text_matches = list(_TEXT_DATE_CAPTURE_RE.finditer(norm))
    total = len(numeric_matches) + len(text_matches)
    if total != 1:
        return None

    if numeric_matches:
        first, _sep, second, third = numeric_matches[0].groups()
        if len(first) == 4:
            year, month, day = int(first), int(second), int(third)
        else:
            if len(third) != 4:  # 2-digit year is ambiguous
                return None
            day, month, year = int(first), int(second), int(third)
    else:
        day_s, er_suffix, month_name, year_s = text_matches[0].groups()
        day = int(day_s)
        if er_suffix and day != 1:
            return None
        month = _MONTHS.get(month_name)
        if month is None:
            return None
        year = int(year_s)

    try:
        return date(year, month, day)
    except ValueError:
        return None
