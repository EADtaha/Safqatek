"""Tests for the French Jinja2/HTMX UI: CSRF, forms, matrix, review, escape, deletion."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.db import Check as DBCheck
from app.db import CompanyProfile, Correction, Tender
from app.db import Page as DBPage
from app.db import Requirement, SourceFile
from app.extraction.models import (
    ExtractedRequirement,
    ExtractionResult,
    FailedWindow,
    TenderFields,
)
from app.factory import create_app
from tests.unit.test_api import (
    CAUTION_BRUT,
    DATE_BRUT,
    DOC_EXCERPT,
    PAGE_TEXT,
    REF_EXCERPT,
    fake_extractor,
    make_domain,
    make_pdf,
)


def make_app(tmp_path, extractor=fake_extractor, **config_kwargs):
    return create_app(
        config=Config(**config_kwargs),
        domain=make_domain(),
        database_url=f"sqlite:///{tmp_path / 'ui.db'}",
        upload_dir=tmp_path / "uploads",
        extractor=extractor,
    )


@pytest.fixture()
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture()
def client(app):
    return TestClient(app)


TOKEN_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
PROFILE_FORM = {
    "raison_sociale": "ACME SARL",
    "ice": "001234567000089",
    "forme_juridique": "SARL",
    "effectif": "25",
    "profil_test": "on",
    "documents": "attestation_fiscale | 2099-05-01",
    "references": "Route | 100000 | 2026 | X",
    "qualifications": "BTP | B2",
    "guarantees": "05/2026 | 50000.00 | caution bancaire",
}


def get_token(client, path: str = "/ui/profiles/new") -> str:
    response = client.get(path)
    assert response.status_code == 200, response.text
    match = TOKEN_RE.search(response.text)
    assert match, response.text[:500]
    return match.group(1)


def ui_create_profile(client, **overrides) -> str:
    token = get_token(client, "/ui/profiles/new")
    data = {**PROFILE_FORM, **overrides, "csrf_token": token}
    response = client.post("/ui/profiles", data=data, follow_redirects=False)
    assert response.status_code == 303, response.text
    return response.headers["location"].rsplit("/", 1)[-1]


def ui_upload_tender(client, name: str = "dossier.pdf", content: bytes | None = None) -> str:
    token = get_token(client, "/ui/tenders/new")
    response = client.post(
        "/ui/tenders",
        data={"csrf_token": token},
        files={"file": (name, content or make_pdf([PAGE_TEXT]), "application/pdf")},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    return response.headers["location"].rsplit("/", 1)[-1]


def ui_check(client, tender_id: str, profile_id: str) -> None:
    token = get_token(client, f"/ui/tenders/{tender_id}")
    response = client.post(
        f"/ui/tenders/{tender_id}/check",
        data={"csrf_token": token, "profile_id": profile_id},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text


def setup_checked(client) -> tuple[str, str]:
    profile_id = ui_create_profile(client)
    tender_id = ui_upload_tender(client)
    ui_check(client, tender_id, profile_id)
    return profile_id, tender_id


def check_ids(app, tender_id: str) -> dict[str, str]:
    with app.state.session_factory() as session:
        rows = session.query(DBCheck).filter(DBCheck.tender_id == tender_id).all()
        return {row.rule_id: row.id for row in rows}


# ── Static, index, CSRF ───────────────────────────────────────────────────────

def test_index_is_french_uses_local_assets_and_sets_csrf_cookie(client):
    response = client.get("/ui/")
    assert response.status_code == 200
    assert 'lang="fr"' in response.text
    assert "Safqatek" in response.text
    assert "/static/vendor/pico.min.css" in response.text
    assert "/static/vendor/htmx.min.js" in response.text
    assert "cdn." not in response.text.lower()
    assert client.cookies.get("safqatek_csrf")
    pico = client.get("/static/vendor/pico.min.css")
    assert pico.status_code == 200 and "text/css" in pico.headers["content-type"]
    htmx = client.get("/static/vendor/htmx.min.js")
    assert htmx.status_code == 200
    assert client.get("/static/%2e%2e/factory.py").status_code == 404
    for template in (Path("app/templates")).rglob("*.html"):
        assert "|safe" not in template.read_text(encoding="utf-8")


def test_csrf_required_for_state_changing_ui_requests(client, app):
    no_token = client.post("/ui/profiles", data={"raison_sociale": "Sans jeton"})
    assert no_token.status_code == 403
    assert "CSRF" in no_token.text
    with app.state.session_factory() as session:
        assert session.query(CompanyProfile).count() == 0

    get_token(client, "/ui/profiles/new")
    wrong = client.post(
        "/ui/profiles",
        data={"raison_sociale": "Mauvais jeton", "csrf_token": "0" * 64},
    )
    assert wrong.status_code == 403
    with app.state.session_factory() as session:
        assert session.query(CompanyProfile).count() == 0

    tampered = client.post(
        "/ui/profiles",
        data={"raison_sociale": "Cookie modifié"},
        cookies={"safqatek_csrf": "tampered-tampered-tampered"},
    )
    assert tampered.status_code == 403


def test_profile_form_create_validate_and_view(client, app):
    profile_id = ui_create_profile(client)
    view = client.get(f"/ui/profiles/{profile_id}")
    assert view.status_code == 200
    assert "ACME SARL" in view.text
    assert "Profil de test" in view.text
    assert "attestation_fiscale" in view.text
    assert "50 000,00 MAD" in view.text

    token = get_token(client, "/ui/profiles/new")
    with app.state.session_factory() as session:
        before = session.query(CompanyProfile).count()
    for bad in (
        {"raison_sociale": "   "},
        {"raison_sociale": "X", "effectif": "abc"},
        {"raison_sociale": "X", "references": "Route | 1.005 | 2026 | X"},
        {"raison_sociale": "X", "documents": "attestation_fiscale | 31-12-2026"},
        {"raison_sociale": "X", "qualifications": "BTP"},
    ):
        response = client.post(
            "/ui/profiles", data={**bad, "csrf_token": token}
        )
        assert response.status_code == 422, (bad, response.text[:300])
        assert "Traceback" not in response.text
        assert "Erreur" in response.text
    with app.state.session_factory() as session:
        assert session.query(CompanyProfile).count() == before
    assert client.get("/ui/profiles/inexistant").status_code == 404
    assert client.get(f"/ui/profiles/{'a' * 32}").status_code == 404


def test_ui_escapes_user_and_extracted_text(client, app):
    xss_name = "<script>alert('profile')</script> SARL"
    profile_id = ui_create_profile(client, raison_sociale=xss_name)
    view = client.get(f"/ui/profiles/{profile_id}")
    assert "<script>alert('profile')</script>" not in view.text
    assert "&lt;script&gt;alert(" in view.text

    def xss_extractor(pages, config):
        result = fake_extractor(pages, config)
        result.requirements[0].texte = "<img src=x onerror=alert('req')> Fournir l'attestation"
        result.requirements[0].extrait_source = DOC_EXCERPT
        return result

    app.state.extractor = xss_extractor
    tender_id = ui_upload_tender(client)
    ui_check(client, tender_id, profile_id)
    detail = client.get(f"/ui/tenders/{tender_id}?profile_id={profile_id}")
    assert detail.status_code == 200
    assert "<img src=x onerror=alert('req')>" not in detail.text
    assert "&lt;img src=x onerror=alert(" in detail.text
    index = client.get("/ui/")
    assert "<script>alert('profile')</script>" not in index.text


# ── Full UI flow ───────────────────────────────────────────────────────────────

def test_ui_upload_check_matrix_status_source_review_outline_export_delete(client, app):
    captured = {}

    def outline_llm(prompt, config):
        captured["prompt"] = prompt
        return json.dumps({"sections": [
            {"titre": "Présentation de {{raison_sociale}}",
             "points": ["ICE : {{ice}}", "Réf. : {{inconnu}}"]}
        ]})
    app.state.outline_llm = outline_llm

    profile_id = ui_create_profile(client)
    tender_id = ui_upload_tender(client)
    detail = client.get(f"/ui/tenders/{tender_id}")
    assert detail.status_code == 200
    assert "dossier.pdf" in detail.text
    assert "Prêt pour la vérification" in detail.text
    assert "Lancer la vérification" in detail.text

    token = TOKEN_RE.search(detail.text).group(1)
    checked = client.post(
        f"/ui/tenders/{tender_id}/check",
        data={"csrf_token": token, "profile_id": profile_id},
        follow_redirects=False,
    )
    assert checked.status_code == 303
    assert checked.headers["location"] == f"/ui/tenders/{tender_id}?profile_id={profile_id}"

    detail = client.get(checked.headers["location"])
    assert detail.status_code == 200
    assert "Matrice de conformité" in detail.text
    assert "Fournir l&#39;attestation fiscale" in detail.text or "Fournir l'attestation fiscale" in detail.text
    assert "Non revu" in detail.text
    assert "Écarts" in detail.text
    assert "Aucun passage à contrôler" in detail.text
    assert "/tenders/" + tender_id + "/files/" in detail.text
    assert "/page/1" in detail.text
    assert f"/tenders/{tender_id}/export?format=pdf" in detail.text
    assert "50 000,00 MAD" in detail.text
    assert "dossier.pdf" in detail.text

    status = client.get(f"/ui/tenders/{tender_id}/status")
    assert status.status_code == 200
    assert "Vérification enregistrée" in status.text
    assert "hx-trigger" not in status.text

    with app.state.session_factory() as session:
        source_file = session.query(SourceFile).filter_by(tender_id=tender_id).first()
        file_id = source_file.id
    source = client.get(f"/ui/tenders/{tender_id}/source/{file_id}/1")
    assert source.status_code == 200
    assert f"/tenders/{tender_id}/files/{file_id}/page/1" in source.text
    assert "Appel d&#39;offres" in source.text or "Appel d'offres" in source.text
    assert client.get(f"/ui/tenders/{tender_id}/source/{file_id}/0").status_code == 404
    assert client.get(f"/ui/tenders/{tender_id}/source/{file_id}/99").status_code == 404
    assert client.get(f"/ui/tenders/{tender_id}/source/{'a' * 32}/1").status_code == 404
    assert client.get(f"/ui/tenders/{tender_id}/source/inexistant/1").status_code == 404

    ids = check_ids(app, tender_id)
    assert set(ids) == {"R3", "R4", "R5"}

    token = TOKEN_RE.search(detail.text).group(1)
    confirmed = client.post(
        f"/ui/checks/{ids['R5']}/review",
        data={"csrf_token": token, "action": "confirm"},
        follow_redirects=False,
    )
    assert confirmed.status_code == 303
    detail = client.get(f"/ui/tenders/{tender_id}?profile_id={profile_id}")
    assert "Confirmé" in detail.text
    with app.state.session_factory() as session:
        machine = session.get(DBCheck, ids["R5"])
        assert machine.statut == "Non conforme"
        assert machine.review_state == "unreviewed"

    again = client.post(
        f"/ui/checks/{ids['R5']}/review",
        data={"csrf_token": token, "action": "reject"},
    )
    assert again.status_code == 409
    assert "déjà revu" in again.text
    assert "Traceback" not in again.text

    corrected = client.post(
        f"/ui/checks/{ids['R3']}/review",
        data={"csrf_token": token, "action": "correct", "field": "statut", "value": "Non conforme"},
        follow_redirects=False,
    )
    assert corrected.status_code == 303
    detail = client.get(f"/ui/tenders/{tender_id}?profile_id={profile_id}")
    assert "Corrigé" in detail.text
    with app.state.session_factory() as session:
        assert session.get(DBCheck, ids["R3"]).statut == "Conforme"

    rejected = client.post(
        f"/ui/checks/{ids['R4']}/review",
        data={"csrf_token": token, "action": "reject"},
        follow_redirects=False,
    )
    assert rejected.status_code == 303
    detail = client.get(f"/ui/tenders/{tender_id}?profile_id={profile_id}")
    assert "Rejeté (conservé)" in detail.text
    assert "Caution provisoire" in detail.text

    # Invalid review input never leaks a stack trace.
    bad = client.post(
        f"/ui/checks/{ids['R3']}/review",
        data={"csrf_token": token, "action": "correct", "field": "statut", "value": "Peut-être"},
    )
    assert bad.status_code in (409, 422)
    assert "Traceback" not in bad.text

    outline = client.post(
        f"/ui/tenders/{tender_id}/outline",
        data={"csrf_token": token, "profile_id": profile_id},
        follow_redirects=False,
    )
    assert outline.status_code == 303
    detail = client.get(f"/ui/tenders/{tender_id}?profile_id={profile_id}")
    assert "Présentation de ACME SARL" in detail.text
    assert "[À compléter]" in detail.text
    assert "001234567000089" not in captured["prompt"]
    assert "ACME SARL" not in captured["prompt"]
    assert "Fournir" not in captured["prompt"]

    pdf = client.get(f"/tenders/{tender_id}/export?format=pdf&profile_id={profile_id}")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    delete = client.post(
        f"/ui/tenders/{tender_id}/delete",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert delete.status_code == 303
    assert delete.headers["location"] == "/ui/"
    assert client.get(f"/ui/tenders/{tender_id}").status_code == 404
    assert not (app.state.upload_dir / tender_id).exists()
    with app.state.session_factory() as session:
        for model in (Tender, SourceFile, DBPage, Requirement, DBCheck, Correction):
            assert session.query(model).count() == 0


def test_ui_parameter_correction_reruns_rule_and_keeps_machine_check(client, app):
    profile_id, tender_id = setup_checked(client)
    ids = check_ids(app, tender_id)
    token = get_token(client, f"/ui/tenders/{tender_id}")
    response = client.post(
        f"/ui/checks/{ids['R5']}/review",
        data={
            "csrf_token": token,
            "action": "correct",
            "field": "structured_params.min_count",
            "value": "1",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    detail = client.get(f"/ui/tenders/{tender_id}?profile_id={profile_id}")
    assert "Corrigé" in detail.text
    assert "Conforme" in detail.text
    with app.state.session_factory() as session:
        machine = session.get(DBCheck, ids["R5"])
        assert machine.statut == "Non conforme"
        rows = session.query(Correction).filter_by(check_id=ids["R5"]).all()
        assert len(rows) == 1
        assert rows[0].field == "structured_params.min_count"
        assert rows[0].nouvelle_valeur == {"brut": None, "valeur": 1}

    # Fresh check for invalid parameter value: rejected and leaves nothing.
    profile2, tender2 = setup_checked(client)
    ids2 = check_ids(app, tender2)
    token2 = get_token(client, f"/ui/tenders/{tender2}")
    bad = client.post(
        f"/ui/checks/{ids2['R5']}/review",
        data={
            "csrf_token": token2,
            "action": "correct",
            "field": "structured_params.min_count",
            "value": "-3",
        },
    )
    assert bad.status_code == 422
    assert "Traceback" not in bad.text
    with app.state.session_factory() as session:
        assert session.query(Correction).filter_by(check_id=ids2["R5"]).count() == 0


def test_ui_partial_analysis_banner_and_failed_window(client, tmp_path):
    def partial_extractor(pages, config):
        result = fake_extractor(pages, config)
        result.failed_windows = [FailedWindow(
            page_start=1, page_end=1, file_id=pages[0].file_id,
            reason="llm_timeout", detail="timeout",
        )]
        return result

    app = make_app(tmp_path / "partial", partial_extractor)
    client = TestClient(app)
    profile_id, tender_id = setup_checked(client)
    detail = client.get(f"/ui/tenders/{tender_id}?profile_id={profile_id}")
    assert detail.status_code == 200
    assert "Analyse partielle" in detail.text
    assert "Fenêtres d'extraction en échec" in detail.text
    assert "délai LLM dépassé" in detail.text
    assert "Analyse partielle" in detail.text.split("Matrice de conformité", 1)[1]


def test_ui_active_and_failed_states_render_polling_and_error(client, app):
    with app.state.session_factory() as session:
        active = Tender(state="reading", progress=30)
        failed = Tender(state="failed", progress=100, error_message="llm_configuration_error")
        session.add_all([active, failed])
        session.commit()
        active_id, failed_id = active.id, failed.id

    page = client.get(f"/ui/tenders/{active_id}")
    assert page.status_code == 200
    assert f'hx-get="/ui/tenders/{active_id}/status"' in page.text
    assert "every 2s" in page.text
    assert "Lecture des fichiers" in page.text
    fragment = client.get(f"/ui/tenders/{active_id}/status")
    assert fragment.status_code == 200
    assert f'hx-get="/ui/tenders/{active_id}/status"' in fragment.text

    failed_page = client.get(f"/ui/tenders/{failed_id}")
    assert failed_page.status_code == 200
    assert "Échec de l&#39;analyse" in failed_page.text
    assert "Clé API LLM non configurée" in failed_page.text
    assert "Lancer la vérification" not in failed_page.text
    assert client.post(
        f"/ui/tenders/{failed_id}/check",
        data={"csrf_token": get_token(client, "/ui/profiles/new"), "profile_id": "a" * 32},
    ).status_code == 404
    assert client.get("/ui/tenders/inexistant").status_code == 404
    assert client.get(f"/ui/tenders/{'a' * 32}").status_code == 404


def test_ui_upload_errors_and_empty_file(client, tmp_path):
    token = get_token(client, "/ui/tenders/new")
    empty = client.post(
        "/ui/tenders",
        data={"csrf_token": token},
        files={"file": ("vide.pdf", b"", "application/pdf")},
    )
    assert empty.status_code == 422
    assert "Fichier vide" in empty.text

    app = make_app(tmp_path / "small", MAX_UPLOAD_MB=0.0001)
    small_client = TestClient(app)
    small_token = get_token(small_client, "/ui/tenders/new")
    too_big = small_client.post(
        "/ui/tenders",
        data={"csrf_token": small_token},
        files={"file": ("big.pdf", b"%PDF-1.7" + b"x" * 2000, "application/pdf")},
    )
    assert too_big.status_code == 413
    assert "trop volumineux" in too_big.text
