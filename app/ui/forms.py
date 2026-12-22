"""Parse French HTML forms into validated API schemas."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from pydantic import ValidationError

from app.api.schemas import (
    ProfileDocumentIn,
    ProfileGuaranteeIn,
    ProfileIn,
    ProfileQualificationIn,
    ProfileReferenceIn,
)
from app.ui.errors import UiError

FIELD_LABELS = {
    "raison_sociale": "Raison sociale",
    "ice": "ICE",
    "forme_juridique": "Forme juridique",
    "effectif": "Effectif",
    "documents": "Documents",
    "references": "Références",
    "qualifications": "Qualifications",
    "guarantees": "Garanties",
    "montant": "Montant",
    "annee": "Année",
    "date_expiration": "Date d'expiration",
    "type": "Type",
    "secteur": "Secteur",
    "classe": "Classe",
}


def validation_message(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "Données invalides."
    first = errors[0]
    loc = [str(part) for part in first.get("loc", ()) if isinstance(part, str)]
    field = loc[0] if loc else ""
    label = FIELD_LABELS.get(field, field or "données")
    message = str(first.get("msg") or "Valeur invalide.")
    if "Value error, " in message:
        message = message.split("Value error, ", 1)[1]
    elif message.startswith("Field required"):
        message = "champ requis"
    elif message.startswith("Input should be a valid"):
        message = "valeur invalide"
    elif message.startswith("String should have at least"):
        message = "valeur requise"
    return f"{label} : {message}"


def _lines(value: str | None) -> list[str]:
    if not value:
        return []
    return [line.strip() for line in value.splitlines() if line.strip()]


def _parse_date(raw: str) -> date | None:
    raw = raw.strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise UiError(
            422, "Date invalide : format attendu AAAA-MM-JJ (ex. 2026-12-31)."
        ) from exc


def _parse_money_input(raw: str) -> str | None:
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        amount = Decimal(cleaned.replace(" ", "").replace(",", "."))
    except InvalidOperation as exc:
        raise UiError(422, "Montant invalide.") from exc
    if not amount.is_finite() or amount < 0:
        raise UiError(422, "Montant invalide : valeur positive requise.")
    return str(amount)


def _part(parts: list[str], index: int) -> str:
    return parts[index].strip() if index < len(parts) else ""


def parse_profile_form(form: Mapping[str, Any]) -> ProfileIn:
    def text(name: str) -> str:
        value = form.get(name)
        return value.strip() if isinstance(value, str) else ""

    effectif_raw = text("effectif")
    effectif = None
    if effectif_raw:
        if not effectif_raw.isdigit():
            raise UiError(422, "Effectif : entier positif ou nul requis.")
        effectif = int(effectif_raw)

    try:
        documents: list[ProfileDocumentIn] = []
        for line in _lines(form.get("documents")):
            parts = line.split("|")
            kind = _part(parts, 0)
            if not kind:
                raise UiError(422, "Documents : type requis sur chaque ligne.")
            documents.append(ProfileDocumentIn(
                type=kind,
                date_expiration=_parse_date(_part(parts, 1)),
                fichier=_part(parts, 2) or None,
            ))

        references: list[ProfileReferenceIn] = []
        for line in _lines(form.get("references")):
            parts = line.split("|")
            objet = _part(parts, 0) or None
            montant = _parse_money_input(_part(parts, 1))
            annee_raw = _part(parts, 2)
            annee = None
            if annee_raw:
                if not annee_raw.isdigit():
                    raise UiError(422, "Références : année invalide (AAAA).")
                annee = int(annee_raw)
            client = _part(parts, 3) or None
            if not any((objet, montant, annee, client)):
                continue
            references.append(ProfileReferenceIn(
                objet=objet, montant=montant, annee=annee, client=client,
            ))

        qualifications: list[ProfileQualificationIn] = []
        for line in _lines(form.get("qualifications")):
            parts = line.split("|")
            secteur = _part(parts, 0)
            classe = _part(parts, 1)
            if not secteur or not classe:
                raise UiError(422, "Qualifications : format « secteur | classe » attendu.")
            qualifications.append(ProfileQualificationIn(secteur=secteur, classe=classe))

        guarantees: list[ProfileGuaranteeIn] = []
        for line in _lines(form.get("guarantees")):
            parts = line.split("|")
            ref_text = _part(parts, 0) or None
            montant = _parse_money_input(_part(parts, 1))
            forme = _part(parts, 2) or None
            if not any((ref_text, montant, forme)):
                continue
            guarantees.append(ProfileGuaranteeIn(
                tender_reference=ref_text, montant=montant, forme=forme,
            ))
    except ValidationError as exc:
        raise UiError(422, validation_message(exc)) from exc

    profil_test = text("profil_test").lower() in ("1", "on", "true", "oui")
    try:
        return ProfileIn(
            raison_sociale=text("raison_sociale"),
            ice=text("ice") or None,
            forme_juridique=text("forme_juridique") or None,
            effectif=effectif,
            profil_test=profil_test,
            documents=documents,
            references=references,
            qualifications=qualifications,
            guarantees=guarantees,
        )
    except ValidationError as exc:
        raise UiError(422, validation_message(exc)) from exc
