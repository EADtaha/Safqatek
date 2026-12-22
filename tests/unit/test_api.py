"""API tests for profiles, tender upload/pipeline, checks, matrix/gaps, review, delete."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Config, DocumentTypeInfo, DomainData
from app.extraction.models import (
    ExtractedRequirement,
    ExtractionResult,
    FailedWindow,
    TenderFields,
)
from app.factory import create_app
from app.ingestion.models import Page


def make_pdf(lines: list[str], pages: int = 1) -> bytes:
    doc = pymupdf.open()
    for index in range(pages):
        page = doc.new_page()
        text = lines[index] if index < len(lines) else f"Page {index + 1}"
        y = 72
        for line in text.split("\n"):
            page.insert_text((72, y), line)
            y += 16
    data = doc.tobytes()
    doc.close()
    return data


PAGE_TEXT = (
    "Appel d'offres n° 05/2026\n"
    "Date limite : 15 mars 2099.\n"
    "Caution provisoire : 50 000 DH sous forme de caution bancaire.\n"
    "La société doit fournir l'attestation fiscale en cours de validité.\n"
    "Le candidat doit justifier d'au moins 2 marchés similaires."
)
DATE_BRUT = "15 mars 2099"
CAUTION_BRUT = "Caution provisoire : 50 000 DH sous forme de caution bancaire"
DOC_EXCERPT = "La société doit fournir l'attestation fiscale en cours de validité."
REF_EXCERPT = "Le candidat doit justifier d'au moins 2 marchés similaires."


def fake_extractor(pages: list[Page], config) -> ExtractionResult:
    file_id = pages[0].file_id
    requirements = [
        ExtractedRequirement(
            categorie="administratif",
            texte="Fournir l'attestation fiscale",
            eliminatoire=True,
            file_id=file_id,
            page=1,
            extrait_source=DOC_EXCERPT,
            confiance=0.9,
            structured_params={
                "required_doc_type": "attestation_fiscale",
                "similarity_required": False,
            },
        ),
        ExtractedRequirement(
            categorie="technique",
            texte="Justifier d'au moins deux marchés similaires",
            eliminatoire=False,
            file_id=file_id,
            page=1,
            extrait_source=REF_EXCERPT,
            confiance=0.85,
            structured_params={
                "min_count": {"brut": "au moins 2 marchés", "valeur": 999},
                "min_amount_mad": None,
                "max_age_years": None,
                "required_doc_type": None,
                "required_qualification": None,
                "similarity_required": False,
            },
        ),
    ]
    tender = TenderFields(
        reference="05/2026",
        maitre_ouvrage="Ministère X",
        objet="Travaux de test",
        date_limite={
            "brut": DATE_BRUT, "valeur": "2099-03-15", "page": 1, "file_id": file_id,
        },
        caution_provisoire={
            "brut": CAUTION_BRUT, "montant": 1, "forme": "caution bancaire",
            "page": 1, "file_id": file_id,
        },
        criteres_attribution=[{"libelle": "Prix", "ponderation": 40.0, "page": 1}],
        conflicts=[],
    )
    return ExtractionResult(
        requirements=requirements,
        tender_fields=tender,
        failed_windows=[],
        windows_total=1,
        windows_succeeded=1,
    )


def make_domain(**overrides) -> DomainData:
    values = dict(
        document_types={
            "attestation_fiscale": DocumentTypeInfo("Attestation fiscale", 5),
            "attestation_cnss": DocumentTypeInfo("Attestation CNSS", 2),
        },
        eliminatory_keywords=("déclaration sur l'honneur",),
        qualification_order={},
    )
    values.update(overrides)
    return DomainData(**values)


@pytest.fixture()
def app(tmp_path):
    return create_app(
        config=Config(),
        domain=make_domain(),
        database_url=f"sqlite:///{tmp_path / 'app.db'}",
        upload_dir=tmp_path / "uploads",
        extractor=fake_extractor,
    )


@pytest.fixture()
def client(app):
    return TestClient(app)


@pytest.fixture()
def profile_payload():
    return {
        "raison_sociale": "ACME SARL",
        "ice": "001234567000089",
        "forme_juridique": "SARL",
        "effectif": 25,
        "profil_test": True,
        "documents": [
            {"type": "attestation_fiscale", "date_expiration": "2099-05-01"},
        ],
        "references": [
            {"objet": "Route", "montant": "100000", "annee": 2026, "client": "X"},
        ],
        "qualifications": [{"secteur": "BTP", "classe": "B2"}],
        "guarantees": [
            {"tender_reference": "05/2026", "montant": "50000.00", "forme": "caution bancaire"},
        ],
    }


def create_profile(client, payload) -> str:
    response = client.post("/profiles", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def upload_tender(client, lines: list[str] | None = None, name: str = "dossier.pdf") -> str:
    response = client.post(
        "/tenders",
        files={"file": (name, make_pdf(lines or [PAGE_TEXT]), "application/pdf")},
    )
    assert response.status_code == 202, response.text
    return response.json()["tender_id"]


# ── Profiles ───────────────────────────────────────────────────────────────────

def test_profile_create_get_and_update(client, profile_payload):
    created = client.post("/profiles", json=profile_payload)
    assert created.status_code == 201
    data = created.json()
    pid = data["id"]
    assert data["raison_sociale"] == "ACME SARL"
    assert data["documents"][0]["type"] == "attestation_fiscale"
    assert data["references"][0]["montant"] == "100000"
    assert data["guarantees"][0]["montant"] == "50000.00"

    got = client.get(f"/profiles/{pid}")
    assert got.status_code == 200
    assert got.json()["qualifications"] == [
        {"id": got.json()["qualifications"][0]["id"], "secteur": "BTP", "classe": "B2"}
    ]

    updated_payload = {**profile_payload, "raison_sociale": "ACME SARL 2", "documents": []}
    updated = client.put(f"/profiles/{pid}", json=updated_payload)
    assert updated.status_code == 200
    assert updated.json()["raison_sociale"] == "ACME SARL 2"
    assert updated.json()["documents"] == []


@pytest.mark.parametrize("payload", [
    {"raison_sociale": "X", "references": [{"montant": 10.5}]},
    {"raison_sociale": "X", "guarantees": [{"montant": 1.005}]},
    {"raison_sociale": "X", "guarantees": [{"montant": -1}]},
    {"raison_sociale": "   "},
    {"raison_sociale": "X", "inconnu": 1},
    {"raison_sociale": "X", "documents": [{"type": " "}]},
    {"raison_sociale": "X", "qualifications": [{"secteur": "BTP", "classe": ""}]},
])
def test_profile_validation_errors(client, payload):
    response = client.post("/profiles", json=payload)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert isinstance(body["message"], str)


def test_profile_unknown_or_invalid_id_returns_404(client):
    assert client.get("/profiles/inexistant").status_code == 404
    assert client.get(f"/profiles/{'a' * 32}").status_code == 404
    assert client.put("/profiles/inexistant", json={"raison_sociale": "X"}).status_code == 404


# ── Upload, pipeline, status, requirements, source page ───────────────────────

def test_upload_processes_tender_and_exposes_status_and_requirements(client, app):
    tender_id = upload_tender(client)

    status = client.get(f"/tenders/{tender_id}/status").json()
    assert status["state"] == "ready"
    assert status["partial"] is False
    assert status["percent"] == 100
    assert status["failed_pages"] == []
    assert status["failed_windows"] == []
    assert status["unsupported_files"] == []
    assert len(status["files"]) == 1
    assert status["files"][0]["original_name"] == "dossier.pdf"

    reqs = client.get(f"/tenders/{tender_id}/requirements").json()
    assert reqs["partial"] is False
    assert len(reqs["requirements"]) == 2
    first = next(r for r in reqs["requirements"] if r["categorie"] == "administratif")
    assert first["verification_state"] == "verified"
    assert first["source"]["page"] == 1
    assert first["source"]["extrait"] == DOC_EXCERPT
    assert first["structured_params"]["required_doc_type"] == "attestation_fiscale"
    second = next(r for r in reqs["requirements"] if r["categorie"] == "technique")
    # LLM valeur 999 ignored; code recomputes 2.
    assert second["structured_params"]["min_count"]["valeur"] == 2

    # Source PDF copied under UUID paths, never the client filename.
    upload_root = Path(app.state.upload_dir)
    all_files = [p for p in upload_root.rglob("*") if p.is_file()]
    assert all_files
    assert all("dossier.pdf" not in p.name for p in all_files)


def test_source_page_image_and_bounds(client):
    tender_id = upload_tender(client)
    file_id = client.get(f"/tenders/{tender_id}/status").json()["files"][0]["id"]
    image = client.get(f"/tenders/{tender_id}/files/{file_id}/page/1")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(b"\x89PNG")
    assert image.headers["cache-control"] == "no-store"

    assert client.get(f"/tenders/{tender_id}/files/{file_id}/page/0").status_code == 404
    assert client.get(f"/tenders/{tender_id}/files/{file_id}/page/2").status_code == 404
    assert client.get(f"/tenders/{tender_id}/files/{'b' * 32}/page/1").status_code == 404
    assert client.get(f"/tenders/inexistant/files/{file_id}/page/1").status_code == 404


def test_failed_window_marks_tender_partial_and_surfaces_it(client, app):
    def partial_extractor(pages, config):
        result = fake_extractor(pages, config)
        result.failed_windows = [
            FailedWindow(
                page_start=2, page_end=2, file_id=pages[0].file_id,
                reason="llm_timeout", detail="timeout",
            )
        ]
        return result

    app.state.extractor = partial_extractor
    tender_id = upload_tender(client)
    status = client.get(f"/tenders/{tender_id}/status").json()
    assert status["state"] == "partial"
    assert status["partial"] is True
    assert status["failed_windows"][0]["reason"] == "llm_timeout"


def test_unsupported_upload_fails_and_surfaces_reason(client):
    response = client.post(
        "/tenders",
        files={"file": ("malware.exe", b"MZ-not-supported", "application/octet-stream")},
    )
    assert response.status_code == 202
    tender_id = response.json()["tender_id"]
    status = client.get(f"/tenders/{tender_id}/status").json()
    assert status["state"] == "failed"
    assert status["error_message"] == "no_usable_content"
    assert status["unsupported_files"][0]["reason"] == "unsupported_type"
    assert status["unsupported_files"][0]["original_name"] == "malware.exe"


def test_upload_size_limit_and_empty_upload(tmp_path):
    app = create_app(
        config=Config(MAX_UPLOAD_MB=0.0001),
        domain=make_domain(),
        database_url=f"sqlite:///{tmp_path / 's.db'}",
        upload_dir=tmp_path / "uploads",
        extractor=fake_extractor,
    )
    client = TestClient(app)
    too_big = client.post(
        "/tenders",
        files={"file": ("big.pdf", b"%PDF-1.7" + b"x" * 2000, "application/pdf")},
    )
    assert too_big.status_code == 413
    assert too_big.json()["code"] == "upload_too_large"
    empty = client.post(
        "/tenders", files={"file": ("empty.pdf", b"", "application/pdf")}
    )
    assert empty.status_code == 422
    assert empty.json()["code"] == "empty_upload"


def test_upload_without_llm_key_fails_cleanly(tmp_path):
    def failing(pages, config):
        from app.ingestion.errors import ConfigurationError
        raise ConfigurationError("LLM_API_KEY is missing")

    app = create_app(
        config=Config(LLM_API_KEY=""),
        domain=make_domain(),
        database_url=f"sqlite:///{tmp_path / 'f.db'}",
        upload_dir=tmp_path / "uploads",
        extractor=failing,
    )
    client = TestClient(app)
    tender_id = upload_tender(client)
    status = client.get(f"/tenders/{tender_id}/status").json()
    assert status["state"] == "failed"
    assert status["error_message"] == "llm_configuration_error"
    assert "LLM_API_KEY" not in status["error_message"]


# ── Check run, matrix, gaps ────────────────────────────────────────────────────

def test_check_run_matrix_and_gaps(client, profile_payload):
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)

    assert client.get(f"/tenders/{tender_id}/matrix").status_code == 409
    checked = client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile_id})
    assert checked.status_code == 200, checked.text
    result = checked.json()
    assert result["state"] == "done"
    assert result["checks_count"] == 3

    matrix = client.get(f"/tenders/{tender_id}/matrix").json()
    assert matrix["profile_id"] == profile_id
    assert matrix["tender"]["date_limite"] == "2099-03-15"
    assert matrix["tender"]["date_limite_state"] == "verified"
    assert matrix["tender"]["caution_montant"] == "50000"
    entries = matrix["entries"]
    assert len(entries) == 3
    doc_entry = next(e for e in entries if e["source"]["extrait"] == DOC_EXCERPT)
    assert doc_entry["check"]["rule_id"] == "R3"
    assert doc_entry["check"]["statut"] == "Conforme"
    assert doc_entry["check"]["review_state"] == "unreviewed"
    ref_entry = next(e for e in entries if e["source"]["extrait"] == REF_EXCERPT)
    assert ref_entry["check"]["rule_id"] == "R5"
    assert ref_entry["check"]["statut"] == "Non conforme"
    caution_entry = next(e for e in entries if e["requirement_id"] is None)
    assert caution_entry["texte"] == "Caution provisoire"
    assert caution_entry["check"]["rule_id"] == "R4"
    assert caution_entry["check"]["statut"] == "Conforme"
    assert matrix["alerte_globale"]["triggered"] is False
    assert matrix["passages_a_controler"] == []

    gaps = client.get(f"/tenders/{tender_id}/gaps").json()
    assert gaps["profile_id"] == profile_id
    assert [g["check"]["rule_id"] for g in gaps["gaps"]] == ["R5"]


def test_gaps_sorted_by_gravity_and_caution_mismatch(client, profile_payload):
    profile_payload["guarantees"] = [
        {"tender_reference": "05/2026", "montant": "40000", "forme": "caution bancaire"}
    ]
    profile_payload["documents"] = []
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)
    client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile_id})

    gaps = client.get(f"/tenders/{tender_id}/gaps").json()["gaps"]
    gravities = [g["check"]["gravite"] for g in gaps]
    assert gravities == sorted(
        gravities, key=lambda g: {"éliminatoire": 0, "majeur": 1, "mineur": 2}[g]
    )
    assert gaps[0]["check"]["gravite"] == "éliminatoire"
    assert any(g["check"]["rule_id"] == "R4" for g in gaps)
    alert = client.get(f"/tenders/{tender_id}/matrix").json()["alerte_globale"]
    assert alert["missing_documents"] == ["attestation_fiscale"]
    assert alert["days_needed"] == 5


def test_omission_guard_in_matrix(tmp_path):
    def empty_extractor(pages, config):
        return ExtractionResult(
            requirements=[], tender_fields=TenderFields(), failed_windows=[],
            windows_total=1, windows_succeeded=1,
        )

    app = create_app(
        config=Config(), domain=make_domain(eliminatory_keywords=("caution provisoire",)),
        database_url=f"sqlite:///{tmp_path / 'o.db'}",
        upload_dir=tmp_path / "uploads", extractor=empty_extractor,
    )
    client = TestClient(app)
    profile = client.post("/profiles", json={"raison_sociale": "ACME"}).json()
    tender_id = upload_tender(
        client, ["Caution provisoire exigée.\nDate limite : 15 mars 2099."]
    )
    client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile["id"]})
    matrix = client.get(f"/tenders/{tender_id}/matrix").json()
    assert matrix["passages_a_controler"] == [
        {
            "file_id": matrix["passages_a_controler"][0]["file_id"],
            "page": 1,
            "keyword": "caution provisoire",
        }
    ]


def test_check_requires_existing_profile_and_ready_tender(client, profile_payload):
    profile_id = create_profile(client, profile_payload)
    assert client.post(
        "/tenders/inexistant/check", params={"profile_id": profile_id}
    ).status_code == 404
    tender_id = upload_tender(client)
    assert client.post(
        f"/tenders/{tender_id}/check", params={"profile_id": "a" * 32}
    ).status_code == 404
    assert client.post(f"/tenders/{tender_id}/check").status_code == 422


# ── Review PATCH and correction replay ────────────────────────────────────────

def _run_and_get_checks(client, profile_payload):
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)
    client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile_id})
    entries = client.get(f"/tenders/{tender_id}/matrix").json()["entries"]
    return tender_id, entries


def test_confirm_review_keeps_machine_check_and_blocks_second_action(client, app, profile_payload):
    tender_id, entries = _run_and_get_checks(client, profile_payload)
    ref_entry = next(e for e in entries if e["check"]["rule_id"] == "R5")
    check_id = ref_entry["check"]["id"]

    response = client.patch(f"/checks/{check_id}", json={"action": "confirm"})
    assert response.status_code == 200, response.text
    check = response.json()["check"]
    assert check["review_state"] == "confirmed"
    assert check["statut"] == "Non conforme"
    assert len(check["corrections"]) == 1
    assert check["corrections"][0]["field"] == "review_state"
    assert check["corrections"][0]["nouvelle_valeur"] == "confirmed"

    matrix = client.get(f"/tenders/{tender_id}/matrix").json()
    ref_check = next(
        e["check"] for e in matrix["entries"] if e["requirement_id"] == ref_entry["requirement_id"]
    )
    assert ref_check["review_state"] == "confirmed"

    from app.db import Check as DBCheck
    with app.state.session_factory() as session:
        machine = session.get(DBCheck, check_id)
        assert machine.review_state == "unreviewed"
        assert machine.statut == "Non conforme"

    again = client.patch(f"/checks/{check_id}", json={"action": "reject"})
    assert again.status_code == 409
    assert again.json()["code"] == "already_reviewed"


def test_reject_stays_visible_and_locks_line(client, profile_payload):
    tender_id, entries = _run_and_get_checks(client, profile_payload)
    check_id = next(e for e in entries if e["check"]["rule_id"] == "R5")["check"]["id"]
    response = client.patch(f"/checks/{check_id}", json={"action": "reject"})
    assert response.status_code == 200
    assert response.json()["check"]["review_state"] == "rejected"
    matrix = client.get(f"/tenders/{tender_id}/matrix").json()
    rejected = [e for e in matrix["entries"] if e["check"]["id"] == check_id]
    assert len(rejected) == 1
    assert rejected[0]["check"]["review_state"] == "rejected"
    assert client.patch(
        f"/checks/{check_id}", json={"action": "correct", "field": "statut", "value": "Conforme"}
    ).status_code == 409


def test_correct_field_and_parameter_reruns_rule(client, app, profile_payload):
    tender_id, entries = _run_and_get_checks(client, profile_payload)
    ref_entry = next(e for e in entries if e["check"]["rule_id"] == "R5")
    ref_check_id = ref_entry["check"]["id"]

    corrected = client.patch(
        f"/checks/{ref_check_id}",
        json={"action": "correct", "field": "structured_params.min_count", "value": 1},
    )
    assert corrected.status_code == 200, corrected.text
    check = corrected.json()["check"]
    assert check["review_state"] == "corrected"
    assert check["rule_id"] == "R5"
    assert check["statut"] == "Conforme"
    assert check["corrections"][0]["field"] == "structured_params.min_count"
    assert check["corrections"][0]["nouvelle_valeur"] == {"brut": None, "valeur": 1}

    matrix = client.get(f"/tenders/{tender_id}/matrix").json()
    effective = next(e for e in matrix["entries"] if e["check"]["id"] == ref_check_id)
    assert effective["check"]["statut"] == "Conforme"
    assert effective["check"]["review_state"] == "corrected"

    doc_entry = next(e for e in entries if e["check"]["rule_id"] == "R3")
    doc_check_id = doc_entry["check"]["id"]
    corrected_field = client.patch(
        f"/checks/{doc_check_id}",
        json={"action": "correct", "field": "statut", "value": "Non conforme"},
    )
    assert corrected_field.status_code == 200
    assert corrected_field.json()["check"]["statut"] == "Non conforme"
    assert corrected_field.json()["check"]["review_state"] == "corrected"

    from app.db import Check as DBCheck
    with app.state.session_factory() as session:
        machine = session.get(DBCheck, ref_check_id)
        assert machine.statut == "Non conforme"
        assert machine.review_state == "unreviewed"


def test_correct_money_parameter_accepts_decimal_string_and_rejects_float(client, profile_payload):
    _, entries = _run_and_get_checks(client, profile_payload)
    check_id = next(e["check"]["id"] for e in entries if e["check"]["rule_id"] == "R5")
    response = client.patch(
        f"/checks/{check_id}",
        json={
            "action": "correct",
            "field": "structured_params.min_amount_mad",
            "value": "50000.50",
        },
    )
    assert response.status_code == 200, response.text
    check = response.json()["check"]
    assert check["review_state"] == "corrected"
    assert check["corrections"][0]["nouvelle_valeur"]["valeur"] == "50000.50"
    assert "50000.50" in check["justification"]

    _, entries2 = _run_and_get_checks(client, profile_payload)
    other_id = next(e["check"]["id"] for e in entries2 if e["check"]["rule_id"] == "R5")
    rejected = client.patch(
        f"/checks/{other_id}",
        json={
            "action": "correct",
            "field": "structured_params.min_amount_mad",
            "value": 50000.5,
        },
    )
    assert rejected.status_code == 422
    assert "float" in rejected.json()["message"].lower()


def test_review_errors(client, profile_payload):
    _, entries = _run_and_get_checks(client, profile_payload)
    check_id = entries[0]["check"]["id"]
    assert client.patch("/checks/inexistant", json={"action": "confirm"}).status_code == 404
    assert client.patch(
        f"/checks/{'a' * 32}", json={"action": "confirm"}
    ).status_code == 404
    bad_action = client.patch(f"/checks/{check_id}", json={"action": "valider"})
    assert bad_action.status_code == 422
    missing_field = client.patch(f"/checks/{check_id}", json={"action": "correct"})
    assert missing_field.status_code == 422
    bad_field = client.patch(
        f"/checks/{check_id}", json={"action": "correct", "field": "inconnu", "value": "x"}
    )
    assert bad_field.status_code == 422
    assert bad_field.json()["code"] == "invalid_correction"
    bad_value = client.patch(
        f"/checks/{check_id}",
        json={"action": "correct", "field": "structured_params.min_count", "value": -2},
    )
    assert bad_value.status_code == 422


# ── Delete purge ──────────────────────────────────────────────────────────────

def test_delete_tender_purges_rows_and_files(client, app, profile_payload):
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)
    client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile_id})
    upload_root = Path(app.state.upload_dir)
    assert (upload_root / tender_id).exists()

    deleted = client.delete(f"/tenders/{tender_id}")
    assert deleted.status_code == 204
    assert not (upload_root / tender_id).exists()
    assert client.get(f"/tenders/{tender_id}/status").status_code == 404
    assert client.delete(f"/tenders/{tender_id}").status_code == 404

    from app.db import Check, Correction, Page, Requirement, SourceFile, Tender
    with app.state.session_factory() as session:
        for model in (Tender, SourceFile, Page, Requirement, Check, Correction):
            assert session.query(model).count() == 0


def test_api_validation_envelope_and_unknown_routes(client):
    response = client.post("/profiles", json={"raison_sociale": "X", "effectif": -1})
    assert response.status_code == 422
    assert set(response.json()) == {"code", "message"}
    missing = client.get("/tenders/inexistant/status")
    assert missing.status_code == 404
    assert set(missing.json()) == {"code", "message"}
