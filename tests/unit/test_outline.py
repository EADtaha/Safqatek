"""Unit tests for memo outline generation and local placeholder filling (§13)."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.config import Config, DomainData
from app.factory import create_app
from app.ingestion.errors import ConfigurationError
from app.llm.errors import LLMTimeoutError
from app.outline import (
    ALLOWED_PLACEHOLDERS,
    COMPLETE,
    OutlineError,
    fill_placeholders,
    generate_outline,
    profile_placeholders,
)
from app.outline.generator import OutlineResponse
from tests.unit.test_api import fake_extractor, make_domain, make_pdf, upload_tender, create_profile


class Obj:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def make_profile_obj():
    return Obj(
        raison_sociale="ACME SARL",
        ice="001234567000089",
        forme_juridique="SARL",
        effectif=25,
        documents=[Obj(type="attestation_fiscale", date_expiration=date(2099, 5, 1))],
        references=[Obj(objet="Route", client="X", annee=2026, montant=Decimal("100000.50"))],
        qualifications=[Obj(secteur="BTP", classe="B2")],
        guarantees=[Obj(tender_reference="05/2026", montant=Decimal("50000"), forme="bancaire")],
    )


def test_fill_placeholders_replaces_known_and_marks_unknown_and_empty():
    values = {"raison_sociale": "ACME SARL", "ice": "", "documents": "attestation"}
    assert fill_placeholders("Société {{raison_sociale}}", values) == "Société ACME SARL"
    assert fill_placeholders("ICE {{ ice }}", values) == f"ICE {COMPLETE}"
    assert fill_placeholders("{{documents}} / {{inconnu}}", values) == f"attestation / {COMPLETE}"
    assert fill_placeholders("Texte sans emplacement", values) == "Texte sans emplacement"
    assert fill_placeholders("{{documents.raison_sociale}}", values) == COMPLETE
    assert fill_placeholders("{{__import__}}", values) == COMPLETE
    assert fill_placeholders("", values) == ""


def test_profile_placeholders_are_derived_only_from_profile():
    values = profile_placeholders(make_profile_obj())
    assert set(values) == set(ALLOWED_PLACEHOLDERS)
    assert values["raison_sociale"] == "ACME SARL"
    assert values["effectif"] == "25"
    assert "attestation_fiscale" in values["documents"]
    assert "01/05/2099" in values["documents"]
    assert "100 000,50 MAD" in values["references"]
    assert "BTP : B2" == values["qualifications"]
    assert "05/2026" in values["garanties"] and "50 000,00 MAD" in values["garanties"]


def test_generate_outline_sends_only_award_criteria_and_fills_placeholders():
    captured = {}

    def fake_llm(prompt, config):
        captured["prompt"] = prompt
        return json.dumps({"sections": [
            {"titre": "Présentation de {{raison_sociale}}", "points": [
                "ICE : {{ice}}",
                "Références : {{references}}",
                "Inconnu : {{inventé}}",
                "Titres : {{qualifications}}",
            ]},
            {"titre": "Méthodologie pour le critère prix", "points": ["Détail {{documents}}"]},
        ]})

    profile = make_profile_obj()
    profile.ice = "CANARY_ICE_PROFILE_VALUE"
    result = generate_outline(
        [
            {"libelle": "Prix", "ponderation": 40.0, "page": 7},
            {"libelle": "Technique", "ponderation": None, "page": 8},
            {"libelle": "", "ponderation": 10},
        ],
        profile,
        Config(),
        llm_call=fake_llm,
        now=datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc),
    )
    prompt = captured["prompt"]
    assert "Prix" in prompt and "Technique" in prompt and "40.0" in prompt
    # Only award criteria are sent: no profile canary, no page numbers, no tender text.
    assert "CANARY_ICE_PROFILE_VALUE" not in prompt
    assert "ACME" not in prompt
    assert "attestation_fiscale" not in prompt
    # Page provenance is not award-criteria data and is stripped from the LLM payload.
    data_part = prompt.split("<data>", 1)[1].split("</data>", 1)[0]
    assert "page" not in data_part
    assert json.loads(data_part) == [
        {"libelle": "Prix", "ponderation": 40.0},
        {"libelle": "Technique", "ponderation": None},
    ]
    assert result["sections"][0]["titre"] == "Présentation de ACME SARL"
    points = result["sections"][0]["points"]
    assert points[0] == "ICE : CANARY_ICE_PROFILE_VALUE"
    assert "100 000,50 MAD" in points[1]
    assert points[2] == f"Inconnu : {COMPLETE}"
    assert "BTP : B2" in points[3]
    assert result["generated_at"] == "2026-12-21T10:00:00+00:00"
    assert "validé" in result["avertissement"].lower()


def test_generate_outline_retries_once_on_invalid_json_then_succeeds():
    calls = []

    def fake_llm(prompt, config):
        calls.append(prompt)
        if len(calls) == 1:
            return "not json"
        return json.dumps({"sections": [{"titre": "Titre", "points": []}]})

    result = generate_outline([], make_profile_obj(), Config(), llm_call=fake_llm)
    assert len(calls) == 2
    assert "Previous response was invalid" in calls[1]
    assert result["sections"] == [{"titre": "Titre", "points": []}]


def test_generate_outline_rejects_invalid_schema_twice():
    calls = []

    def fake_llm(prompt, config):
        calls.append(prompt)
        return json.dumps({"sections": [], "extra": 1})

    with pytest.raises(OutlineError) as exc_info:
        generate_outline([], make_profile_obj(), Config(), llm_call=fake_llm)
    assert len(calls) == 2
    assert "ACME" not in str(exc_info.value)
    assert "001234567000089" not in str(exc_info.value)


@pytest.mark.parametrize("bad", [
    {"sections": []},
    {"sections": [{"titre": " "}]},
    {"sections": [{"titre": "x" * 201}]},
    {"sections": [{"titre": "ok", "points": ["x" * 501]}]},
    {"sections": [{"titre": "ok", "points": [], "extra": 1}]},
])
def test_outline_schema_rejects_bad_shapes(bad):
    with pytest.raises(Exception):
        OutlineResponse.model_validate(bad)


def test_generate_outline_maps_llm_errors_safely():
    def timeout(prompt, config):
        raise LLMTimeoutError("timeout with ACME secret")

    with pytest.raises(OutlineError) as exc_info:
        generate_outline([], make_profile_obj(), Config(), llm_call=timeout)
    assert "ACME" not in str(exc_info.value)
    assert "timeout" not in str(exc_info.value).lower()

    def no_key(prompt, config):
        raise ConfigurationError("LLM_API_KEY missing")

    with pytest.raises(OutlineError) as exc_info2:
        generate_outline([], make_profile_obj(), Config(), llm_call=no_key)
    assert "Clé API" in str(exc_info2.value)


# ── API route ──────────────────────────────────────────────────────────────────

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


@pytest.fixture()
def app(tmp_path):
    app = create_app(
        config=Config(),
        domain=make_domain(),
        database_url=f"sqlite:///{tmp_path / 'o.db'}",
        upload_dir=tmp_path / "uploads",
        extractor=fake_extractor,
    )
    app.state.outline_llm = lambda prompt, config: json.dumps({"sections": [
        {"titre": "Présentation de {{raison_sociale}}", "points": ["ICE : {{ice}}", "{{inconnu}}"]}
    ]})
    return app


@pytest.fixture()
def client(app):
    return TestClient(app)


def test_outline_route_persists_filled_outline(client, app, profile_payload):
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)
    client.post(f"/tenders/{tender_id}/check", params={"profile_id": profile_id})
    response = client.post(f"/tenders/{tender_id}/outline", params={"profile_id": profile_id})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["profile_id"] == profile_id
    sections = body["outline"]["sections"]
    assert sections[0]["titre"] == "Présentation de ACME SARL"
    assert sections[0]["points"][0] == "ICE : 001234567000089"
    assert sections[0]["points"][1] == COMPLETE

    # Without profile_id the latest check-run profile is used.
    again = client.post(f"/tenders/{tender_id}/outline")
    assert again.status_code == 200
    from app.db import Tender
    with app.state.session_factory() as session:
        tender = session.get(Tender, tender_id)
        assert tender.outline["sections"][0]["titre"] == "Présentation de ACME SARL"


def test_outline_route_errors(client, app, profile_payload):
    assert client.post("/tenders/inexistant/outline").status_code == 404
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)
    assert client.post(
        f"/tenders/{tender_id}/outline", params={"profile_id": "a" * 32}
    ).status_code == 404
    assert client.post(
        f"/tenders/{tender_id}/outline", params={"profile_id": "inexistant"}
    ).status_code == 404
    no_profile = client.post(f"/tenders/{tender_id}/outline")
    assert no_profile.status_code == 422
    assert set(no_profile.json()) == {"code", "message"}

    def boom(prompt, config):
        raise RuntimeError("ACME profile secret leaked?")
    app.state.outline_llm = boom
    failed = client.post(f"/tenders/{tender_id}/outline", params={"profile_id": profile_id})
    assert failed.status_code == 502
    assert failed.json()["code"] == "outline_failed"
    assert "ACME" not in failed.text
    assert "Traceback" not in failed.text


def test_outline_route_llm_configuration_error(client, app, profile_payload):
    profile_id = create_profile(client, profile_payload)
    tender_id = upload_tender(client)

    def no_key(prompt, config):
        raise ConfigurationError("LLM_API_KEY missing")
    app.state.outline_llm = no_key
    response = client.post(f"/tenders/{tender_id}/outline", params={"profile_id": profile_id})
    assert response.status_code == 503
    assert response.json()["code"] == "llm_configuration_error"
