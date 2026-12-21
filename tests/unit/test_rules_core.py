"""Unit tests for rules R7, R2/R3, R6, dispatch and purity (steering §10, §14)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import Config
from app.rules import (
    DateLimite,
    Document,
    Profile,
    Qualification,
    Reference,
    Requirement,
    RuleConfig,
    check_document,
    check_qualification,
    check_r7_guard,
    evaluate_requirement,
    evaluate_requirements,
)


# ── Helpers ────────────────────────────────────────────────────────────────────

def make_rules_config(**overrides) -> RuleConfig:
    values = dict(
        known_doc_types=frozenset({"attestation_fiscale", "attestation_cnss"}),
        days_needed={"attestation_fiscale": 5, "attestation_cnss": 10},
        qualification_order={"BTP": ("B1", "B2", "B3")},
    )
    values.update(overrides)
    return RuleConfig(**values)


def make_req(
    params: dict,
    *,
    categorie: str = "administratif",
    state: str = "verified",
    confiance: float = 0.9,
    eliminatoire: bool = False,
    ocr_confirmed: bool = False,
    req_id: str | None = "req-1",
) -> Requirement:
    return Requirement(
        categorie=categorie,
        texte="Exigence de test",
        eliminatoire=eliminatoire,
        confiance=confiance,
        verification_state=state,  # type: ignore[arg-type]
        structured_params=params,
        id=req_id,
        ocr_confirmed=ocr_confirmed,
    )


def make_profile(**overrides) -> Profile:
    values = dict(
        id="p1",
        documents=[Document("attestation_fiscale", date(2026, 5, 1))],
        qualifications=[Qualification("BTP", "B2")],
    )
    values.update(overrides)
    return Profile(**values)


def doc_req(**kwargs) -> Requirement:
    return make_req({"required_doc_type": "attestation_fiscale"}, **kwargs)


DEADLINE = DateLimite(valeur=date(2026, 4, 1), verification_state="verified")


# ── R7 guard ───────────────────────────────────────────────────────────────────

def test_r7_unknown_category_is_a_verifier():
    req = make_req({"required_doc_type": "attestation_fiscale"}, categorie="inconnue")
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R7"
    assert check.statut == "À vérifier"
    assert "Catégorie inconnue" in check.justification


@pytest.mark.parametrize("state", ["pending", "failed", "image_only"])
def test_r7_unverified_states_are_a_verifier(state):
    req = doc_req(state=state)
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R7"
    assert check.statut == "À vérifier"


def test_r7_confidence_below_threshold_is_a_verifier():
    req = doc_req(confiance=0.69)
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R7"
    assert check.statut == "À vérifier"
    assert "0.69" in check.justification and "0.7" in check.justification


def test_r7_confidence_equal_to_threshold_passes_guard():
    req = doc_req(confiance=0.70)
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R3"
    assert check.statut == "Conforme"


def test_r7_unknown_doc_type_is_a_verifier():
    req = make_req({"required_doc_type": "attestation_inconnue"})
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R7"
    assert check.statut == "À vérifier"
    assert "non reconnu" in check.justification


def test_r7_empty_doc_type_config_is_a_verifier():
    req = doc_req()
    rules_config = make_rules_config(known_doc_types=frozenset())
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), rules_config)
    assert check.rule_id == "R7"
    assert check.statut == "À vérifier"
    assert "non configurée" in check.justification


def test_r7_non_string_doc_type_is_a_verifier():
    req = make_req({"required_doc_type": 123})
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R7"
    assert check.statut == "À vérifier"


def test_r7_no_usable_params_is_a_verifier():
    req = make_req({})
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R7"
    assert check.statut == "À vérifier"
    assert "Aucun paramètre" in check.justification


def test_r7_guard_returns_none_for_valid_requirement():
    req = doc_req()
    assert check_r7_guard(req, make_profile(), Config(), make_rules_config()) is None


def test_r7_sets_ids_review_state_and_gravity():
    req = doc_req(categorie="inconnue", eliminatoire=True)
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.requirement_id == "req-1"
    assert check.profile_id == "p1"
    assert check.review_state == "unreviewed"
    assert check.gravite == "éliminatoire"


# ── R2 / R3 documents ──────────────────────────────────────────────────────────

def test_r2_absent_document_is_manquant():
    req = doc_req(eliminatoire=True)
    profile = make_profile(documents=[])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R2"
    assert check.statut == "Manquant"
    assert check.gravite == "éliminatoire"
    assert "attestation_fiscale" in check.justification


def test_r2_absent_document_gravity_defaults_to_majeur():
    req = doc_req(eliminatoire=False)
    check = evaluate_requirement(req, make_profile(documents=[]), DEADLINE, Config(), make_rules_config())
    assert check.gravite == "majeur"


def test_r3_document_expiring_after_deadline_is_conforme():
    req = doc_req()
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R3"
    assert check.statut == "Conforme"
    assert "01/05/2026" in check.justification and "01/04/2026" in check.justification


def test_r3_same_day_expiry_boundary_is_conforme():
    req = doc_req()
    profile = make_profile(documents=[Document("attestation_fiscale", date(2026, 4, 1))])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), make_rules_config())
    assert check.statut == "Conforme"


def test_r3_expiry_before_deadline_is_expire():
    req = doc_req()
    profile = make_profile(documents=[Document("attestation_fiscale", date(2026, 3, 31))])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R3"
    assert check.statut == "Expiré"
    assert "31/03/2026" in check.justification


def test_r3_no_expiry_date_is_a_verifier():
    req = doc_req()
    profile = make_profile(documents=[Document("attestation_fiscale", None)])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R3"
    assert check.statut == "À vérifier"
    assert "sans date d'expiration" in check.justification


@pytest.mark.parametrize("deadline", [
    None,
    DateLimite(valeur=date(2026, 4, 1), verification_state="failed"),
    DateLimite(valeur=date(2026, 4, 1), verification_state="ocr_only", ocr_confirmed=False),
])
def test_r3_unverified_deadline_is_a_verifier(deadline):
    req = doc_req()
    check = evaluate_requirement(req, make_profile(), deadline, Config(), make_rules_config())
    assert check.rule_id == "R3"
    assert check.statut == "À vérifier"
    assert "Date limite non vérifiée" in check.justification


def test_r3_plain_date_is_treated_as_verified():
    req = doc_req()
    check = evaluate_requirement(req, make_profile(), date(2026, 4, 1), Config(), make_rules_config())
    assert check.statut == "Conforme"


def test_r3_ocr_confirmed_deadline_is_usable():
    req = doc_req()
    deadline = DateLimite(valeur=date(2026, 4, 1), verification_state="ocr_only", ocr_confirmed=True)
    check = evaluate_requirement(req, make_profile(), deadline, Config(), make_rules_config())
    assert check.statut == "Conforme"


def test_r2_multiple_documents_one_valid_is_conforme():
    req = doc_req()
    profile = make_profile(documents=[
        Document("attestation_fiscale", date(2026, 3, 1)),
        Document("attestation_fiscale", date(2026, 6, 1)),
    ])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), make_rules_config())
    assert check.statut == "Conforme"
    assert "01/06/2026" in check.justification


def test_r2_multiple_documents_expired_and_no_expiry_is_a_verifier():
    req = doc_req()
    profile = make_profile(documents=[
        Document("attestation_fiscale", date(2026, 3, 1)),
        Document("attestation_fiscale", None),
    ])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), make_rules_config())
    assert check.statut == "À vérifier"


def test_r2_doc_type_matching_is_normalized():
    req = doc_req()
    profile = make_profile(documents=[Document("Attestation Fiscale", date(2026, 5, 1))])
    check = evaluate_requirement(req, profile, DEADLINE, Config(), make_rules_config())
    assert check.statut == "Conforme"


def test_ocr_only_absent_document_is_manquant_with_warning():
    req = doc_req(state="ocr_only")
    check = evaluate_requirement(req, make_profile(documents=[]), DEADLINE, Config(), make_rules_config())
    assert check.statut == "Manquant"
    assert check.warnings and "OCR" in check.warnings[0]


def test_ocr_only_present_document_stays_a_verifier_until_confirmed():
    req = doc_req(state="ocr_only")
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R3"
    assert check.statut == "À vérifier"
    assert "OCR non confirmé" in check.justification
    assert check.warnings and "OCR" in check.warnings[0]


def test_ocr_only_confirmed_document_is_compared():
    req = doc_req(state="ocr_only", ocr_confirmed=True)
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.statut == "Conforme"
    assert check.warnings and "OCR" in check.warnings[0]


def test_check_document_without_doc_type_is_a_verifier():
    req = make_req({})
    check = check_document(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R2"
    assert check.statut == "À vérifier"


# ── R6 qualification ───────────────────────────────────────────────────────────

def _qual_req(classe: str = "B2", secteur: str = "BTP", **kwargs) -> Requirement:
    return make_req(
        {"required_qualification": {"brut": f"qualification {classe}", "secteur": secteur, "classe": classe}},
        categorie="qualification",
        **kwargs,
    )


def test_r6_equal_class_is_conforme():
    check = evaluate_requirement(_qual_req("B2"), make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R6"
    assert check.statut == "Conforme"


def test_r6_higher_class_is_conforme():
    check = evaluate_requirement(_qual_req("B1"), make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.statut == "Conforme"


def test_r6_lower_class_is_non_conforme():
    check = evaluate_requirement(_qual_req("B3"), make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R6"
    assert check.statut == "Non conforme"
    assert "B2" in check.justification and "B3" in check.justification


def test_r6_absent_qualification_is_non_conforme():
    profile = make_profile(qualifications=[Qualification("IT", "B3")])
    check = evaluate_requirement(_qual_req("B2"), profile, DEADLINE, Config(), make_rules_config())
    assert check.rule_id == "R6"
    assert check.statut == "Non conforme"
    assert "absente" in check.justification


def test_r6_sector_order_not_configured_is_a_verifier():
    rules_config = make_rules_config(qualification_order={})
    check = evaluate_requirement(_qual_req("B2"), make_profile(), DEADLINE, Config(), rules_config)
    assert check.rule_id == "R6"
    assert check.statut == "À vérifier"
    assert "non configuré" in check.justification


def test_r6_required_class_missing_from_order_is_a_verifier():
    rules_config = make_rules_config(qualification_order={"BTP": ("B1", "B2")})
    check = evaluate_requirement(_qual_req("B3"), make_profile(), DEADLINE, Config(), rules_config)
    assert check.rule_id == "R6"
    assert check.statut == "À vérifier"


def test_r6_profile_class_unknown_with_below_class_is_a_verifier():
    profile = make_profile(qualifications=[Qualification("BTP", "B1"), Qualification("BTP", "X9")])
    check = evaluate_requirement(_qual_req("B2"), profile, DEADLINE, Config(), make_rules_config())
    assert check.statut == "À vérifier"
    assert "X9" in check.justification


def test_r6_unknown_profile_class_but_known_class_satisfies_is_conforme():
    profile = make_profile(qualifications=[Qualification("BTP", "B3"), Qualification("BTP", "X9")])
    check = evaluate_requirement(_qual_req("B2"), profile, DEADLINE, Config(), make_rules_config())
    assert check.statut == "Conforme"


def test_r6_duplicate_order_config_is_a_verifier():
    rules_config = make_rules_config(qualification_order={"BTP": ("B1", "B1", "B2")})
    check = evaluate_requirement(_qual_req("B2"), make_profile(), DEADLINE, Config(), rules_config)
    assert check.statut == "À vérifier"


def test_r6_invalid_qualification_shape_is_a_verifier():
    req = make_req({"required_qualification": "B2"}, categorie="qualification")
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.statut == "À vérifier"


def test_r6_ocr_unconfirmed_is_a_verifier_and_confirmed_is_compared():
    req = _qual_req("B2", state="ocr_only")
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.statut == "À vérifier"
    req_ok = _qual_req("B2", state="ocr_only", ocr_confirmed=True)
    check_ok = evaluate_requirement(req_ok, make_profile(), DEADLINE, Config(), make_rules_config())
    assert check_ok.statut == "Conforme"


def test_check_qualification_normalizes_sector_case():
    check = check_qualification(_qual_req("b2", "btp"), make_profile(), DEADLINE, Config(), make_rules_config())
    assert check.statut == "Conforme"


# ── Dispatch, combination, order ───────────────────────────────────────────────

def test_combined_passing_conditions_are_conforme():
    req = make_req({
        "required_doc_type": "attestation_fiscale",
        "required_qualification": {"brut": "qualification B2", "secteur": "BTP", "classe": "B2"},
        "min_count": {"brut": "1 marché", "valeur": 1},
        "min_amount_mad": {"brut": "1 MDH", "valeur": Decimal("1000000")},
        "max_age_years": {"brut": "5 ans", "valeur": 5},
    })
    profile = make_profile(
        references=[Reference(montant=Decimal("2000000"), annee=2022)]
    )
    check = evaluate_requirement(req, profile, DEADLINE, Config(), make_rules_config())
    assert check.statut == "Conforme"
    assert check.rule_id == "R3+R6+R5"


def test_combined_definite_failure_beats_unchecked_condition():
    req = make_req({
        "required_doc_type": "attestation_fiscale",
        "required_qualification": {"brut": "qualification B2", "secteur": "BTP", "classe": "B2"},
    })
    profile = make_profile(documents=[], qualifications=[])
    rules_config = make_rules_config(qualification_order={})
    check = evaluate_requirement(req, profile, DEADLINE, Config(), rules_config)
    assert check.statut == "Manquant"
    assert check.rule_id == "R2+R6"
    assert "attestation_fiscale" in check.justification
    assert "non configuré" in check.justification


def test_combined_passing_and_unchecked_is_a_verifier():
    req = make_req({
        "required_doc_type": "attestation_fiscale",
        "required_qualification": {"brut": "qualification B2", "secteur": "BTP", "classe": "B2"},
    })
    rules_config = make_rules_config(qualification_order={})
    check = evaluate_requirement(req, make_profile(), DEADLINE, Config(), rules_config)
    assert check.statut == "À vérifier"
    assert check.rule_id == "R3+R6"


def test_evaluate_requirements_preserves_order():
    reqs = [
        doc_req(req_id="r1"),
        make_req({}, req_id="r2"),
        _qual_req("B2", req_id="r3"),
    ]
    checks = evaluate_requirements(reqs, make_profile(), DEADLINE, Config(), make_rules_config())
    assert [c.requirement_id for c in checks] == ["r1", "r2", "r3"]
    assert [c.statut for c in checks] == ["Conforme", "À vérifier", "Conforme"]
    assert all(c.profile_id == "p1" for c in checks)


def test_rules_are_pure_no_forbidden_imports_or_clock():
    import ast

    rules_dir = Path(__file__).resolve().parents[2] / "app" / "rules"
    forbidden_modules = ("app.llm", "app.db", "app.api", "app.ui")
    forbidden_calls = ("datetime.now", "date.today", "time.time")
    for path in sorted(rules_dir.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                names = []
            for name in names:
                for forbidden in forbidden_modules:
                    assert not (
                        name == forbidden or name.startswith(forbidden + ".")
                    ), f"{path.name} imports {name}"
        for token in forbidden_calls:
            assert token not in source, f"{path.name} contains clock call {token}"
