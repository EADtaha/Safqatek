"""Company profile persistence and JSON serialization (shared by API and UI)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import ProfileIn
from app.db import (
    CompanyProfile,
    Document,
    Guarantee,
    Qualification,
    Reference,
)
from app.services.analysis_service import json_safe


def apply_profile(profile: CompanyProfile, payload: ProfileIn) -> None:
    profile.raison_sociale = payload.raison_sociale
    profile.ice = payload.ice
    profile.forme_juridique = payload.forme_juridique
    profile.effectif = payload.effectif
    profile.profil_test = bool(payload.profil_test)
    profile.documents = [
        Document(
            type=item.type,
            date_expiration=item.date_expiration,
            fichier=item.fichier,
        )
        for item in payload.documents
    ]
    profile.references = [
        Reference(
            objet=item.objet,
            montant=item.montant,
            annee=item.annee,
            client=item.client,
        )
        for item in payload.references
    ]
    profile.qualifications = [
        Qualification(secteur=item.secteur, classe=item.classe)
        for item in payload.qualifications
    ]
    profile.guarantees = [
        Guarantee(
            tender_reference=item.tender_reference,
            montant=item.montant,
            forme=item.forme,
        )
        for item in payload.guarantees
    ]


def create_profile(session: Session, payload: ProfileIn) -> CompanyProfile:
    profile = CompanyProfile(raison_sociale=payload.raison_sociale)
    apply_profile(profile, payload)
    session.add(profile)
    session.commit()
    return profile


def update_profile(
    session: Session, profile: CompanyProfile, payload: ProfileIn
) -> CompanyProfile:
    apply_profile(profile, payload)
    session.commit()
    return profile


def list_profiles(session: Session) -> list[CompanyProfile]:
    return list(
        session.execute(
            select(CompanyProfile).order_by(CompanyProfile.raison_sociale.asc())
        ).scalars().all()
    )


def profile_json(profile: CompanyProfile) -> dict[str, Any]:
    return json_safe({
        "id": profile.id,
        "raison_sociale": profile.raison_sociale,
        "ice": profile.ice,
        "forme_juridique": profile.forme_juridique,
        "effectif": profile.effectif,
        "profil_test": bool(profile.profil_test),
        "documents": [
            {
                "id": doc.id,
                "type": doc.type,
                "date_expiration": doc.date_expiration,
                "fichier": doc.fichier,
            }
            for doc in profile.documents
        ],
        "references": [
            {
                "id": ref.id,
                "objet": ref.objet,
                "montant": ref.montant,
                "annee": ref.annee,
                "client": ref.client,
            }
            for ref in profile.references
        ],
        "qualifications": [
            {"id": q.id, "secteur": q.secteur, "classe": q.classe}
            for q in profile.qualifications
        ],
        "guarantees": [
            {
                "id": g.id,
                "tender_reference": g.tender_reference,
                "montant": g.montant,
                "forme": g.forme,
            }
            for g in profile.guarantees
        ],
    })
