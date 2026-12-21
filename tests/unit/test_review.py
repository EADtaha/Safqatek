"""Unit tests for human review and the append-only correction log (§11, I7)."""

from __future__ import annotations

import ast
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import Config
from app.review import (
    Correction,
    CorrectionLog,
    ReviewError,
    confirm_check,
    correct_check_field,
    correct_parameter,
    reject_check,
    replay_check,
)
from app.rules import Check, Document, Profile, Requirement, RuleConfig

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
DEADLINE = date(2026, 4, 1)
RC = RuleConfig(
    known_doc_types=frozenset({"attestation_fiscale", "attestation_cnss"}),
)


def make_check(**overrides) -> Check:
    values = dict(
        rule_id="R5",
        statut="Non conforme",
        justification="1 référence conforme sur 2 exigées.",
        gravite="majeur",
        id="c1",
        requirement_id="r1",
        profile_id="p1",
    )
    values.update(overrides)
    return Check(**values)


def refs_req(params: dict | None = None) -> Requirement:
    merged = {
        "min_count": {"brut": "2 marchés", "valeur": 2},
        "min_amount_mad": None,
        "max_age_years": None,
        "required_doc_type": None,
        "required_qualification": None,
        "similarity_required": False,
    }
    if params:
        merged.update(params)
    return Requirement(
        categorie="technique",
        texte="Deux marchés similaires.",
        eliminatoire=False,
        confiance=0.9,
        verification_state="verified",
        structured_params=merged,
    )


def profile_with_refs(count: int = 1) -> Profile:
    from app.rules import Reference

    return Profile(
        id="p1",
        references=[
            Reference(montant=Decimal("100000"), annee=2024) for _ in range(count)
        ],
    )


def doc_req(doc_type: str = "attestation_fiscale") -> Requirement:
    return Requirement(
        categorie="administratif",
        texte="Fournir la pièce.",
        eliminatoire=False,
        confiance=0.9,
        verification_state="verified",
        structured_params={
            "required_doc_type": doc_type,
            "similarity_required": False,
        },
    )


# ── Confirm / reject ───────────────────────────────────────────────────────────

def test_confirm_records_correction_and_leaves_machine_check_untouched():
    log = CorrectionLog()
    machine = make_check()
    corr = confirm_check(log, machine, horodatage=NOW, correction_id="cor1")

    assert corr.check_id == "c1"
    assert corr.field == "review_state"
    assert corr.ancienne_valeur == "unreviewed"
    assert corr.nouvelle_valeur == "confirmed"
    assert corr.horodatage == NOW and corr.id == "cor1"
    assert log.entries == (corr,)
    assert log.current_review_state("c1") == "confirmed"
    assert machine.review_state == "unreviewed"

    effective = replay_check(log, machine, refs_req(), profile_with_refs(), DEADLINE, Config(), RC)
    assert effective.review_state == "confirmed"
    assert effective.statut == "Non conforme"
    assert effective.justification == machine.justification
    assert effective.machine_check is machine
    assert effective.corrections == (corr,)


def test_reject_stays_visible_and_locks_the_line():
    log = CorrectionLog()
    machine = make_check()
    corr = reject_check(log, machine, horodatage=NOW)

    effective = replay_check(log, machine, refs_req(), profile_with_refs(), DEADLINE, Config(), RC)
    assert effective.review_state == "rejected"
    assert effective.statut == "Non conforme"
    assert log.for_check("c1") == (corr,)

    with pytest.raises(ReviewError, match="rejeté"):
        log.append(Correction("c1", "statut", "Non conforme", "Conforme", NOW))
    with pytest.raises(ReviewError, match="déjà revu"):
        confirm_check(log, machine, horodatage=NOW)


def test_confirm_or_reject_twice_is_refused():
    log = CorrectionLog()
    machine = make_check()
    confirm_check(log, machine, horodatage=NOW)
    with pytest.raises(ReviewError, match="déjà revu"):
        reject_check(log, machine, horodatage=NOW)
    with pytest.raises(ReviewError, match="déjà revu"):
        correct_check_field(log, machine, "statut", "Conforme", horodatage=NOW)
    assert len(log.entries) == 1


def test_check_without_id_is_refused():
    log = CorrectionLog()
    with pytest.raises(ReviewError, match="Identifiant"):
        confirm_check(log, make_check(id=None), horodatage=NOW)
    with pytest.raises(ReviewError, match="Identifiant"):
        reject_check(log, make_check(id="  "), horodatage=NOW)
    with pytest.raises(ReviewError, match="Identifiant"):
        replay_check(log, make_check(id=None), refs_req(), profile_with_refs(), DEADLINE, Config(), RC)


# ── Field corrections ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("field,new_value", [
    ("statut", "Conforme"),
    ("justification", "Vérifié manuellement sur pièce."),
    ("gravite", "éliminatoire"),
])
def test_correct_check_field_overlays_effective_check_only(field, new_value):
    log = CorrectionLog()
    machine = make_check()
    old_value = getattr(machine, field)
    corr = correct_check_field(log, machine, field, new_value, horodatage=NOW)

    assert corr.field == field
    assert corr.ancienne_valeur == old_value
    assert corr.nouvelle_valeur == new_value
    effective = replay_check(log, machine, refs_req(), profile_with_refs(), DEADLINE, Config(), RC)
    assert effective.review_state == "corrected"
    assert getattr(effective, field) == new_value
    assert getattr(machine, field) == old_value
    assert effective.machine_check is machine


@pytest.mark.parametrize("field,value", [
    ("statut", "OK"),
    ("gravite", "critique"),
    ("justification", "   "),
    ("justification", 12),
    ("review_state", "confirmed"),
    ("inconnu", "x"),
])
def test_correct_check_field_rejects_invalid_values(field, value):
    log = CorrectionLog()
    with pytest.raises(ReviewError):
        correct_check_field(log, make_check(), field, value, horodatage=NOW)
    assert log.entries == ()


def test_same_value_correction_is_refused():
    log = CorrectionLog()
    machine = make_check()
    with pytest.raises(ReviewError, match="Aucun changement"):
        correct_check_field(log, machine, "statut", machine.statut, horodatage=NOW)
    with pytest.raises(ReviewError, match="Aucun changement"):
        correct_parameter(
            log, machine, refs_req(), "min_count",
            {"brut": "2 marchés", "valeur": 2}, horodatage=NOW,
        )


# ── Parameter corrections rerun the rule ───────────────────────────────────────

def test_correct_parameter_reruns_rule_and_changes_status():
    log = CorrectionLog()
    requirement = refs_req()
    profile = profile_with_refs(count=1)
    machine = make_check(id="c1")  # mirrors the rule result: Non conforme
    before = replay_check(log, machine, requirement, profile, DEADLINE, Config(), RC)
    assert before.statut == "Non conforme"

    corr = correct_parameter(
        log, machine, requirement, "min_count", 1, horodatage=NOW, correction_id="cor1"
    )
    assert corr.field == "structured_params.min_count"
    assert corr.ancienne_valeur == {"brut": "2 marchés", "valeur": 2}
    assert corr.nouvelle_valeur == {"brut": None, "valeur": 1}

    after = replay_check(log, machine, requirement, profile, DEADLINE, Config(), RC)
    assert after.review_state == "corrected"
    assert after.rule_id == "R5"
    assert after.statut == "Conforme"
    assert "1" in after.justification
    assert after.machine_check is machine
    assert machine.statut == "Non conforme"
    # Original requirement and log values are not mutated.
    assert requirement.structured_params["min_count"] == {"brut": "2 marchés", "valeur": 2}
    corr.nouvelle_valeur["valeur"] = 99
    assert log.entries[0].nouvelle_valeur == {"brut": None, "valeur": 1}


def test_correct_parameter_reruns_document_rule():
    log = CorrectionLog()
    requirement = doc_req("attestation_fiscale")
    domain = RuleConfig(
        known_doc_types=frozenset({"attestation_fiscale", "attestation_cnss"})
    )
    profile = Profile(id="p1", documents=[Document("attestation_cnss", date(2026, 5, 1))])
    machine = Check(
        rule_id="R2", statut="Manquant", justification="Absente.",
        gravite="majeur", id="c2", requirement_id="r2", profile_id="p1",
    )
    correct_parameter(
        log, machine, requirement, "required_doc_type", "attestation_cnss",
        horodatage=NOW,
    )
    after = replay_check(log, machine, requirement, profile, DEADLINE, Config(), domain)
    assert after.rule_id == "R3"
    assert after.statut == "Conforme"
    assert "attestation_cnss" in after.justification


def test_correct_parameter_still_blocked_by_r7_when_unverified():
    log = CorrectionLog()
    requirement = refs_req()
    unverified = Requirement(
        categorie=requirement.categorie,
        texte=requirement.texte,
        eliminatoire=requirement.eliminatoire,
        confiance=requirement.confiance,
        verification_state="failed",
        structured_params=requirement.structured_params,
    )
    machine = make_check(id="c9")
    correct_parameter(log, machine, unverified, "min_count", 1, horodatage=NOW)
    after = replay_check(
        log, machine, unverified, profile_with_refs(), DEADLINE, Config(), RC
    )
    assert after.rule_id == "R7"
    assert after.statut == "À vérifier"


@pytest.mark.parametrize("name,value", [
    ("min_count", True),
    ("min_count", -1),
    ("min_count", 1.5),
    ("max_age_years", "3"),
    ("min_amount_mad", 10.0),
    ("min_amount_mad", True),
    ("min_amount_mad", -1),
    ("min_amount_mad", Decimal("NaN")),
    ("min_amount_mad", {"brut": 12, "valeur": 10}),
    ("required_doc_type", ""),
    ("required_doc_type", 5),
    ("required_qualification", {"secteur": "BTP"}),
    ("required_qualification", {"secteur": " ", "classe": "B2"}),
    ("similarity_required", "oui"),
])
def test_invalid_parameter_values_are_refused(name, value):
    log = CorrectionLog()
    with pytest.raises(ReviewError):
        correct_parameter(log, make_check(), refs_req(), name, value, horodatage=NOW)
    assert log.entries == ()


def test_valid_parameter_shapes_are_normalized():
    log = CorrectionLog()
    c1 = correct_parameter(
        log, make_check(id="c1"), refs_req(), "min_amount_mad", 5000, horodatage=NOW
    )
    assert c1.nouvelle_valeur == {"brut": None, "valeur": Decimal("5000")}
    c2 = correct_parameter(
        log, make_check(id="c2"), refs_req(), "min_amount_mad",
        {"brut": "5 000 DH", "valeur": Decimal("5000.00")}, horodatage=NOW,
    )
    assert c2.nouvelle_valeur == {"brut": "5 000 DH", "valeur": Decimal("5000.00")}
    c3 = correct_parameter(
        log, make_check(id="c3"), refs_req(), "min_amount_mad",
        {"valeur": 10}, horodatage=NOW,
    )
    assert c3.nouvelle_valeur == {"brut": None, "valeur": Decimal("10")}
    c4 = correct_parameter(
        log, make_check(id="c4"), refs_req(), "required_qualification",
        {"secteur": " BTP ", "classe": " B2 "}, horodatage=NOW,
    )
    assert c4.nouvelle_valeur == {"secteur": "BTP", "classe": "B2"}
    c5 = correct_parameter(
        log, make_check(id="c5"), doc_req("attestation_fiscale"),
        "required_doc_type", None, horodatage=NOW,
    )
    assert c5.field == "structured_params.required_doc_type"
    assert c5.nouvelle_valeur is None


def test_clearing_min_count_reruns_rule_to_a_verifier():
    log = CorrectionLog()
    machine = make_check(id="c1")
    correct_parameter(log, machine, refs_req(), "min_count", None, horodatage=NOW)
    after = replay_check(
        log, machine, refs_req(), profile_with_refs(), DEADLINE, Config(), RC
    )
    assert after.review_state == "corrected"
    # No usable parameter family remains → R7 guard returns À vérifier.
    assert after.rule_id == "R7"
    assert after.statut == "À vérifier"
    assert "Aucun paramètre structuré exploitable" in after.justification


# ── Log validation and append-only guarantees ─────────────────────────────────

def test_log_entries_cannot_be_mutated_from_outside():
    log = CorrectionLog()
    confirm_check(log, make_check(), horodatage=NOW)
    entries = log.entries
    assert isinstance(entries, tuple)
    with pytest.raises((AttributeError, TypeError)):
        entries[0].nouvelle_valeur = "rejected"
    with pytest.raises(AttributeError):
        log.entries.append(entries[0])


@pytest.mark.parametrize("timestamp", [
    None,
    "2026-12-21T10:00:00Z",
    datetime(2026, 12, 21, 10, 0),
])
def test_timestamp_must_be_timezone_aware_datetime(timestamp):
    log = CorrectionLog()
    with pytest.raises(ReviewError, match="Horodatage"):
        confirm_check(log, make_check(), horodatage=timestamp)


def test_duplicate_correction_id_is_refused():
    log = CorrectionLog()
    confirm_check(log, make_check(id="c1"), horodatage=NOW, correction_id="cor1")
    with pytest.raises(ReviewError, match="déjà utilisé"):
        confirm_check(log, make_check(id="c2"), horodatage=NOW, correction_id="cor1")
    with pytest.raises(ReviewError, match="Identifiant"):
        reject_check(log, make_check(id="c3"), horodatage=NOW, correction_id="  ")


def test_unknown_field_in_direct_append_is_refused():
    log = CorrectionLog()
    with pytest.raises(ReviewError, match="inconnu"):
        log.append(Correction("c1", "tender.reference", "A", "B", NOW))


def test_low_level_append_confirm_then_parameter_replay_becomes_corrected():
    log = CorrectionLog()
    machine = make_check(id="c1")
    log.append(Correction("c1", "review_state", "unreviewed", "confirmed", NOW))
    log.append(Correction(
        "c1", "structured_params.min_count",
        {"brut": "2 marchés", "valeur": 2}, 1, NOW,
    ))
    effective = replay_check(
        log, machine, refs_req(), profile_with_refs(), DEADLINE, Config(), RC
    )
    assert effective.review_state == "corrected"
    assert effective.statut == "Conforme"
    assert len(log.entries) == 2


def test_replay_without_corrections_returns_machine_values():
    log = CorrectionLog()
    machine = make_check()
    effective = replay_check(
        log, machine, refs_req(), profile_with_refs(), DEADLINE, Config(), RC
    )
    assert effective.review_state == "unreviewed"
    assert effective.statut == machine.statut
    assert effective.corrections == ()


def test_review_module_is_pure():
    source = Path("app/review.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden = {"llm", "db", "api", "ui"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                assert "app" not in parts or parts[1] not in forbidden
        elif isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            assert not (parts[0] == "app" and len(parts) > 1 and parts[1] in forbidden)
