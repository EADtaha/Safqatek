"""Unit tests for the end-to-end pure analysis pipeline (app/analysis.py)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.analysis import analyze_dossier
from app.config import Config, DocumentTypeInfo, DomainData
from app.extraction.models import (
    ExtractedRequirement,
    ExtractionResult,
    FailedWindow,
    TenderFields,
)
from app.ingestion.models import Page
from app.rules import Document, Guarantee, Profile, Reference


def make_req(
    extrait: str,
    params: dict,
    *,
    page: int = 1,
    file_id: str = "f1",
    texte: str = "Exigence",
    categorie: str = "administratif",
    eliminatoire: bool = False,
) -> ExtractedRequirement:
    return ExtractedRequirement(
        categorie=categorie,  # type: ignore[arg-type]
        texte=texte,
        eliminatoire=eliminatoire,
        file_id=file_id,
        page=page,
        extrait_source=extrait,
        confiance=0.9,
        structured_params=params,
    )


def make_extraction(
    requirements: list,
    tender_fields: TenderFields | None = None,
    failed_windows: list | None = None,
) -> ExtractionResult:
    return ExtractionResult(
        requirements=requirements,
        tender_fields=tender_fields or TenderFields(),
        failed_windows=failed_windows or [],
        windows_total=1,
        windows_succeeded=1 if not failed_windows else 0,
    )


def make_domain(**overrides) -> DomainData:
    values = dict(
        document_types={
            "attestation_fiscale": DocumentTypeInfo("Attestation fiscale", 5),
        },
        eliminatory_keywords=(),
        qualification_order={"BTP": ("B1", "B2", "B3")},
    )
    values.update(overrides)
    return DomainData(**values)


DOC_TEXT = "La société doit fournir l'attestation fiscale en cours de validité."
DEADLINE_TEXT = "Date limite : 15 mars 2026."
CAUTION_TEXT = "Caution provisoire : 50 000 DH sous forme de caution bancaire."
FULL_TEXT = f"{DEADLINE_TEXT} {CAUTION_TEXT} {DOC_TEXT}"


# ── Happy path ─────────────────────────────────────────────────────────────────

def test_end_to_end_happy_path_with_tender_fields():
    pages = [Page("f1", 1, "native", FULL_TEXT)]
    tender = TenderFields(
        date_limite={"brut": "15 mars 2026", "valeur": "2099-01-01", "page": 1, "file_id": "f1"},
        caution_provisoire={
            "brut": "Caution provisoire : 50 000 DH sous forme de caution bancaire",
            "montant": 1, "forme": "caution bancaire", "page": 1, "file_id": "f1",
        },
    )
    req = make_req(DOC_TEXT, {"required_doc_type": "attestation_fiscale"})
    extraction = make_extraction([req], tender)
    profile = Profile(
        id="p1",
        documents=[Document("attestation_fiscale", date(2026, 5, 1))],
        guarantees=[Guarantee("M-1", Decimal("50000"), "Caution bancaire")],
    )
    result = analyze_dossier(
        extraction, pages, profile, Config(), make_domain(),
        today=date(2026, 3, 1), tender_reference="M-1",
    )

    assert result.tender.date_limite.verification_state == "verified"
    assert result.tender.date_limite.valeur == date(2026, 3, 15)
    assert result.tender.caution_provisoire.verification_state == "verified"
    assert result.tender.caution_provisoire.montant == Decimal("50000")

    assert len(result.requirements) == 1
    row = result.requirements[0]
    assert row.verification.state == "verified"
    assert row.check.rule_id == "R3"
    assert row.check.statut == "Conforme"
    assert result.caution_check is not None
    assert result.caution_check.rule_id == "R4"
    assert result.caution_check.statut == "Conforme"
    assert result.checks == [row.check, result.caution_check]
    assert result.global_alert.triggered is False
    assert result.failed_windows == []


def test_input_requirement_is_not_mutated():
    pages = [Page("f1", 1, "native", DOC_TEXT)]
    req = make_req(DOC_TEXT, {"required_doc_type": "attestation_fiscale"})
    extraction = make_extraction([req])
    profile = Profile(id="p1", documents=[Document("attestation_fiscale", date(2026, 5, 1))])
    result = analyze_dossier(
        extraction, pages, profile, Config(), make_domain(), today=date(2026, 3, 1)
    )
    assert req.verification_state == "pending"
    assert result.requirements[0].requirement is not req
    assert result.requirements[0].requirement.verification_state == "verified"


def test_verified_params_recomputed_from_brut_not_llm_valeur():
    text = (
        "Le candidat doit justifier de 2 marchés similaires de 1,5 MDH "
        "réalisés au cours des 5 dernières années."
    )
    pages = [Page("f1", 1, "native", text)]
    req = make_req(
        text,
        {
            "min_count": {"brut": "2 marchés", "valeur": 999},
            "min_amount_mad": {"brut": "1,5 MDH", "valeur": 1},
            "max_age_years": {"brut": "5 dernières années", "valeur": 99},
            "similarity_required": False,
        },
        categorie="technique",
    )
    profile = Profile(
        id="p1",
        references=[
            Reference(montant=Decimal("1500000"), annee=2023),
            Reference(montant=Decimal("2000000"), annee=2022),
        ],
    )
    result = analyze_dossier(
        make_extraction([req]), pages, profile, Config(), make_domain(),
        today=date(2026, 3, 1),
    )
    row = result.requirements[0]
    assert row.verification.state == "verified"
    assert row.requirement.structured_params["min_amount_mad"]["valeur"] == Decimal("1500000.0")
    assert row.requirement.structured_params["min_count"]["valeur"] == 2
    assert row.requirement.structured_params["max_age_years"]["valeur"] == 5
    assert row.check.rule_id == "R5"
    # No date_limite in tender → age filter cannot use deadline → À vérifier.
    assert row.check.statut == "À vérifier"


# ── Failure paths and invariants ───────────────────────────────────────────────

def test_hallucinated_excerpt_fails_verification_and_triggers_r7():
    pages = [Page("f1", 1, "native", DOC_TEXT)]
    req = make_req(
        "Les références techniques doivent être déposées au bureau.",
        {"required_doc_type": "attestation_fiscale"},
    )
    profile = Profile(id="p1", documents=[])
    result = analyze_dossier(
        make_extraction([req]), pages, profile, Config(), make_domain(),
        today=date(2026, 3, 1),
    )
    row = result.requirements[0]
    assert row.verification.state == "failed"
    assert row.requirement.verification_state == "failed"
    assert row.check.rule_id == "R7"
    assert row.check.statut == "À vérifier"


def test_missing_document_triggers_r1_alert():
    pages = [Page("f1", 1, "native", f"{DEADLINE_TEXT} {DOC_TEXT}")]
    tender = TenderFields(
        date_limite={"brut": "15 mars 2026", "valeur": "2026-03-15", "page": 1, "file_id": "f1"}
    )
    req = make_req(DOC_TEXT, {"required_doc_type": "attestation_fiscale"}, eliminatoire=True)
    result = analyze_dossier(
        make_extraction([req], tender), pages, Profile(id="p1"), Config(),
        make_domain(), today=date(2026, 3, 12),
    )
    row = result.requirements[0]
    assert row.check.statut == "Manquant"
    assert row.check.gravite == "éliminatoire"
    assert result.global_alert.missing_documents == ["attestation_fiscale"]
    assert result.global_alert.days_left == 3
    assert result.global_alert.days_needed == 5
    assert result.global_alert.triggered is True


def test_deadline_conflict_keeps_checks_at_a_verifier():
    pages = [Page("f1", 1, "native", f"{DEADLINE_TEXT} {DOC_TEXT}")]
    tender = TenderFields(
        date_limite={"brut": "15 mars 2026", "valeur": "2026-03-15", "page": 1, "file_id": "f1"},
        conflicts=[{"field": "date_limite", "value_a": {}, "value_b": {}}],
    )
    req = make_req(DOC_TEXT, {"required_doc_type": "attestation_fiscale"})
    profile = Profile(
        id="p1", documents=[Document("attestation_fiscale", date(2026, 5, 1))]
    )
    result = analyze_dossier(
        make_extraction([req], tender), pages, profile, Config(), make_domain(),
        today=date(2026, 3, 1),
    )
    assert result.tender.date_limite.verification_state == "failed"
    assert result.requirements[0].check.statut == "À vérifier"
    # No missing document is established, so R1 does not raise an alert, but it
    # still surfaces the unverified deadline instead of staying silent.
    assert result.global_alert.triggered is False
    assert "date limite non vérifiée" in result.global_alert.message
    assert result.global_alert.days_left is None


def test_ocr_page_propagates_ocr_only_state_to_rules():
    pages = [Page("f1", 1, "native", DEADLINE_TEXT), Page("f1", 2, "ocr", DOC_TEXT)]
    tender = TenderFields(
        date_limite={"brut": "15 mars 2026", "valeur": "2026-03-15", "page": 1, "file_id": "f1"}
    )
    req = make_req(DOC_TEXT, {"required_doc_type": "attestation_fiscale"}, page=2)
    profile = Profile(
        id="p1", documents=[Document("attestation_fiscale", date(2026, 5, 1))]
    )
    result = analyze_dossier(
        make_extraction([req], tender), pages, profile, Config(), make_domain(),
        today=date(2026, 3, 1),
    )
    row = result.requirements[0]
    assert row.verification.state == "ocr_only"
    assert row.requirement.verification_state == "ocr_only"
    assert row.check.rule_id == "R3"
    assert row.check.statut == "À vérifier"
    assert any("OCR" in warning for warning in row.check.warnings)


def test_image_only_page_propagates_state_and_fails_r7():
    pages = [Page("f1", 1, "image", "")]
    req = make_req("Extrait illisible sur page image.", {"required_doc_type": "attestation_fiscale"})
    result = analyze_dossier(
        make_extraction([req]), pages, Profile(id="p1"), Config(), make_domain(),
        today=date(2026, 3, 1),
    )
    row = result.requirements[0]
    assert row.verification.state == "image_only"
    assert row.requirement.verification_state == "image_only"
    assert row.check.rule_id == "R7"
    assert row.check.statut == "À vérifier"


def test_caution_mismatch_is_non_conforme_and_included_in_checks():
    pages = [Page("f1", 1, "native", CAUTION_TEXT)]
    tender = TenderFields(
        caution_provisoire={
            "brut": "Caution provisoire : 50 000 DH sous forme de caution bancaire",
            "montant": 50000, "forme": "caution bancaire", "page": 1, "file_id": "f1",
        }
    )
    profile = Profile(
        id="p1", guarantees=[Guarantee("M-1", Decimal("40000"), "Caution bancaire")]
    )
    result = analyze_dossier(
        make_extraction([], tender), pages, profile, Config(), make_domain(),
        today=date(2026, 3, 1), tender_reference="M-1",
    )
    assert result.caution_check is not None
    assert result.caution_check.statut == "Non conforme"
    assert result.checks == [result.caution_check]


def test_absent_caution_produces_no_r4_check():
    pages = [Page("f1", 1, "native", DEADLINE_TEXT)]
    tender = TenderFields(
        date_limite={"brut": "15 mars 2026", "valeur": "2026-03-15", "page": 1, "file_id": "f1"}
    )
    result = analyze_dossier(
        make_extraction([], tender), pages, Profile(id="p1"), Config(),
        make_domain(), today=date(2026, 3, 1),
    )
    assert result.caution_check is None
    assert result.checks == []
    assert result.global_alert.triggered is False


def test_omission_guard_reports_uncovered_eliminatory_keyword():
    pages = [Page("f1", 1, "native", f"{DEADLINE_TEXT} {CAUTION_TEXT}")]
    domain = make_domain(eliminatory_keywords=("caution provisoire",))
    result = analyze_dossier(
        make_extraction([]), pages, Profile(id="p1"), Config(), domain,
        today=date(2026, 3, 1),
    )
    assert [(c.page, c.keyword) for c in result.omission_candidates] == [
        (1, "caution provisoire")
    ]


def test_omission_guard_ignores_keyword_covered_by_requirement():
    pages = [Page("f1", 1, "native", f"{DEADLINE_TEXT} {CAUTION_TEXT}")]
    domain = make_domain(eliminatory_keywords=("caution provisoire",))
    req = make_req(
        CAUTION_TEXT,
        {"required_doc_type": "attestation_fiscale"},
        texte="Fournir la caution provisoire exigée",
    )
    profile = Profile(
        id="p1", documents=[Document("attestation_fiscale", date(2026, 5, 1))]
    )
    result = analyze_dossier(
        make_extraction([req]), pages, profile, Config(), domain,
        today=date(2026, 3, 1),
    )
    assert result.omission_candidates == []


def test_failed_windows_are_preserved():
    failure = FailedWindow(
        page_start=2, page_end=3, file_id="f1",
        reason="llm_timeout", detail="timed out",
    )
    result = analyze_dossier(
        make_extraction([], failed_windows=[failure]),
        [Page("f1", 1, "native", "texte")],
        Profile(id="p1"), Config(), make_domain(), today=date(2026, 3, 1),
    )
    assert result.failed_windows == [failure]
