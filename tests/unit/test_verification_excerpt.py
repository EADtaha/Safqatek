"""Unit tests for excerpt verification (steering §9)."""

from __future__ import annotations

from decimal import Decimal

from app.config import Config
from app.extraction.models import ExtractedRequirement
from app.ingestion.models import Page
from app.verification import verify_excerpt, verify_requirement, verify_requirements


# ── Helpers ────────────────────────────────────────────────────────────────────

def make_page(text: str, num: int = 1, file_id: str = "f1", method: str = "native") -> Page:
    return Page(file_id=file_id, num=num, method=method, text=text)


def make_req(
    extrait: str,
    page: int = 1,
    file_id: str = "f1",
    structured_params: dict | None = None,
    texte: str = "Exigence administrative",
) -> ExtractedRequirement:
    return ExtractedRequirement(
        categorie="administratif",
        texte=texte,
        eliminatoire=False,
        file_id=file_id,
        page=page,
        extrait_source=extrait,
        confiance=0.9,
        structured_params=structured_params or {},
    )


def cfg(fuzzy_threshold: int = 85) -> Config:
    c = Config()
    c.FUZZY_THRESHOLD = fuzzy_threshold
    return c


SOURCE = "La société doit fournir le registre du commerce et l'attestation fiscale."


# ── Excerpt checks ────────────────────────────────────────────────────────────

def test_exact_excerpt_is_verified():
    result = verify_excerpt(SOURCE, "f1", 1, [make_page(SOURCE)], cfg())
    assert result.state == "verified"
    assert result.reasons == []


def test_excerpt_verified_after_normalization():
    page_text = (
        "Règle-\nment n° 05/2026 : le montant exigé est de "
        "1\u00a0500\u00a0000,00\u00a0DH."
    )
    excerpt = "reglement n 05/2026 le montant exige est de 1 500 000,00 dh"
    result = verify_excerpt(excerpt, "f1", 1, [make_page(page_text)], cfg())
    assert result.state == "verified"


def test_short_excerpt_fails():
    page = make_page("Fournir le registre du commerce.")
    result = verify_excerpt("registre", "f1", 1, [page], cfg())
    assert result.state == "failed"
    assert "excerpt_too_short" in result.reasons


def test_excerpt_longer_than_source_fails():
    page = make_page("Registre du commerce.")
    excerpt = "La société doit fournir le registre du commerce et l'attestation fiscale."
    result = verify_excerpt(excerpt, "f1", 1, [page], cfg())
    assert result.state == "failed"
    assert "excerpt_longer_than_source" in result.reasons


def test_dissimilar_excerpt_fails_fuzzy_match():
    page = make_page(SOURCE)
    excerpt = "Les références techniques doivent être déposées au bureau."
    result = verify_excerpt(excerpt, "f1", 1, [page], cfg())
    assert result.state == "failed"
    assert "excerpt_mismatch" in result.reasons


def test_number_1_5_is_not_accepted_for_1_6():
    page = make_page("Le montant minimal exigé est de 1,5 MDH pour ce marché.")
    excerpt = "Le montant minimal exigé est de 1,6 MDH pour ce marché."
    result = verify_excerpt(excerpt, "f1", 1, [page], cfg())
    assert result.state == "failed"
    assert "number_not_found_in_source" in result.reasons


def test_number_must_match_whole_token_not_substring():
    page = make_page("Le montant minimal exigé est de 21,5 MDH pour ce marché.")
    excerpt = "Le montant minimal exigé est de 1,5 MDH pour ce marché."
    result = verify_excerpt(excerpt, "f1", 1, [page], cfg())
    assert result.state == "failed"
    assert "number_not_found_in_source" in result.reasons


def test_date_mismatch_with_same_numbers_fails():
    page = make_page("La date limite est fixée au 15 avril 2026 pour ce dossier.")
    excerpt = "La date limite est fixée au 15 mars 2026 pour ce dossier."
    result = verify_excerpt(excerpt, "f1", 1, [page], cfg())
    assert result.state == "failed"
    assert "date_not_found_in_source" in result.reasons


def test_matching_numeric_date_is_verified():
    text = "Date limite de dépôt : 15/03/2026 à midi."
    result = verify_excerpt(text, "f1", 1, [make_page(text)], cfg())
    assert result.state == "verified"


def test_changed_numeric_date_fails():
    page = make_page("Date limite de dépôt : 15/03/2026 à midi.")
    excerpt = "Date limite de dépôt : 16/03/2026 à midi."
    result = verify_excerpt(excerpt, "f1", 1, [page], cfg())
    assert result.state == "failed"
    assert "date_not_found_in_source" in result.reasons


def test_sentence_cut_by_page_break_verifies_with_next_page():
    p1 = make_page(
        "Les pièces administratives exigées sont le registre", num=1
    )
    p2 = make_page(
        "du commerce et l'attestation fiscale en cours de validité.", num=2
    )
    excerpt = (
        "Les pièces administratives exigées sont le registre du commerce "
        "et l'attestation fiscale en cours de validité."
    )
    result = verify_excerpt(excerpt, "f1", 1, [p1, p2], cfg())
    assert result.state == "verified"
    assert result.used_next_page is True


def test_next_page_from_other_file_is_not_used():
    p1 = make_page(
        "Les pièces administratives exigées sont le registre", num=1, file_id="f1"
    )
    p2 = make_page(
        "du commerce et l'attestation fiscale en cours de validité.", num=2, file_id="f2"
    )
    excerpt = (
        "Les pièces administratives exigées sont le registre du commerce "
        "et l'attestation fiscale en cours de validité."
    )
    result = verify_excerpt(excerpt, "f1", 1, [p1, p2], cfg())
    assert result.state == "failed"


def test_missing_page_fails():
    result = verify_excerpt(SOURCE, "f1", 9, [make_page(SOURCE)], cfg())
    assert result.state == "failed"
    assert "page_not_found" in result.reasons


def test_image_page_returns_image_only():
    page = make_page("", method="image")
    result = verify_excerpt(SOURCE, "f1", 1, [page], cfg())
    assert result.state == "image_only"
    assert "page_image_only" in result.reasons


def test_ocr_page_that_matches_returns_ocr_only():
    page = make_page(SOURCE, method="ocr")
    result = verify_excerpt(SOURCE, "f1", 1, [page], cfg())
    assert result.state == "ocr_only"


def test_native_page_with_empty_text_fails():
    result = verify_excerpt(SOURCE, "f1", 1, [make_page("")], cfg())
    assert result.state == "failed"
    assert "page_empty" in result.reasons


def test_fuzzy_threshold_comes_from_config():
    page = make_page(SOURCE)
    excerpt = "La société doit fournir le registre du négoce et l'attestation fiscale."
    assert verify_excerpt(excerpt, "f1", 1, [page], cfg(100)).state == "failed"
    assert verify_excerpt(excerpt, "f1", 1, [page], cfg(80)).state == "verified"


# ── Requirement-level verification + structured params ────────────────────────

def test_requirement_verified_with_recomputed_params():
    source = (
        "Le montant minimal exigé est de 1,5 MDH avec au moins 2 marchés "
        "de 5 dernières années et la qualification B2 requise."
    )
    excerpt = source
    params = {
        "min_amount_mad": {"brut": "1,5 MDH", "valeur": 999999},  # LLM valeur ignored
        "min_count": {"brut": "au moins 2 marchés", "valeur": 999},
        "max_age_years": {"brut": "5 dernières années", "valeur": 99},
        "required_doc_type": None,
        "required_qualification": {
            "brut": "qualification B2", "secteur": "BTP", "classe": "B2",
        },
        "similarity_required": False,
    }
    req = make_req(excerpt, structured_params=params)
    result = verify_requirement(req, [make_page(source)], cfg())
    assert result.state == "verified"
    assert result.verified_params["min_amount_mad"]["valeur"] == Decimal("1500000.0")
    assert result.verified_params["min_count"]["valeur"] == 2
    assert result.verified_params["max_age_years"]["valeur"] == 5
    assert result.verified_params["required_qualification"]["classe"] == "B2"
    assert all(c.ok for c in result.param_checks)


def test_brut_missing_from_excerpt_fails_requirement():
    source = "Le montant minimal exigé est de 1,5 MDH pour ce marché."
    params = {"min_amount_mad": {"brut": "2,5 MDH", "valeur": 2500000}}
    req = make_req(source, structured_params=params)
    result = verify_requirement(req, [make_page(source)], cfg())
    assert result.state == "failed"
    assert result.verified_params["min_amount_mad"] is None
    assert "param_min_amount_mad:brut_not_in_excerpt" in result.reasons


def test_ambiguous_amount_flags_requirement():
    source = "Le montant exigé pour ce marché est de 1.500 DH exactement."
    params = {"min_amount_mad": {"brut": "1.500 DH", "valeur": 1500}}
    req = make_req(source, structured_params=params)
    result = verify_requirement(req, [make_page(source)], cfg())
    assert result.state == "failed"
    assert result.verified_params["min_amount_mad"] is None
    assert "param_min_amount_mad:unparseable_or_ambiguous" in result.reasons


def test_decimal_count_is_rejected():
    source = "Le candidat doit justifier de 2,5 marchés similaires réalisés."
    params = {"min_count": {"brut": "2,5 marchés", "valeur": 2.5}}
    req = make_req(source, structured_params=params)
    result = verify_requirement(req, [make_page(source)], cfg())
    assert result.state == "failed"
    assert "param_min_count:unparseable_or_ambiguous" in result.reasons


def test_qualification_brut_missing_fails():
    source = "La qualification requise est la qualification B2 pour ce lot."
    params = {"required_qualification": {
        "brut": "qualification C3", "secteur": "BTP", "classe": "C3",
    }}
    req = make_req(source, structured_params=params)
    result = verify_requirement(req, [make_page(source)], cfg())
    assert result.state == "failed"
    assert result.verified_params["required_qualification"] is None


def test_non_brut_params_are_preserved():
    source = "Fournir l'attestation de la CNSS en cours de validité."
    params = {"required_doc_type": "attestation_cnss", "similarity_required": True}
    req = make_req(source, structured_params=params)
    result = verify_requirement(req, [make_page(source)], cfg())
    assert result.state == "verified"
    assert result.verified_params["required_doc_type"] == "attestation_cnss"
    assert result.verified_params["similarity_required"] is True


def test_failed_excerpt_ignores_structured_params():
    source = SOURCE
    excerpt = "Les références techniques du candidat doivent être déposées en deux exemplaires."
    params = {"min_amount_mad": {"brut": "1,5 MDH", "valeur": 1500000}}
    req = make_req(excerpt, structured_params=params)
    result = verify_requirement(req, [make_page(source)], cfg())
    assert result.state == "failed"
    assert result.verified_params["min_amount_mad"] is None
    assert result.param_checks == []


def test_image_requirement_is_image_only():
    req = make_req(SOURCE, structured_params=None)
    result = verify_requirement(req, [make_page("", method="image")], cfg())
    assert result.state == "image_only"


def test_verify_requirements_preserves_order():
    reqs = [make_req(SOURCE, page=1), make_req(SOURCE, page=2)]
    pages = [make_page(SOURCE, num=1), make_page(SOURCE, num=2)]
    results = verify_requirements(reqs, pages, cfg())
    assert len(results) == 2
    assert all(r.state == "verified" for r in results)
