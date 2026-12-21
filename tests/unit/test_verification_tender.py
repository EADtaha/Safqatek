"""Unit tests for tender-level verification (date limite, caution provisoire)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.config import Config
from app.extraction.models import TenderFields
from app.extraction.orchestrator import _merge_tender_fields_from_llm
from app.extraction.windower import Window
from app.ingestion.models import Page
from app.llm.schema import LLMCautionProvisoire, LLMDateLimite, LLMTender
from app.rules import (
    Document,
    Guarantee,
    Profile,
    Qualification,
    Requirement,
    RuleConfig,
    check_caution,
    evaluate_requirement,
)
from app.verification import (
    verify_caution_provisoire,
    verify_date_limite,
    verify_tender_fields,
)


def page(
    text: str,
    num: int = 1,
    file_id: str = "f1",
    method: str = "native",
) -> Page:
    return Page(file_id=file_id, num=num, method=method, text=text)  # type: ignore[arg-type]


def date_entry(brut: str | None, page_num: int | None = 1, file_id: str | None = "f1", valeur=None) -> dict:
    return {"brut": brut, "valeur": valeur, "page": page_num, "file_id": file_id}


def caution_entry(
    brut: str | None,
    page_num: int | None = 1,
    file_id: str | None = "f1",
    montant=None,
    forme=None,
) -> dict:
    return {
        "brut": brut, "montant": montant, "forme": forme,
        "page": page_num, "file_id": file_id,
    }


# ── Date limite ────────────────────────────────────────────────────────────────

def test_date_verified_with_textual_french_date():
    pages = [page("Date limite de dépôt : 15 mars 2026 à 10h00.")]
    result = verify_date_limite(
        date_entry("15 mars 2026", valeur="2099-12-31"), pages
    )
    assert result.verification_state == "verified"
    assert result.valeur == date(2026, 3, 15)
    assert result.brut == "15 mars 2026"
    assert result.page == 1 and result.file_id == "f1"
    assert result.reasons == []


@pytest.mark.parametrize("brut,expected", [
    ("15/03/2026", date(2026, 3, 15)),
    ("1er janvier 2026", date(2026, 1, 1)),
    ("2026-03-15", date(2026, 3, 15)),
])
def test_date_parses_supported_formats(brut, expected):
    pages = [page(f"Date limite : {brut}.")]
    result = verify_date_limite(date_entry(brut), pages)
    assert result.verification_state == "verified"
    assert result.valeur == expected


def test_date_brut_must_match_source_exactly_after_normalization():
    pages = [page("Date limite : 15\u00a0mars\u00a02026.")]
    result = verify_date_limite(date_entry("15 mars 2026"), pages)
    assert result.verification_state == "verified"


def test_date_1_5_vs_1_6_style_mismatch_fails():
    pages = [page("Date limite : 15 mars 2026.")]
    result = verify_date_limite(date_entry("16 mars 2026"), pages)
    assert result.verification_state == "failed"
    assert result.valeur is None
    assert "brut_not_in_source" in result.reasons


def test_date_missing_brut_fails():
    pages = [page("Date limite : 15 mars 2026.")]
    for entry in (date_entry(None), date_entry("   ")):
        result = verify_date_limite(entry, pages)
        assert result.verification_state == "failed"
        assert "brut_missing" in result.reasons


def test_date_invalid_page_fails():
    pages = [page("Date limite : 15 mars 2026.")]
    assert "page_invalid" in verify_date_limite(date_entry("15 mars 2026", page_num=None), pages).reasons
    assert "page_invalid" in verify_date_limite(date_entry("15 mars 2026", page_num=0), pages).reasons
    assert "page_not_found" in verify_date_limite(date_entry("15 mars 2026", page_num=9), pages).reasons
    assert "page_not_found" in verify_date_limite(
        date_entry("15 mars 2026", file_id="other"), pages
    ).reasons


def test_date_ambiguous_page_without_file_id_fails():
    pages = [
        page("Date limite : 15 mars 2026.", num=1, file_id="f1"),
        page("Date limite : 16 mars 2026.", num=1, file_id="f2"),
    ]
    result = verify_date_limite(date_entry("15 mars 2026", file_id=None), pages)
    assert result.verification_state == "failed"
    assert "page_ambiguous" in result.reasons


def test_date_without_file_id_resolves_unique_page():
    pages = [
        page("Date limite : 15 mars 2026.", num=1, file_id="f1"),
        page("Autre page.", num=2, file_id="f1"),
    ]
    result = verify_date_limite(date_entry("15 mars 2026", file_id=None), pages)
    assert result.verification_state == "verified"
    assert result.file_id == "f1"


def test_date_image_page_is_image_only():
    pages = [page("", method="image")]
    result = verify_date_limite(date_entry("15 mars 2026"), pages)
    assert result.verification_state == "image_only"
    assert result.valeur is None
    assert "page_image_only" in result.reasons


def test_date_ocr_page_is_ocr_only():
    pages = [page("Date limite : 15 mars 2026.", method="ocr")]
    result = verify_date_limite(date_entry("15 mars 2026"), pages)
    assert result.verification_state == "ocr_only"
    assert result.valeur == date(2026, 3, 15)


def test_date_empty_native_page_fails():
    pages = [page("   ")]
    result = verify_date_limite(date_entry("15 mars 2026"), pages)
    assert result.verification_state == "failed"
    assert "page_empty" in result.reasons


def test_date_unparseable_brut_on_page_fails():
    pages = [page("Date limite : 15/13/2026.")]
    result = verify_date_limite(date_entry("15/13/2026"), pages)
    assert result.verification_state == "failed"
    assert "date_unparseable_or_ambiguous" in result.reasons


def test_date_two_dates_in_brut_are_ambiguous():
    brut = "15 mars 2026 ou 16 mars 2026"
    pages = [page(f"Date limite : {brut}.")]
    result = verify_date_limite(date_entry(brut), pages)
    assert result.verification_state == "failed"
    assert "date_unparseable_or_ambiguous" in result.reasons


def test_date_page_break_uses_next_page():
    pages = [
        page("La date limite de dépôt est fixée au", num=1),
        page("15 mars 2026 à 10h00.", num=2),
    ]
    result = verify_date_limite(date_entry("au 15 mars 2026"), pages)
    assert result.verification_state == "verified"
    assert result.used_next_page is True
    assert result.valeur == date(2026, 3, 15)


def test_date_page_break_does_not_use_other_file():
    pages = [
        page("La date limite de dépôt est fixée au", num=1, file_id="f1"),
        page("15 mars 2026 à 10h00.", num=2, file_id="f2"),
    ]
    result = verify_date_limite(date_entry("au 15 mars 2026"), pages)
    assert result.verification_state == "failed"
    assert "brut_not_in_source" in result.reasons


def test_date_conflict_is_failed_not_resolved():
    pages = [page("Date limite : 15 mars 2026.")]
    conflicts = [{"field": "date_limite", "value_a": {}, "value_b": {}}]
    result = verify_date_limite(date_entry("15 mars 2026"), pages, conflicts=conflicts)
    assert result.verification_state == "failed"
    assert result.valeur is None
    assert "conflict" in result.reasons


def test_date_other_field_conflict_does_not_block():
    pages = [page("Date limite : 15 mars 2026.")]
    conflicts = [{"field": "reference", "value_a": "A", "value_b": "B"}]
    result = verify_date_limite(date_entry("15 mars 2026"), pages, conflicts=conflicts)
    assert result.verification_state == "verified"


def test_date_absent_returns_none():
    assert verify_date_limite(None, [page("texte")]) is None


def test_date_explicit_file_id_argument_is_used():
    pages = [page("Date limite : 15 mars 2026.", file_id="f1")]
    entry = {"brut": "15 mars 2026", "page": 1}
    result = verify_date_limite(entry, pages, file_id="f1")
    assert result.verification_state == "verified"


# ── Caution provisoire ─────────────────────────────────────────────────────────

CAUTION_TEXT = (
    "Caution provisoire : 1,5 MDH sous forme de caution bancaire, "
    "à joindre au dossier."
)
CAUTION_BRUT = "Caution provisoire : 1,5 MDH sous forme de caution bancaire"


def test_caution_verified_amount_recomputed_and_form_checked():
    pages = [page(CAUTION_TEXT)]
    result = verify_caution_provisoire(
        caution_entry(CAUTION_BRUT, montant=999999, forme="caution bancaire"), pages
    )
    assert result.verification_state == "verified"
    assert result.montant == Decimal("1500000.0")
    assert result.forme == "caution bancaire"
    assert result.reasons == []


@pytest.mark.parametrize("brut,expected", [
    ("Caution : 1 500 000,00 DH", Decimal("1500000.00")),
    ("Caution : 1.500.000", Decimal("1500000")),
])
def test_caution_parses_money_formats(brut, expected):
    pages = [page(f"{brut} exigée.")]
    result = verify_caution_provisoire(caution_entry(brut), pages)
    assert result.verification_state == "verified"
    assert result.montant == expected


def test_caution_form_only_without_number_is_verified():
    brut = "Caution provisoire sous forme de caution bancaire"
    pages = [page(f"{brut}.")]
    result = verify_caution_provisoire(caution_entry(brut, forme="caution bancaire"), pages)
    assert result.verification_state == "verified"
    assert result.montant is None
    assert result.forme == "caution bancaire"


def test_caution_montant_claimed_without_number_in_brut_fails():
    brut = "Caution provisoire obligatoire"
    pages = [page(f"{brut}.")]
    result = verify_caution_provisoire(caution_entry(brut, montant=50000), pages)
    assert result.verification_state == "failed"
    assert "amount_not_in_brut" in result.reasons


@pytest.mark.parametrize("brut", [
    "Caution : 1.500 DH",
    "Caution : 2 %",
    "Caution : 2 pour cent",
    "Caution : 1 500 EUR",
    "Caution : entre 1 et 2 MDH",
])
def test_caution_ambiguous_or_foreign_amount_fails(brut):
    pages = [page(f"{brut} exigée.")]
    result = verify_caution_provisoire(caution_entry(brut), pages)
    assert result.verification_state == "failed"
    assert "amount_unparseable_or_ambiguous" in result.reasons


def test_caution_form_not_in_brut_fails():
    pages = [page(CAUTION_TEXT)]
    result = verify_caution_provisoire(
        caution_entry(CAUTION_BRUT, forme="chèque certifié"), pages
    )
    assert result.verification_state == "failed"
    assert "form_not_in_brut" in result.reasons


def test_caution_non_string_form_fails():
    pages = [page(CAUTION_TEXT)]
    result = verify_caution_provisoire(caution_entry(CAUTION_BRUT, forme=123), pages)
    assert result.verification_state == "failed"
    assert "form_invalid" in result.reasons


def test_caution_blank_form_is_treated_as_absent():
    pages = [page(CAUTION_TEXT)]
    result = verify_caution_provisoire(caution_entry(CAUTION_BRUT, forme="  "), pages)
    assert result.verification_state == "verified"
    assert result.forme is None


def test_caution_brut_not_in_source_fails():
    pages = [page(CAUTION_TEXT)]
    result = verify_caution_provisoire(
        caution_entry("Caution provisoire : 2 MDH sous forme de caution bancaire"),
        pages,
    )
    assert result.verification_state == "failed"
    assert "brut_not_in_source" in result.reasons


def test_caution_image_ocr_empty_and_missing_pages():
    image = verify_caution_provisoire(caution_entry(CAUTION_BRUT), [page("", method="image")])
    assert image.verification_state == "image_only"
    ocr = verify_caution_provisoire(
        caution_entry(CAUTION_BRUT), [page(CAUTION_TEXT, method="ocr")]
    )
    assert ocr.verification_state == "ocr_only"
    empty = verify_caution_provisoire(caution_entry(CAUTION_BRUT), [page("")])
    assert empty.verification_state == "failed" and "page_empty" in empty.reasons
    missing = verify_caution_provisoire(
        caution_entry(CAUTION_BRUT, page_num=7), [page(CAUTION_TEXT)]
    )
    assert missing.verification_state == "failed" and "page_not_found" in missing.reasons


def test_caution_missing_brut_and_invalid_page_fail():
    result = verify_caution_provisoire(caution_entry(None), [page(CAUTION_TEXT)])
    assert result.verification_state == "failed"
    assert "brut_missing" in result.reasons
    result = verify_caution_provisoire(
        caution_entry(CAUTION_BRUT, page_num=None), [page(CAUTION_TEXT)]
    )
    assert "page_invalid" in result.reasons


def test_caution_conflict_is_failed():
    pages = [page(CAUTION_TEXT)]
    conflicts = [{"field": "caution_provisoire", "value_a": {}, "value_b": {}}]
    result = verify_caution_provisoire(
        caution_entry(CAUTION_BRUT), pages, conflicts=conflicts
    )
    assert result.verification_state == "failed"
    assert result.montant is None and result.forme is None
    assert "conflict" in result.reasons


def test_caution_page_break_uses_next_page():
    pages = [
        page("Caution provisoire : 50 000 DH sous forme", num=1),
        page("de caution bancaire.", num=2),
    ]
    result = verify_caution_provisoire(
        caution_entry("Caution provisoire : 50 000 DH sous forme de caution bancaire"),
        pages,
    )
    assert result.verification_state == "verified"
    assert result.used_next_page is True
    assert result.montant == Decimal("50000")
    assert result.forme is None


def test_caution_absent_returns_none():
    assert verify_caution_provisoire(None, [page("texte")]) is None


# ── verify_tender_fields + orchestrator provenance ─────────────────────────────

def test_verify_tender_fields_combines_and_ignores_other_conflicts():
    pages = [page(f"Date limite : 15 mars 2026. {CAUTION_TEXT}")]
    tf = TenderFields(
        date_limite=date_entry("15 mars 2026"),
        caution_provisoire=caution_entry(CAUTION_BRUT, forme="caution bancaire"),
        conflicts=[{"field": "reference", "value_a": "A", "value_b": "B"}],
    )
    verified = verify_tender_fields(tf, pages)
    assert verified.date_limite.verification_state == "verified"
    assert verified.caution_provisoire.verification_state == "verified"


def test_verify_tender_fields_conflict_blocks_only_that_field():
    pages = [page(f"Date limite : 15 mars 2026. {CAUTION_TEXT}")]
    tf = TenderFields(
        date_limite=date_entry("15 mars 2026"),
        caution_provisoire=caution_entry(CAUTION_BRUT, forme="caution bancaire"),
        conflicts=[{"field": "date_limite", "value_a": {}, "value_b": {}}],
    )
    verified = verify_tender_fields(tf, pages)
    assert verified.date_limite.verification_state == "failed"
    assert verified.caution_provisoire.verification_state == "verified"


def test_verify_tender_fields_accepts_dict_and_absent_fields():
    assert verify_tender_fields({}, [page("texte")]) == verify_tender_fields(
        TenderFields(), [page("texte")]
    )
    assert verify_tender_fields(TenderFields(), [page("texte")]).date_limite is None


def test_orchestrator_adds_file_id_to_tender_fields():
    tf = TenderFields()
    win = Window(
        pages=[page("Date limite : 15 mars 2026.")],
        file_id="f1", page_start=1, page_end=1, text="",
    )
    tender = LLMTender(
        reference=None, maitre_ouvrage=None, objet=None,
        date_limite=LLMDateLimite(brut="15 mars 2026", valeur="2026-03-15", page=1),
        caution_provisoire=LLMCautionProvisoire(brut="Caution 50 000 DH", montant=50000, forme=None, page=1),
    )
    _merge_tender_fields_from_llm(tf, tender, win)
    assert tf.date_limite["file_id"] == "f1"
    assert tf.caution_provisoire["file_id"] == "f1"


# ── Wiring into the rules engine ───────────────────────────────────────────────

def test_verified_date_drives_r3_expiry():
    pages = [page("Date limite : 15 mars 2026.")]
    deadline = verify_date_limite(date_entry("15 mars 2026"), pages)
    req = Requirement(
        categorie="administratif", texte="Attestation", eliminatoire=False,
        confiance=0.9, verification_state="verified",
        structured_params={"required_doc_type": "attestation_fiscale"},
    )
    config = Config()
    rc = RuleConfig(known_doc_types=frozenset({"attestation_fiscale"}))
    profile = Profile(
        id="p1",
        documents=[Document("attestation_fiscale", date(2026, 3, 15))],
    )
    check = evaluate_requirement(req, profile, deadline, config, rc)
    assert check.statut == "Conforme"  # same-day expiry boundary


def test_ocr_date_stays_a_verifier_until_confirmed_in_rules():
    pages = [page("Date limite : 15 mars 2026.", method="ocr")]
    deadline = verify_date_limite(date_entry("15 mars 2026"), pages)
    req = Requirement(
        categorie="administratif", texte="Attestation", eliminatoire=False,
        confiance=0.9, verification_state="verified",
        structured_params={"required_doc_type": "attestation_fiscale"},
    )
    config = Config()
    rc = RuleConfig(known_doc_types=frozenset({"attestation_fiscale"}))
    profile = Profile(
        id="p1",
        documents=[Document("attestation_fiscale", date(2026, 4, 1))],
    )
    check = evaluate_requirement(req, profile, deadline, config, rc)
    assert check.statut == "À vérifier"
    deadline.ocr_confirmed = True
    check2 = evaluate_requirement(req, profile, deadline, config, rc)
    assert check2.statut == "Conforme"


def test_verified_caution_drives_r4():
    pages = [page(CAUTION_TEXT)]
    caution = verify_caution_provisoire(
        caution_entry(CAUTION_BRUT, forme="caution bancaire"), pages
    )
    profile = Profile(
        id="p1",
        guarantees=[Guarantee("M-1", Decimal("1500000"), "Caution bancaire")],
    )
    check = check_caution(caution, profile, Config(), RuleConfig(), "M-1")
    assert check.statut == "Conforme"
    mismatch = check_caution(caution, profile, Config(), RuleConfig(), "M-2")
    assert mismatch.statut == "Manquant"


def test_conflicted_date_yields_a_verifier_in_rules():
    pages = [page("Date limite : 15 mars 2026.")]
    conflicts = [{"field": "date_limite", "value_a": {}, "value_b": {}}]
    deadline = verify_date_limite(date_entry("15 mars 2026"), pages, conflicts=conflicts)
    req = Requirement(
        categorie="administratif", texte="Attestation", eliminatoire=False,
        confiance=0.9, verification_state="verified",
        structured_params={"required_doc_type": "attestation_fiscale"},
    )
    profile = Profile(
        id="p1", documents=[Document("attestation_fiscale", date(2026, 4, 1))]
    )
    check = evaluate_requirement(
        req, profile, deadline, Config(),
        RuleConfig(known_doc_types=frozenset({"attestation_fiscale"})),
    )
    assert check.statut == "À vérifier"
