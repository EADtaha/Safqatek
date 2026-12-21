"""Unit tests for app.llm.schema — Pydantic output model validation."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from app.llm.schema import (
    BrutValeur,
    BrutValeurInt,
    LLMCritere,
    LLMRequirement,
    LLMResponse,
    LLMSource,
    LLMTender,
    StructuredParams,
)


# ── Helpers ────────────────────────────────────────────────────────────────────

def minimal_requirement(**overrides) -> dict:
    base = {
        "categorie": "administratif",
        "texte": "Fournir le registre du commerce.",
        "eliminatoire": True,
        "source": {"page": 3, "extrait": "Fournir le registre du commerce."},
        "confiance": 0.95,
        "structured_params": {
            "similarity_required": False,
        },
    }
    base.update(overrides)
    return base


def minimal_response(**overrides) -> dict:
    base = {
        "tender": {
            "reference": None,
            "maitre_ouvrage": None,
            "objet": None,
            "date_limite": None,
            "caution_provisoire": None,
        },
        "requirements": [minimal_requirement()],
        "criteres_attribution": [],
    }
    base.update(overrides)
    return base


# ── Happy path ────────────────────────────────────────────────────────────────

def test_valid_full_response_parses():
    r = LLMResponse.model_validate(minimal_response())
    assert len(r.requirements) == 1
    assert r.requirements[0].categorie == "administratif"
    assert r.requirements[0].confiance == 0.95


def test_all_null_tender_fields_accepted():
    r = LLMResponse.model_validate(minimal_response())
    assert r.tender.reference is None
    assert r.tender.date_limite is None


def test_all_five_categories_accepted():
    for cat in ["administratif", "technique", "financier", "qualification", "delai"]:
        req = minimal_requirement(categorie=cat)
        parsed = LLMRequirement.model_validate(req)
        assert parsed.categorie == cat


def test_confidence_zero_accepted():
    req = minimal_requirement(confiance=0.0)
    parsed = LLMRequirement.model_validate(req)
    assert parsed.confiance == 0.0


def test_confidence_one_accepted():
    req = minimal_requirement(confiance=1.0)
    parsed = LLMRequirement.model_validate(req)
    assert parsed.confiance == 1.0


def test_null_structured_params_subfields_accepted():
    req = minimal_requirement(structured_params={
        "min_amount_mad": None,
        "min_count": None,
        "max_age_years": None,
        "required_doc_type": None,
        "required_qualification": None,
        "similarity_required": False,
    })
    parsed = LLMRequirement.model_validate(req)
    assert parsed.structured_params.min_amount_mad is None


def test_empty_requirements_list_accepted():
    r = LLMResponse.model_validate(minimal_response(requirements=[]))
    assert r.requirements == []


def test_critere_with_null_ponderation_accepted():
    data = minimal_response(criteres_attribution=[
        {"libelle": "Expérience", "ponderation": None, "page": 7}
    ])
    r = LLMResponse.model_validate(data)
    assert r.criteres_attribution[0].ponderation is None


# ── extra="forbid" ────────────────────────────────────────────────────────────

def test_extra_field_on_response_rejected():
    data = minimal_response(unknown_field="surprise")
    with pytest.raises(ValidationError):
        LLMResponse.model_validate(data)


def test_extra_field_on_requirement_rejected():
    req = minimal_requirement(surprise="x")
    data = minimal_response(requirements=[req])
    with pytest.raises(ValidationError):
        LLMResponse.model_validate(data)


def test_extra_field_on_structured_params_rejected():
    req = minimal_requirement(structured_params={"similarity_required": False, "extra": 1})
    data = minimal_response(requirements=[req])
    with pytest.raises(ValidationError):
        LLMResponse.model_validate(data)


def test_extra_field_on_source_rejected():
    req = minimal_requirement(source={"page": 1, "extrait": "text", "sneaky": True})
    data = minimal_response(requirements=[req])
    with pytest.raises(ValidationError):
        LLMResponse.model_validate(data)


# ── Confidence bounds ─────────────────────────────────────────────────────────

def test_confidence_below_zero_rejected():
    req = minimal_requirement(confiance=-0.01)
    with pytest.raises(ValidationError):
        LLMRequirement.model_validate(req)


def test_confidence_above_one_rejected():
    req = minimal_requirement(confiance=1.001)
    with pytest.raises(ValidationError):
        LLMRequirement.model_validate(req)


# ── String length bounds ──────────────────────────────────────────────────────

def test_texte_over_2000_chars_rejected():
    req = minimal_requirement(texte="x" * 2001)
    with pytest.raises(ValidationError):
        LLMRequirement.model_validate(req)


def test_texte_exactly_2000_chars_accepted():
    req = minimal_requirement(texte="x" * 2000)
    parsed = LLMRequirement.model_validate(req)
    assert len(parsed.texte) == 2000


def test_extrait_over_500_chars_rejected():
    req = minimal_requirement(source={"page": 1, "extrait": "x" * 501})
    with pytest.raises(ValidationError):
        LLMRequirement.model_validate(req)


def test_extrait_exactly_500_chars_accepted():
    req = minimal_requirement(source={"page": 1, "extrait": "x" * 500})
    parsed = LLMRequirement.model_validate(req)
    assert len(parsed.source.extrait) == 500


# ── Category validation ───────────────────────────────────────────────────────

def test_invalid_category_rejected():
    req = minimal_requirement(categorie="juridique")
    with pytest.raises(ValidationError):
        LLMRequirement.model_validate(req)


def test_empty_string_category_rejected():
    req = minimal_requirement(categorie="")
    with pytest.raises(ValidationError):
        LLMRequirement.model_validate(req)


# ── Page number ───────────────────────────────────────────────────────────────

def test_page_must_be_integer():
    req = minimal_requirement(source={"page": "three", "extrait": "text"})
    with pytest.raises(ValidationError):
        LLMRequirement.model_validate(req)


def test_page_null_rejected():
    req = minimal_requirement(source={"page": None, "extrait": "text"})
    with pytest.raises(ValidationError):
        LLMRequirement.model_validate(req)


# ── JSON round-trip ───────────────────────────────────────────────────────────

def test_json_round_trip():
    r = LLMResponse.model_validate(minimal_response())
    serialised = r.model_dump_json()
    r2 = LLMResponse.model_validate_json(serialised)
    assert r2.requirements[0].texte == r.requirements[0].texte
