"""Unit tests for app.extraction.merger.deduplicate_requirements."""

from __future__ import annotations

import pytest

from app.extraction.merger import deduplicate_requirements
from app.extraction.models import ExtractedRequirement


# ── Helpers ────────────────────────────────────────────────────────────────────

def req(
    page: int = 1,
    extrait: str = "Fournir le registre du commerce.",
    confiance: float = 0.9,
    file_id: str = "file-a",
    structured_params: dict | None = None,
    **kwargs,
) -> ExtractedRequirement:
    return ExtractedRequirement(
        categorie="administratif",
        texte="Fournir le registre du commerce.",
        eliminatoire=False,
        file_id=file_id,
        page=page,
        extrait_source=extrait,
        confiance=confiance,
        structured_params=structured_params or {},
        **kwargs,
    )


THRESHOLD = 85


# ── Empty / trivial ───────────────────────────────────────────────────────────

def test_empty_input_returns_empty():
    assert deduplicate_requirements([], THRESHOLD) == []


def test_single_requirement_returned_unchanged():
    r = req()
    result = deduplicate_requirements([r], THRESHOLD)
    assert result == [r]


# ── Exact duplicates ──────────────────────────────────────────────────────────

def test_exact_duplicate_pair_keeps_one():
    r1 = req(confiance=0.8)
    r2 = req(confiance=0.9)
    result = deduplicate_requirements([r1, r2], THRESHOLD)
    assert len(result) == 1


def test_exact_duplicate_keeps_higher_confidence():
    low = req(confiance=0.7)
    high = req(confiance=0.95)
    result = deduplicate_requirements([low, high], THRESHOLD)
    assert result[0].confiance == 0.95


def test_exact_duplicate_keeps_higher_confidence_regardless_of_order():
    high = req(confiance=0.95)
    low = req(confiance=0.7)
    result = deduplicate_requirements([high, low], THRESHOLD)
    assert result[0].confiance == 0.95


# ── Near-duplicate ────────────────────────────────────────────────────────────

def test_near_duplicate_above_threshold_merged():
    r1 = req(extrait="Fournir le registre du commerce.", confiance=0.8)
    r2 = req(extrait="Fournir le registre du commerce", confiance=0.9)  # no trailing dot
    result = deduplicate_requirements([r1, r2], THRESHOLD)
    assert len(result) == 1
    assert result[0].confiance == 0.9


def test_dissimilar_excerpts_on_same_page_both_kept():
    r1 = req(page=3, extrait="Registre du commerce requis.")
    r2 = req(page=3, extrait="Attestation fiscale en cours de validité.")
    result = deduplicate_requirements([r1, r2], THRESHOLD)
    assert len(result) == 2


# ── Numeric param blocker ─────────────────────────────────────────────────────

def test_differing_amounts_not_merged():
    params_a = {"min_amount_mad": {"brut": "1 000 000 DH", "valeur": 1_000_000.0}}
    params_b = {"min_amount_mad": {"brut": "2 000 000 DH", "valeur": 2_000_000.0}}
    r1 = req(structured_params=params_a, confiance=0.8)
    r2 = req(structured_params=params_b, confiance=0.9)
    result = deduplicate_requirements([r1, r2], THRESHOLD)
    assert len(result) == 2


def test_differing_min_count_not_merged():
    params_a = {"min_count": {"brut": "3", "valeur": 3}}
    params_b = {"min_count": {"brut": "5", "valeur": 5}}
    r1 = req(structured_params=params_a)
    r2 = req(structured_params=params_b)
    result = deduplicate_requirements([r1, r2], THRESHOLD)
    assert len(result) == 2


def test_matching_amounts_allows_merge():
    params = {"min_amount_mad": {"brut": "1 000 000 DH", "valeur": 1_000_000.0}}
    r1 = req(structured_params=params, confiance=0.7)
    r2 = req(structured_params=params, confiance=0.95)
    result = deduplicate_requirements([r1, r2], THRESHOLD)
    assert len(result) == 1


def test_one_has_amount_other_does_not_not_merged():
    r1 = req(structured_params={"min_amount_mad": {"brut": "500k", "valeur": 500_000.0}})
    r2 = req(structured_params={})
    result = deduplicate_requirements([r1, r2], THRESHOLD)
    assert len(result) == 2


# ── File / page isolation ─────────────────────────────────────────────────────

def test_different_files_not_merged():
    r1 = req(file_id="file-a")
    r2 = req(file_id="file-b")
    result = deduplicate_requirements([r1, r2], THRESHOLD)
    assert len(result) == 2


def test_different_pages_not_merged():
    r1 = req(page=1)
    r2 = req(page=2)
    result = deduplicate_requirements([r1, r2], THRESHOLD)
    assert len(result) == 2


# ── Three-window scenario ─────────────────────────────────────────────────────

def test_three_windows_same_requirement_keeps_one():
    """Same requirement extracted from 3 overlapping windows → 1 survivor."""
    excerpt = "Fournir le registre du commerce."
    r1 = req(extrait=excerpt, confiance=0.7)
    r2 = req(extrait=excerpt, confiance=0.9)
    r3 = req(extrait=excerpt, confiance=0.8)
    result = deduplicate_requirements([r1, r2, r3], THRESHOLD)
    assert len(result) == 1
    assert result[0].confiance == 0.9


# ── Conflicting deadlines (via TenderFields) ──────────────────────────────────

def test_conflicting_deadlines_recorded(tmp_path):
    """This tests the orchestrator's merge logic via the TenderFields model."""
    from app.extraction.models import TenderFields
    from app.extraction.orchestrator import _merge_scalar
    from app.extraction.windower import Window
    from app.ingestion.models import Page

    page = Page(file_id="f", num=1, method="native", text="")
    win = Window(pages=[page], file_id="f", page_start=1, page_end=1, text="")

    tf = TenderFields(reference="REF-001")
    _merge_scalar(tf, "reference", "REF-002", win)

    assert len(tf.conflicts) == 1
    conflict = tf.conflicts[0]
    assert conflict["field"] == "reference"
    assert conflict["value_a"] == "REF-001"
    assert conflict["value_b"] == "REF-002"
