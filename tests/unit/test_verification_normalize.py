"""Unit tests for verification normalization and deterministic parsers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.verification.normalize import (
    contains_exact_phrase,
    extract_dates,
    extract_numbers,
    normalize_exact,
    normalize_text,
)
from app.verification.parsing import (
    parse_amount_mad,
    parse_count_int,
    parse_french_date,
    parse_number_literal,
)


# ── Text normalization ────────────────────────────────────────────────────────

def test_normalize_text_lowercases_collapses_spaces_and_strips_punctuation():
    raw = "Règle-\nment  n° 05 : 1,5\u00a0MDH (1\u00a0500\u00a0000,00\u00a0DH)."
    assert normalize_text(raw) == "règlement n 05 1,5 mdh 1 500 000,00 dh"


def test_normalize_text_joins_hyphenated_line_break():
    assert normalize_text("le règle-\nment applicable") == "le règlement applicable"


def test_normalize_text_preserves_number_separators():
    norm = normalize_text("Montant : 1.500.000,00 DH ; durée 5 ans.")
    assert "1.500.000,00" in norm
    assert "1.500.000,00" != "150000000"


def test_normalize_exact_keeps_punctuation():
    assert normalize_exact("  Date : 15/03/2026.  ") == "date : 15/03/2026."


def test_extract_numbers_handles_space_and_punctuation_groups():
    assert extract_numbers("1 500 000,00 DH et 1,5 MDH puis 1.500.000") == [
        "1 500 000,00", "1,5", "1.500.000",
    ]


def test_extract_dates_numeric_and_textual():
    assert extract_dates("Avant le 15 mars 2026 ou le 01/04/2026") == [
        "15 mars 2026", "01/04/2026",
    ]


def test_contains_exact_phrase_respects_token_boundaries():
    assert contains_exact_phrase("1 500 mdh", "1 500") is True
    assert contains_exact_phrase("11 500 mdh", "1 500") is False
    assert contains_exact_phrase("1,50 mdh", "1,5") is False
    assert contains_exact_phrase("le montant est de 1,5 mdh", "1,5") is True


# ── Number literal parsing ────────────────────────────────────────────────────

@pytest.mark.parametrize("token,expected", [
    ("1 500 000,00", Decimal("1500000.00")),
    ("1.500.000", Decimal("1500000")),
    ("1.500.000,00", Decimal("1500000.00")),
    ("1,500,000.00", Decimal("1500000.00")),
    ("1,5", Decimal("1.5")),
    ("1500", Decimal("1500")),
    ("1.50", Decimal("1.50")),
])
def test_parse_number_literal_accepts_clear_formats(token, expected):
    assert parse_number_literal(token) == expected


@pytest.mark.parametrize("token", [
    "", "abc", "1.500", "1,500,000", "1.2.3", "1..2", "1,5.3",
])
def test_parse_number_literal_rejects_ambiguous_or_malformed(token):
    assert parse_number_literal(token) is None


# ── Amount / count parsing ────────────────────────────────────────────────────

@pytest.mark.parametrize("brut,expected", [
    ("1 500 000,00 DH", Decimal("1500000.00")),
    ("1.500.000", Decimal("1500000")),
    ("1,5 MDH", Decimal("1500000.0")),
    ("au moins 1 500 000,00 DH", Decimal("1500000.00")),
    ("1,5 million de dirhams", Decimal("1500000.0")),
])
def test_parse_amount_mad_converts_to_mad(brut, expected):
    assert parse_amount_mad(brut) == expected


@pytest.mark.parametrize("brut", [
    "", "aucun montant", "1,5 EUR", "entre 1 et 2 MDH", "1.500 DH", "100 USD",
    "2 %", "2 pour cent", "2 pourcent",
])
def test_parse_amount_mad_rejects_ambiguous_or_foreign(brut):
    assert parse_amount_mad(brut) is None


@pytest.mark.parametrize("brut,expected", [
    ("au moins 2 marchés", 2),
    ("5 dernières années", 5),
    ("3", 3),
    ("0", 0),
])
def test_parse_count_int_valid(brut, expected):
    assert parse_count_int(brut) == expected


@pytest.mark.parametrize("brut", [
    "", "un marché", "2,5 marchés", "entre 2 et 3 marchés", "1.500",
])
def test_parse_count_int_rejects_invalid(brut):
    assert parse_count_int(brut) is None


# ── French date parsing ───────────────────────────────────────────────────────

@pytest.mark.parametrize("text,expected", [
    ("15 mars 2026", date(2026, 3, 15)),
    ("1er janvier 2026", date(2026, 1, 1)),
    ("15 février 2026", date(2026, 2, 15)),
    ("15 fevrier 2026", date(2026, 2, 15)),
    ("15/03/2026", date(2026, 3, 15)),
    ("15-03-2026", date(2026, 3, 15)),
    ("15.03.2026", date(2026, 3, 15)),
    ("2026-03-15", date(2026, 3, 15)),
    ("Le 15 mars 2026 à 10h", date(2026, 3, 15)),
    ("Date limite : 15/03/2026 à 10:00", date(2026, 3, 15)),
    ("1er mars 2024", date(2024, 3, 1)),  # leap year
])
def test_parse_french_date_valid(text, expected):
    assert parse_french_date(text) == expected


@pytest.mark.parametrize("text", [
    "", "aucune date", "15/03/26", "31/02/2026", "2er mars 2026",
    "15 mars 2026 ou 16 mars 2026", "15/13/2026",
])
def test_parse_french_date_rejects_ambiguous_or_invalid(text):
    assert parse_french_date(text) is None
