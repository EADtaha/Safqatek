"""Unit tests for SQLAlchemy persistence models and custom column types (§6)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import StatementError

from app.db import (
    Check,
    CompanyProfile,
    Correction,
    Document,
    Guarantee,
    Page,
    Qualification,
    Reference,
    Requirement,
    SourceFile,
    Tender,
    create_db_engine,
    init_db,
    make_session_factory,
)


@pytest.fixture()
def session_factory(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path / 'test.db'}")
    init_db(engine)
    return make_session_factory(engine)


def make_tender() -> Tender:
    return Tender(
        state="ready",
        reference="05/2026",
        date_limite=date(2026, 3, 15),
        date_limite_state="verified",
        date_limite_brut="15 mars 2026",
        date_limite_page=1,
        date_limite_file_id="f1",
        caution_montant=Decimal("1500000.00"),
        caution_forme="caution bancaire",
        caution_state="verified",
        unsupported_files=[{"original_name": "x.exe", "reason": "unsupported_type"}],
        failed_windows=[{"file_id": "f1", "reason": "llm_timeout"}],
        conflicts=[],
        criteres_attribution=[{"libelle": "Prix", "ponderation": 40.0, "page": 2}],
    )


def test_all_six_specified_entities_exist(session_factory):
    engine = session_factory.kw["bind"]
    tables = set(inspect(engine).get_table_names())
    assert {
        "tenders", "source_files", "pages", "requirements", "checks",
        "corrections", "company_profiles", "documents", "references",
        "qualifications", "guarantees",
    } <= tables


def test_money_is_stored_as_integer_centimes(session_factory):
    with session_factory() as session:
        tender = make_tender()
        session.add(tender)
        session.commit()
        raw = session.execute(
            text("SELECT caution_montant FROM tenders WHERE id = :id"),
            {"id": tender.id},
        ).scalar_one()
        assert raw == 150000000
        assert isinstance(raw, int)
        loaded = session.get(Tender, tender.id)
        assert loaded.caution_montant == Decimal("1500000")
        assert isinstance(loaded.caution_montant, Decimal)


@pytest.mark.parametrize("bad", [12.5, True, "100", Decimal("NaN"), Decimal("1.005")])
def test_money_rejects_float_bool_string_nan_and_sub_centimes(session_factory, bad):
    with session_factory() as session:
        session.add(Tender(caution_montant=bad))
        with pytest.raises((StatementError, ValueError, TypeError)):
            session.commit()
        session.rollback()


def test_money_round_trips_cents_and_negative_values(session_factory):
    with session_factory() as session:
        t1 = Tender(caution_montant=Decimal("123.45"))
        t2 = Tender(caution_montant=Decimal("-0.01"))
        session.add_all([t1, t2])
        session.commit()
        session.expire_all()
        assert session.get(Tender, t1.id).caution_montant == Decimal("123.45")
        assert session.get(Tender, t2.id).caution_montant == Decimal("-0.01")


def test_typed_json_round_trips_decimal_dates_and_nested_values(session_factory):
    payload = {
        "min_amount_mad": {"brut": "1,5 MDH", "valeur": Decimal("1500000.0")},
        "min_count": {"brut": "2 marchés", "valeur": 2},
        "date": date(2026, 3, 15),
        "nested": [Decimal("0.10"), {"when": datetime(2026, 1, 1, tzinfo=timezone.utc)}],
        "__safqatek_type__": "not-a-tag",
    }
    with session_factory() as session:
        profile = CompanyProfile(raison_sociale="ACME", profil_test=True)
        session.add(profile)
        session.commit()
        correction = Correction(
            check_id="c1", field="structured_params.min_amount_mad",
            ancienne_valeur=None, nouvelle_valeur=payload,
            horodatage=datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc),
        )
        # Correction needs a real check via FK; use model only after creating chain.
        tender = make_tender()
        session.add(tender)
        session.flush()
        req = Requirement(
            tender_id=tender.id, categorie="technique", texte="Deux marchés.",
            file_id="f1", page=1, extrait_source="extrait source", eliminatoire=False,
            confiance=0.9, structured_params=payload, verification_state="verified",
        )
        session.add(req)
        session.flush()
        check = Check(
            tender_id=tender.id, requirement_id=req.id, profile_id=profile.id,
            rule_id="R5", statut="Conforme", justification="OK", gravite="majeur",
            run_id="run1",
        )
        session.add(check)
        session.flush()
        correction.check_id = check.id
        session.add(correction)
        session.commit()
        session.expire_all()
        loaded = session.get(Requirement, req.id)
        assert loaded.structured_params["min_amount_mad"]["valeur"] == Decimal("1500000.0")
        assert loaded.structured_params["date"] == date(2026, 3, 15)
        assert loaded.structured_params["nested"][0] == Decimal("0.10")
        assert loaded.structured_params["nested"][1]["when"] == datetime(
            2026, 1, 1, tzinfo=timezone.utc
        )
        assert loaded.structured_params["__safqatek_type__"] == "not-a-tag"
        corr = session.get(Correction, correction.id)
        assert corr.nouvelle_valeur["min_amount_mad"]["valeur"] == Decimal("1500000.0")


def test_tender_and_profile_relationships_persist(session_factory):
    with session_factory() as session:
        tender = make_tender()
        sf = SourceFile(
            id="f1", tender=tender, original_name="a.pdf", sha256="a" * 64, type="pdf",
            page_count=1, status="ok", failed_pages=[],
        )
        page = Page(tender=tender, file_id="f1", num=1, method="native", text="Texte", status="ok")
        req = Requirement(
            tender=tender, categorie="administratif", texte="Pièce",
            file_id="f1", page=1, extrait_source="Texte", eliminatoire=True,
            confiance=0.8, structured_params={"required_doc_type": None},
            verification_state="pending",
        )
        profile = CompanyProfile(
            raison_sociale="ACME SARL", ice="001234567000089",
            forme_juridique="SARL", effectif=12, profil_test=False,
            documents=[Document(type="attestation_fiscale", date_expiration=date(2026, 5, 1))],
            references=[Reference(objet="Route", montant=Decimal("1000000"), annee=2024, client="X")],
            qualifications=[Qualification(secteur="BTP", classe="B2")],
            guarantees=[Guarantee(tender_reference="05/2026", montant=Decimal("50000"), forme="bancaire")],
        )
        session.add(profile)
        session.flush()
        check = Check(
            tender=tender, requirement=req, profile_id=profile.id, rule_id="R2",
            statut="Manquant", justification="Absente", gravite="éliminatoire", run_id="r1",
        )
        corr = Correction(
            check=check, field="statut", ancienne_valeur="Manquant",
            nouvelle_valeur="Conforme", horodatage=datetime(2026, 12, 21, tzinfo=timezone.utc),
        )
        session.add_all([tender, sf, page, req, profile, check, corr])
        session.commit()
        session.expire_all()

        loaded = session.execute(select(Tender)).scalar_one()
        assert loaded.reference == "05/2026"
        assert len(loaded.source_files) == 1
        assert len(loaded.pages) == 1
        assert len(loaded.requirements) == 1
        assert len(loaded.checks) == 1
        assert loaded.checks[0].corrections[0].nouvelle_valeur == "Conforme"
        loaded_profile = session.execute(select(CompanyProfile)).scalar_one()
        assert loaded_profile.references[0].montant == Decimal("1000000")
        assert loaded_profile.documents[0].date_expiration == date(2026, 5, 1)
        assert loaded_profile.qualifications[0].classe == "B2"
        assert loaded_profile.guarantees[0].montant == Decimal("50000")
        assert loaded.checks[0].review_state == "unreviewed"


def test_deleting_tender_cascades_to_files_pages_requirements_checks_corrections(session_factory):
    with session_factory() as session:
        profile = CompanyProfile(raison_sociale="ACME")
        session.add(profile)
        session.flush()
        tender = make_tender()
        sf = SourceFile(
            id="f1", tender=tender, original_name="a.pdf", sha256="a" * 64, type="pdf",
            page_count=1, status="ok", failed_pages=[],
        )
        page = Page(tender=tender, file_id="f1", num=1, method="native", text="x", status="ok")
        req = Requirement(
            tender=tender, categorie="administratif", texte="x", file_id="f1",
            page=1, extrait_source="x", eliminatoire=False, confiance=0.9,
            structured_params={}, verification_state="pending",
        )
        check = Check(
            tender=tender, requirement=req, profile_id=profile.id, rule_id="R2",
            statut="Manquant", justification="x", gravite="majeur", run_id="r1",
        )
        corr = Correction(
            check=check, field="statut", ancienne_valeur="Manquant",
            nouvelle_valeur="Conforme", horodatage=datetime(2026, 12, 21, tzinfo=timezone.utc),
        )
        session.add_all([profile, tender, sf, page, req, check, corr])
        session.commit()
        tender_id = tender.id
        session.delete(session.get(Tender, tender_id))
        session.commit()

        for model in (Tender, SourceFile, Page, Requirement, Check, Correction):
            assert session.execute(select(model)).scalars().all() == []
        assert session.get(CompanyProfile, profile.id) is not None


def test_tender_created_at_is_utc_and_state_default_exists(session_factory):
    with session_factory() as session:
        tender = Tender()
        session.add(tender)
        session.commit()
        loaded = session.get(Tender, tender.id)
        assert loaded.state == "queued"
        assert loaded.created_at is not None
        assert loaded.progress == 0
