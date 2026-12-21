"""Unit tests for config/*.yaml domain configuration loading (steering §4)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from app.config import (
    DocumentTypeInfo,
    DomainConfigError,
    load_domain_config,
)
from app.ingestion.models import Page
from app.rules import (
    DateLimite,
    Document,
    Profile,
    Qualification,
    Requirement,
    check_deadline_alert,
    evaluate_requirement,
)
from app.verification import find_omission_candidates


def write_config(
    tmp_path: Path,
    *,
    document_types: dict | None = None,
    keywords: list | None = None,
    qualification_order: dict | None = None,
) -> Path:
    (tmp_path / "document_types.yaml").write_text(
        yaml.safe_dump({"document_types": document_types if document_types is not None else {}}),
        encoding="utf-8",
    )
    (tmp_path / "eliminatory_keywords.yaml").write_text(
        yaml.safe_dump({"keywords": keywords if keywords is not None else []}),
        encoding="utf-8",
    )
    (tmp_path / "qualifications.yaml").write_text(
        yaml.safe_dump({
            "qualification_order": (
                qualification_order if qualification_order is not None else {}
            )
        }),
        encoding="utf-8",
    )
    return tmp_path


VALID_DOCS = {
    "attestation_fiscale": {"label": "Attestation fiscale", "days_needed": 5},
    "attestation_cnss": {"label": "Attestation CNSS", "days_needed": None},
}
VALID_QUALS = {"BTP": ["B1", "B2", "B3"]}


# ── Shipped config (empty safe defaults) ───────────────────────────────────────

def test_shipped_config_is_valid_and_empty():
    domain = load_domain_config()
    assert dict(domain.document_types) == {}
    assert domain.eliminatory_keywords == ()
    assert dict(domain.qualification_order) == {}
    assert domain.known_doc_types == frozenset()
    assert domain.days_needed == {}


def test_shipped_config_keeps_rules_safe():
    domain = load_domain_config()
    config_req = Requirement(
        categorie="administratif", texte="Pièce", eliminatoire=False,
        confiance=0.9, verification_state="verified",
        structured_params={"required_doc_type": "attestation_fiscale"},
    )
    profile = Profile(documents=[Document("attestation_fiscale", date(2026, 5, 1))])
    check = evaluate_requirement(
        config_req, profile, date(2026, 4, 1),
        type("Cfg", (), {"MIN_CONFIDENCE": 0.70})(), domain,
    )
    assert check.statut == "À vérifier"
    assert check.rule_id == "R7"


# ── Valid configuration ────────────────────────────────────────────────────────

def test_loads_valid_document_types_keywords_and_qualifications(tmp_path):
    directory = write_config(
        tmp_path,
        document_types=VALID_DOCS,
        keywords=["caution provisoire", " attestation fiscale ", "caution provisoire"],
        qualification_order=VALID_QUALS,
    )
    domain = load_domain_config(directory)
    assert domain.document_types["attestation_fiscale"] == DocumentTypeInfo(
        label="Attestation fiscale", days_needed=5
    )
    assert domain.document_types["attestation_cnss"] == DocumentTypeInfo(
        label="Attestation CNSS", days_needed=None
    )
    assert domain.known_doc_types == frozenset(
        {"attestation_fiscale", "attestation_cnss"}
    )
    assert domain.days_needed == {"attestation_fiscale": 5}
    assert domain.eliminatory_keywords == (
        "caution provisoire", "attestation fiscale",
    )
    assert domain.qualification_order == {"BTP": ("B1", "B2", "B3")}


def test_domain_data_works_directly_with_rules_and_omission(tmp_path):
    directory = write_config(
        tmp_path,
        document_types=VALID_DOCS,
        keywords=["caution provisoire"],
        qualification_order=VALID_QUALS,
    )
    domain = load_domain_config(directory)
    cfg = type("Cfg", (), {"MIN_CONFIDENCE": 0.70})()
    profile = Profile(
        id="p1",
        documents=[Document("attestation_fiscale", date(2026, 5, 1))],
        qualifications=[Qualification("BTP", "B2")],
    )
    deadline = DateLimite(date(2026, 4, 1), "verified")
    doc_req = Requirement(
        categorie="administratif", texte="Pièce", eliminatoire=False,
        confiance=0.9, verification_state="verified",
        structured_params={"required_doc_type": "attestation_fiscale"},
    )
    assert evaluate_requirement(doc_req, profile, deadline, cfg, domain).statut == "Conforme"

    qual_req = Requirement(
        categorie="qualification", texte="Qualification", eliminatoire=False,
        confiance=0.9, verification_state="verified",
        structured_params={"required_qualification": {
            "brut": "B2", "secteur": "BTP", "classe": "B2",
        }},
    )
    assert evaluate_requirement(qual_req, profile, deadline, cfg, domain).statut == "Conforme"

    alert = check_deadline_alert(
        date(2026, 3, 29), deadline, ["attestation_fiscale"], domain
    )
    assert alert.days_needed == 5 and alert.days_left == 3 and alert.triggered is True

    pages = [Page("f1", 1, "native", "Caution provisoire exigée.")]
    hits = find_omission_candidates(pages, [], list(domain.eliminatory_keywords))
    assert len(hits) == 1 and hits[0].keyword == "caution provisoire"


def test_document_type_without_days_needed_is_allowed_and_unestimated(tmp_path):
    directory = write_config(
        tmp_path,
        document_types={"attestation_cnss": {"label": "Attestation CNSS"}},
    )
    domain = load_domain_config(directory)
    assert domain.document_types["attestation_cnss"].days_needed is None
    assert domain.days_needed == {}
    alert = check_deadline_alert(
        date(2026, 3, 29), DateLimite(date(2026, 4, 1), "verified"),
        ["attestation_cnss"], domain,
    )
    assert "délai non estimable" in alert.message


# ── Errors ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("filename", [
    "document_types.yaml", "eliminatory_keywords.yaml", "qualifications.yaml",
])
def test_missing_file_raises(tmp_path, filename):
    write_config(tmp_path)
    (tmp_path / filename).unlink()
    with pytest.raises(DomainConfigError, match=filename):
        load_domain_config(tmp_path)


def test_invalid_yaml_syntax_raises(tmp_path):
    write_config(tmp_path)
    (tmp_path / "document_types.yaml").write_text("document_types: [", encoding="utf-8")
    with pytest.raises(DomainConfigError, match="YAML invalide"):
        load_domain_config(tmp_path)


def test_unsafe_yaml_tag_is_rejected(tmp_path):
    write_config(tmp_path)
    (tmp_path / "document_types.yaml").write_text(
        "document_types: !!python/object/apply:os.system ['echo x']\n",
        encoding="utf-8",
    )
    with pytest.raises(DomainConfigError):
        load_domain_config(tmp_path)


def test_non_mapping_root_raises(tmp_path):
    write_config(tmp_path)
    (tmp_path / "eliminatory_keywords.yaml").write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(DomainConfigError, match="racine"):
        load_domain_config(tmp_path)


@pytest.mark.parametrize("filename,content", [
    ("document_types.yaml", "autre: {}\n"),
    ("eliminatory_keywords.yaml", "autre: []\n"),
    ("qualifications.yaml", "autre: {}\n"),
])
def test_missing_top_level_key_raises(tmp_path, filename, content):
    write_config(tmp_path)
    (tmp_path / filename).write_text(content, encoding="utf-8")
    with pytest.raises(DomainConfigError, match="absente"):
        load_domain_config(tmp_path)


@pytest.mark.parametrize("doc_types", [
    [],
    {"": {"label": "X"}},
    {"x": "Attestation"},
    {"x": {}},
    {"x": {"label": "  "}},
    {"x": {"label": "X", "days_needed": -1}},
    {"x": {"label": "X", "days_needed": True}},
    {"x": {"label": "X", "days_needed": "5"}},
    {"x": {"label": "X", "extra": 1}},
])
def test_invalid_document_types_raise(tmp_path, doc_types):
    write_config(tmp_path, document_types=doc_types)
    with pytest.raises(DomainConfigError):
        load_domain_config(tmp_path)


@pytest.mark.parametrize("keywords", [
    "caution",
    ["caution", ""],
    ["caution", 123],
])
def test_invalid_keywords_raise(tmp_path, keywords):
    write_config(tmp_path, keywords=keywords)
    with pytest.raises(DomainConfigError):
        load_domain_config(tmp_path)


@pytest.mark.parametrize("quals", [
    [],
    {"BTP": []},
    {"BTP": "B1"},
    {"BTP": ["B1", ""]},
    {"BTP": ["B1", 2]},
    {"BTP": ["B1", "b1"]},
    {"": ["B1"]},
])
def test_invalid_qualification_order_raises(tmp_path, quals):
    write_config(tmp_path, qualification_order=quals)
    with pytest.raises(DomainConfigError):
        load_domain_config(tmp_path)
