"""R2 + R3 — required administrative document, presence and expiry (steering §10)."""

from __future__ import annotations

from typing import Any

from app.verification.normalize import normalize_text

from app.rules.helpers import (
    base_check,
    doc_type_from_params,
    format_date,
    is_ocr_unconfirmed,
    ocr_warnings,
    requirement_params,
    resolve_deadline,
)
from app.rules.models import Check, RuleConfig


def check_document(
    requirement: Any,
    profile: Any,
    date_limite: Any,
    config: Any,
    rules_config: RuleConfig,
) -> Check:
    """R2 absent → Manquant; R3 expiry < deadline → Expiré, unknown → À vérifier."""
    params = requirement_params(requirement)
    doc_type = doc_type_from_params(params)
    warnings = ocr_warnings(requirement)
    if doc_type is None:
        return base_check(
            requirement, profile, "R2", "À vérifier",
            "Type de pièce requis absent des paramètres vérifiés.",
            warnings=warnings,
        )

    target = normalize_text(doc_type)
    matches = [
        doc for doc in profile.documents
        if normalize_text(getattr(doc, "type", "")) == target
    ]
    if not matches:
        return base_check(
            requirement, profile, "R2", "Manquant",
            f"Pièce « {doc_type} » absente du profil (0 document correspondant).",
            warnings=warnings,
        )

    # Numeric/date comparison on OCR text stays À vérifier until human confirm.
    if is_ocr_unconfirmed(requirement):
        return base_check(
            requirement, profile, "R3", "À vérifier",
            f"Extrait OCR non confirmé : l'expiration de la pièce « {doc_type} » "
            "ne peut pas être comparée à la date limite.",
            warnings=warnings,
        )

    deadline, deadline_ok = resolve_deadline(date_limite)
    if not deadline_ok or deadline is None:
        return base_check(
            requirement, profile, "R3", "À vérifier",
            f"Date limite non vérifiée : l'expiration de la pièce « {doc_type} » "
            "ne peut pas être comparée.",
            warnings=warnings,
        )

    with_expiry = [doc for doc in matches if doc.date_expiration is not None]
    without_expiry = [doc for doc in matches if doc.date_expiration is None]

    valid = [doc for doc in with_expiry if doc.date_expiration >= deadline]
    if valid:
        best = max(valid, key=lambda doc: doc.date_expiration)
        return base_check(
            requirement, profile, "R3", "Conforme",
            f"Pièce « {doc_type} » valide : expiration le "
            f"{format_date(best.date_expiration)}, date limite le {format_date(deadline)}.",
            warnings=warnings,
        )

    if without_expiry:
        return base_check(
            requirement, profile, "R3", "À vérifier",
            f"Pièce « {doc_type} » sans date d'expiration : expiration non vérifiable.",
            warnings=warnings,
        )

    latest = max(with_expiry, key=lambda doc: doc.date_expiration)
    return base_check(
        requirement, profile, "R3", "Expiré",
        f"Pièce « {doc_type} » expirée : expiration le "
        f"{format_date(latest.date_expiration)}, antérieure à la date limite le "
        f"{format_date(deadline)}.",
        warnings=warnings,
    )
