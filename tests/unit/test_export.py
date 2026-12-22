"""Tests for PDF export: content, review states, partial banner, URL fetcher (§5, §13)."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.export import make_url_fetcher
from app.export.pdf import TEMPLATES_DIR
from app.factory import create_app
from tests.unit.test_api import (
    PAGE_TEXT,
    create_profile,
    fake_extractor,
    make_domain,
    make_pdf,
    upload_tender,
)


def make_app(tmp_path, extractor=fake_extractor):
    return create_app(
        config=Config(),
        domain=make_domain(),
        database_url=f"sqlite:///{tmp_path / 'e.db'}",
        upload_dir=tmp_path / "uploads",
        extractor=extractor,
    )


@pytest.fixture()
def app(tmp_path):
    app = make_app(tmp_path)
    app.state.outline_llm = lambda prompt, config: json.dumps({"sections": [
        {"titre": "Présentation de {{raison_sociale}}",
         "points": ["ICE : {{ice}} — Réf. {{inconnu}}"]}
    ]})
    return app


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
        "documents": [{"type": "attestation_fiscale", "date_expiration": "2099-05-01"}],
        "references": [{"objet": "Route", "montant": "100000", "annee": 2026, "client": "X"}],
        "qualifications": [{"secteur": "BTP", "classe": "B2"}],
        "guarantees": [
            {"tender_reference": "05/2026", "montant": "50000.00", "forme": "caution bancaire"},
        ],
    }


def pdf_text(content: bytes) -> str:
    document = pymupdf.open(stream=content, filetype="pdf")
    try:
        raw = "\n".join(page.get_text() for page in document)
    finally:
        document.close()
    return " ".join(raw.split())


def test_export_pdf_contains_matrix_gaps_outline_notice_and_source_pages(client, profile_payload):
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)
    client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile_id})
    outline = client.post(f"/tenders/{tender_id}/outline", params={"profile_id": profile_id})
    assert outline.status_code == 200

    response = client.get(f"/tenders/{tender_id}/export", params={"format": "pdf"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"].startswith("attachment;")
    assert tender_id[:8] in response.headers["content-disposition"]
    assert response.content.startswith(b"%PDF")
    text = pdf_text(response.content)
    assert "Rapport de conformité Safqatek" in text
    assert "Généré le" in text
    assert "validation humaine" in text
    assert "Non revu" in text
    assert "Fournir l'attestation fiscale" in text
    assert "Justifier d'au moins deux marchés similaires" in text
    assert "Matrice de conformité" in text
    assert "Écarts (triés par gravité)" in text
    assert "Plan de mémoire" in text
    assert "Présentation de ACME SARL" in text
    assert "[À compléter]" in text
    assert "Pages sources citées" in text
    assert "dossier.pdf" in text
    # Source page images are embedded in the PDF.
    document = pymupdf.open(stream=response.content, filetype="pdf")
    try:
        assert any(page.get_images() for page in document)
    finally:
        document.close()


def test_export_marks_reviewed_lines_and_partial_banner(client, tmp_path, profile_payload):
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)
    client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile_id})
    matrix = client.get(f"/tenders/{tender_id}/matrix").json()
    r5_check = next(e["check"]["id"] for e in matrix["entries"] if e["check"]["rule_id"] == "R5")
    client.patch(f"/checks/{r5_check}", json={"action": "confirm"})

    def partial_extractor(pages, config):
        from app.extraction.models import FailedWindow
        result = fake_extractor(pages, config)
        result.failed_windows = [FailedWindow(
            page_start=1, page_end=1, file_id=pages[0].file_id,
            reason="llm_timeout", detail="timeout",
        )]
        return result

    partial_app = make_app(tmp_path / "partial", partial_extractor)
    partial_client = TestClient(partial_app)
    pid = create_profile(partial_client, profile_payload)
    tid = upload_tender(partial_client)
    partial_client.post(f"/tenders/{tid}/check", params={"profile_id": pid})
    # Confirm one line and export below; verify partial banner appears.
    response = partial_client.get(f"/tenders/{tid}/export", params={"format": "pdf"})
    assert response.status_code == 200
    text = pdf_text(response.content)
    assert "Analyse partielle" in text
    assert "Fenêtre d'extraction en échec" in text
    assert "Non revu" in text

    # Confirm path on the non-partial app:
    response2 = client.get(f"/tenders/{tender_id}/export", params={"format": "pdf", "profile_id": profile_id})
    assert response2.status_code == 200
    assert "Confirmé" in pdf_text(response2.content)


def test_export_errors(client, tmp_path, profile_payload):
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)
    assert client.get(f"/tenders/{tender_id}/export", params={"format": "pdf"}).status_code == 409
    assert client.get(f"/tenders/{tender_id}/export").status_code == 422
    bad = client.get(f"/tenders/{tender_id}/export", params={"format": "docx"})
    assert bad.status_code == 422
    assert bad.json()["code"] == "unsupported_format"
    assert client.get("/tenders/inexistant/export", params={"format": "pdf"}).status_code == 404
    client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile_id})
    assert client.get(
        f"/tenders/{tender_id}/export", params={"format": "pdf", "profile_id": "a" * 32}
    ).status_code == 404


def test_export_without_outline_is_explicit(client, profile_payload):
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)
    client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile_id})
    response = client.get(f"/tenders/{tender_id}/export", params={"format": "pdf"})
    assert response.status_code == 200
    text = pdf_text(response.content)
    assert "Plan non généré" in text


def test_url_fetcher_serves_whitelisted_pages_and_local_assets_only():
    fetcher = make_url_fetcher({"safqatek-page:///abc/1": b"PNGDATA"})
    allowed = fetcher("safqatek-page:///abc/1")
    assert allowed.read() == b"PNGDATA"
    assert allowed.headers["Content-Type"] == "image/png"

    local_path = str(TEMPLATES_DIR / "export.html")
    local = fetcher(local_path)
    assert "Rapport de conformité".encode("utf-8") in local.read()

    for blocked in (
        "https://example.com/evil.png",
        "http://127.0.0.1:8000/secret",
        "/etc/passwd",
        "file:///etc/passwd",
        str(TEMPLATES_DIR / ".." / "config.py"),
        "safqatek-page:///abc/2",
    ):
        with pytest.raises(ValueError):
            fetcher(blocked)
