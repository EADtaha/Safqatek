"""Unit tests for rules R4 (caution), R5 (references), R1 (deadline alert)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.config import Config
from app.rules import (
    CautionProvisoire,
    DateLimite,
    GlobalAlert,
    Guarantee,
    Profile,
    Reference,
    Requirement,
    RuleConfig,
    check_caution,
    check_deadline_alert,
    evaluate_requirement,
)


def make_profile(**overrides) -> Profile:
    values = dict(
        id="p1",
        references=[],
        guarantees=[Guarantee("M-1", Decimal("50000"), "Caution bancaire")],
    )
    values.update(overrides)
    return Profile(**values)


def make_ref_req(
    min_count: int | None = 2,
    min_amount: Decimal | None = None,
    max_age: int | None = None,
    *,
    similarity: bool = False,
    state: str = "verified",
    ocr_confirmed: bool = False,
) -> Requirement:
    params: dict = {}
    if min_count is not None:
        params["min_count"] = {"brut": f"{min_count} marchés", "valeur": min_count}
    if min_amount is not None:
        params["min_amount_mad"] = {"brut": f"{min_amount} MAD", "valeur": min_amount}
    if max_age is not None:
        params["max_age_years"] = {"brut": f"{max_age} ans", "valeur": max_age}
    params["similarity_required"] = similarity
    return Requirement(
        categorie="technique",
        texte="Références exigées",
        eliminatoire=False,
        confiance=0.9,
        verification_state=state,  # type: ignore[arg-type]
        structured_params=params,
        id="req-ref",
        ocr_confirmed=ocr_confirmed,
    )


DEADLINE = DateLimite(valeur=date(2026, 4, 1), verification_state="verified")
RULES_CONFIG = RuleConfig()


def ref(montant: Decimal | None, annee: int, objet: str = "Marché") -> Reference:
    return Reference(objet=objet, montant=montant, annee=annee)


# ── R4 caution provisoire ──────────────────────────────────────────────────────

def test_r4_matching_guarantee_is_conforme():
    caution = CautionProvisoire(Decimal("50000"), "Caution bancaire", "verified")
    check = check_caution(caution, make_profile(), Config(), RULES_CONFIG, "M-1")
    assert check.rule_id == "R4"
    assert check.statut == "Conforme"
    assert check.gravite == "majeur"
    assert check.requirement_id is None
    assert check.profile_id == "p1"


def test_r4_form_comparison_is_normalized():
    caution = CautionProvisoire(Decimal("50000"), "caution bancaire", "verified")
    check = check_caution(caution, make_profile(), Config(), RULES_CONFIG, "M-1")
    assert check.statut == "Conforme"


def test_r4_absent_guarantee_is_manquant():
    caution = CautionProvisoire(Decimal("50000"), "Caution bancaire", "verified")
    profile = make_profile(guarantees=[])
    check = check_caution(caution, profile, Config(), RULES_CONFIG, "M-1")
    assert check.rule_id == "R4"
    assert check.statut == "Manquant"
    assert "50000" in check.justification


def test_r4_guarantee_for_other_tender_is_not_matched():
    caution = CautionProvisoire(Decimal("50000"), "Caution bancaire", "verified")
    profile = make_profile(guarantees=[Guarantee("M-2", Decimal("50000"), "Caution bancaire")])
    check = check_caution(caution, profile, Config(), RULES_CONFIG, "M-1")
    assert check.statut == "Manquant"


def test_r4_amount_differs_is_non_conforme():
    caution = CautionProvisoire(Decimal("50000"), "Caution bancaire", "verified")
    profile = make_profile(guarantees=[Guarantee("M-1", Decimal("40000"), "Caution bancaire")])
    check = check_caution(caution, profile, Config(), RULES_CONFIG, "M-1")
    assert check.rule_id == "R4"
    assert check.statut == "Non conforme"
    assert "40000" in check.justification and "50000" in check.justification


def test_r4_form_differs_is_non_conforme():
    caution = CautionProvisoire(Decimal("50000"), "Caution bancaire", "verified")
    profile = make_profile(guarantees=[Guarantee("M-1", Decimal("50000"), "Chèque certifié")])
    check = check_caution(caution, profile, Config(), RULES_CONFIG, "M-1")
    assert check.statut == "Non conforme"
    assert "Chèque certifié" in check.justification


def test_r4_profile_missing_amount_is_non_conforme():
    caution = CautionProvisoire(Decimal("50000"), "Caution bancaire", "verified")
    profile = make_profile(guarantees=[Guarantee("M-1", None, "Caution bancaire")])
    check = check_caution(caution, profile, Config(), RULES_CONFIG, "M-1")
    assert check.statut == "Non conforme"
    assert "non renseigné" in check.justification


def test_r4_multiple_guarantees_one_matching_is_conforme():
    caution = CautionProvisoire(Decimal("50000"), "Caution bancaire", "verified")
    profile = make_profile(guarantees=[
        Guarantee("M-1", Decimal("40000"), "Caution bancaire"),
        Guarantee("M-1", Decimal("50000"), "Caution bancaire"),
    ])
    check = check_caution(caution, profile, Config(), RULES_CONFIG, "M-1")
    assert check.statut == "Conforme"


@pytest.mark.parametrize("state,confirmed", [
    ("pending", False), ("failed", False), ("image_only", False),
    ("ocr_only", False),
])
def test_r4_unverified_caution_is_a_verifier(state, confirmed):
    caution = CautionProvisoire(
        Decimal("50000"), "Caution bancaire", state, ocr_confirmed=confirmed
    )
    check = check_caution(caution, make_profile(), Config(), RULES_CONFIG, "M-1")
    assert check.rule_id == "R4"
    assert check.statut == "À vérifier"


def test_r4_ocr_confirmed_caution_is_compared_with_warning():
    caution = CautionProvisoire(
        Decimal("50000"), "Caution bancaire", "ocr_only", ocr_confirmed=True
    )
    check = check_caution(caution, make_profile(), Config(), RULES_CONFIG, "M-1")
    assert check.statut == "Conforme"
    assert check.warnings and "OCR" in check.warnings[0]


def test_r4_absent_caution_is_a_verifier():
    check = check_caution(None, make_profile(), Config(), RULES_CONFIG)
    assert check.rule_id == "R4"
    assert check.statut == "À vérifier"


def test_r4_no_usable_amount_or_form_is_a_verifier():
    caution = CautionProvisoire(None, None, "verified")
    check = check_caution(caution, make_profile(), Config(), RULES_CONFIG, "M-1")
    assert check.statut == "À vérifier"


def test_r4_invalid_amount_type_is_a_verifier():
    caution = CautionProvisoire(50000.0, "Caution bancaire", "verified")  # type: ignore[arg-type]
    check = check_caution(caution, make_profile(), Config(), RULES_CONFIG, "M-1")
    assert check.statut == "À vérifier"


def test_r4_only_form_required():
    caution = CautionProvisoire(None, "Caution bancaire", "verified")
    check = check_caution(caution, make_profile(), Config(), RULES_CONFIG, "M-1")
    assert check.statut == "Conforme"


# ── R5 references ──────────────────────────────────────────────────────────────

def test_r5_enough_references_is_conforme():
    req = make_ref_req(2, Decimal("1500000"), 5)
    profile = make_profile(references=[
        ref(Decimal("2000000"), 2022), ref(Decimal("1500000"), 2023),
    ])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.rule_id == "R5"
    assert check.statut == "Conforme"


def test_r5_exact_minimum_amount_boundary_counts():
    req = make_ref_req(1, Decimal("1500000"))
    profile = make_profile(references=[ref(Decimal("1500000"), 2023)])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "Conforme"


def test_r5_below_minimum_amount_does_not_count():
    req = make_ref_req(1, Decimal("1500000"))
    profile = make_profile(references=[ref(Decimal("1499999.99"), 2023)])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "Non conforme"


def test_r5_count_below_min_count_is_non_conforme():
    req = make_ref_req(2)
    profile = make_profile(references=[ref(Decimal("2000000"), 2023)])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.rule_id == "R5"
    assert check.statut == "Non conforme"
    assert "1 référence" in check.justification and "2 exigée" in check.justification


def test_r5_age_boundary_year_is_a_verifier_when_count_could_be_met():
    req = make_ref_req(2, None, 5)  # deadline 2026 -> boundary year 2021
    profile = make_profile(references=[
        ref(Decimal("2000000"), 2022),
        ref(Decimal("2000000"), 2021),
    ])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.rule_id == "R5"
    assert check.statut == "À vérifier"
    assert "2021" in check.justification


def test_r5_reference_before_boundary_year_does_not_count():
    req = make_ref_req(2, None, 5)
    profile = make_profile(references=[
        ref(Decimal("2000000"), 2022),
        ref(Decimal("2000000"), 2020),
    ])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "Non conforme"


def test_r5_boundary_reference_not_passing_amount_is_ignored():
    req = make_ref_req(2, Decimal("1500000"), 5)
    profile = make_profile(references=[
        ref(Decimal("2000000"), 2022),
        ref(Decimal("1000000"), 2021),  # boundary year but fails amount filter
    ])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "Non conforme"


def test_r5_boundary_reference_irrelevant_when_enough_clear_refs():
    req = make_ref_req(2, None, 5)
    profile = make_profile(references=[
        ref(Decimal("2000000"), 2022),
        ref(Decimal("2000000"), 2023),
        ref(Decimal("2000000"), 2021),
    ])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "Conforme"


def test_r5_unknown_reference_year_is_uncertain():
    req = make_ref_req(2, None, 5)
    profile = make_profile(references=[
        ref(Decimal("2000000"), 2022),
        ref(Decimal("2000000"), 0),
    ])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "À vérifier"


def test_r5_similarity_required_with_enough_refs_is_a_verifier():
    req = make_ref_req(1, Decimal("1000000"), similarity=True)
    profile = make_profile(references=[ref(Decimal("2000000"), 2023)])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "À vérifier"
    assert "similarité" in check.justification


def test_r5_similarity_required_with_insufficient_refs_is_non_conforme():
    req = make_ref_req(2, Decimal("1000000"), similarity=True)
    profile = make_profile(references=[ref(Decimal("2000000"), 2023)])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "Non conforme"


def test_r5_age_filter_with_unverified_deadline_is_a_verifier():
    req = make_ref_req(1, None, 5)
    profile = make_profile(references=[ref(Decimal("2000000"), 2023)])
    check = evaluate_requirement(req, profile, None, Config(), RULES_CONFIG)
    assert check.statut == "À vérifier"
    assert "Date limite non vérifiée" in check.justification


def test_r5_no_age_filter_does_not_need_deadline():
    req = make_ref_req(1)
    profile = make_profile(references=[ref(None, 2000)])
    check = evaluate_requirement(req, profile, None, Config(), RULES_CONFIG)
    assert check.statut == "Conforme"


def test_r5_reference_without_amount_does_not_pass_amount_filter():
    req = make_ref_req(1, Decimal("1000000"))
    profile = make_profile(references=[ref(None, 2023)])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "Non conforme"


def test_r5_zero_min_count_boundary_is_conforme():
    req = make_ref_req(0)
    check = evaluate_requirement(req, make_profile(references=[]), DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "Conforme"


@pytest.mark.parametrize("params", [
    {},
    {"min_amount_mad": {"brut": "1 MDH", "valeur": Decimal("1000000")}},
    {"min_count": {"brut": "2", "valeur": 2.5}},
    {"min_count": {"brut": "-1", "valeur": -1}},
    {"min_count": {"brut": "2", "valeur": True}},
    {"min_count": {"brut": "2", "valeur": 2},
     "min_amount_mad": {"brut": "1 MDH", "valeur": 1500000.0}},
    {"min_count": {"brut": "2", "valeur": 2},
     "max_age_years": {"brut": "-5", "valeur": -5}},
    {"min_count": {"brut": "2", "valeur": 2}, "similarity_required": "oui"},
])
def test_r5_invalid_params_are_a_verifier(params):
    req = Requirement(
        categorie="technique", texte="Références", eliminatoire=False, confiance=0.9,
        verification_state="verified", structured_params=params,
    )
    profile = make_profile(references=[ref(Decimal("2000000"), 2023)])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "À vérifier"


def test_r5_ocr_unconfirmed_is_a_verifier_and_confirmed_is_compared():
    profile = make_profile(references=[ref(Decimal("2000000"), 2023)])
    req = make_ref_req(1, state="ocr_only")
    check = evaluate_requirement(req, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check.statut == "À vérifier"
    assert check.warnings and "OCR" in check.warnings[0]
    req_ok = make_ref_req(1, state="ocr_only", ocr_confirmed=True)
    check_ok = evaluate_requirement(req_ok, profile, DEADLINE, Config(), RULES_CONFIG)
    assert check_ok.statut == "Conforme"


# ── R1 deadline global alert ───────────────────────────────────────────────────

DAYS = RuleConfig(days_needed={"attestation_fiscale": 5, "attestation_cnss": 10})


def test_r1_alert_triggered_when_days_left_below_days_needed():
    alert = check_deadline_alert(date(2026, 3, 29), DEADLINE, ["attestation_fiscale"], DAYS)
    assert isinstance(alert, GlobalAlert)
    assert alert.rule_id == "R1"
    assert alert.triggered is True
    assert alert.days_left == 3
    assert alert.days_needed == 5
    assert "3 jour" in alert.message and "5 jour" in alert.message
    assert alert.missing_documents == ["attestation_fiscale"]


def test_r1_boundary_days_left_equal_days_needed_not_triggered():
    alert = check_deadline_alert(date(2026, 3, 27), DEADLINE, ["attestation_fiscale"], DAYS)
    assert alert.days_left == 5
    assert alert.days_needed == 5
    assert alert.triggered is False


def test_r1_days_left_above_days_needed_not_triggered():
    alert = check_deadline_alert(date(2026, 3, 20), DEADLINE, ["attestation_fiscale"], DAYS)
    assert alert.days_left == 12
    assert alert.triggered is False


def test_r1_past_deadline_is_triggered():
    alert = check_deadline_alert(date(2026, 4, 2), DEADLINE, ["attestation_fiscale"], DAYS)
    assert alert.days_left == -1
    assert alert.triggered is True


def test_r1_multiple_missing_documents_estimates_are_summed():
    alert = check_deadline_alert(
        date(2026, 3, 17), DEADLINE, ["attestation_fiscale", "attestation_cnss"], DAYS
    )
    assert alert.days_needed == 15
    assert alert.days_left == 15
    assert alert.triggered is False
    alert2 = check_deadline_alert(
        date(2026, 3, 18), DEADLINE, ["attestation_fiscale", "attestation_cnss"], DAYS
    )
    assert alert2.days_left == 14
    assert alert2.triggered is True


def test_r1_duplicate_missing_documents_counted_once():
    alert = check_deadline_alert(
        date(2026, 3, 20), DEADLINE,
        ["attestation_fiscale", "Attestation Fiscale"], DAYS,
    )
    assert alert.missing_documents == ["attestation_fiscale"]
    assert alert.days_needed == 5


def test_r1_missing_estimate_shows_delai_non_estimable():
    alert = check_deadline_alert(date(2026, 3, 29), DEADLINE, ["attestation_cnss"], RuleConfig())
    assert alert.triggered is True
    assert "délai non estimable" in alert.message
    assert alert.days_needed is None
    assert alert.unestimated_documents == ["attestation_cnss"]


def test_r1_partial_estimate_marks_unestimated_documents():
    alert = check_deadline_alert(
        date(2026, 3, 29), DEADLINE, ["attestation_fiscale", "inconnue"], DAYS
    )
    assert alert.triggered is True
    assert alert.unestimated_documents == ["inconnue"]
    assert alert.days_needed is None
    assert "délai non estimable" in alert.message


def test_r1_no_missing_documents_never_triggers():
    alert = check_deadline_alert(date(2026, 3, 29), DEADLINE, [], DAYS)
    assert alert.triggered is False
    assert alert.days_needed == 0
    assert alert.missing_documents == []
    assert "Aucune pièce manquante" in alert.message


def test_r1_unverified_deadline_with_missing_documents_is_flagged():
    alert = check_deadline_alert(date(2026, 3, 29), None, ["attestation_fiscale"], DAYS)
    assert alert.triggered is True
    assert alert.days_left is None
    assert "délai non estimable" in alert.message
