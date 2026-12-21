"""Shared helpers for the rules engine (pure, deterministic)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.rules.models import (
    Check,
    Gravite,
    Statut,
)

OCR_WARNING = "Extrait issu d'un OCR : les chiffres peuvent être erronés."
FAIL_STATUSES: tuple[str, ...] = ("Non conforme", "Manquant", "Expiré")
USABLE_STATES: tuple[str, ...] = ("verified", "ocr_only")


def requirement_gravity(requirement: Any) -> Gravite:
    """Gravity per steering §10: éliminatoire if flagged, otherwise majeur."""
    return (
        "éliminatoire"
        if bool(getattr(requirement, "eliminatoire", False))
        else "majeur"
    )


def base_check(
    requirement: Any,
    profile: Any,
    rule_id: str,
    statut: Statut,
    justification: str,
    warnings: list[str] | None = None,
    gravite: Gravite | None = None,
) -> Check:
    return Check(
        rule_id=rule_id,
        statut=statut,
        justification=justification,
        gravite=gravite if gravite is not None else requirement_gravity(requirement),
        requirement_id=getattr(requirement, "id", None),
        profile_id=getattr(profile, "id", None),
        warnings=list(warnings or []),
    )


def ocr_warnings(requirement: Any) -> list[str]:
    state = getattr(requirement, "verification_state", "pending")
    return [OCR_WARNING] if state == "ocr_only" else []


def is_ocr_unconfirmed(requirement: Any) -> bool:
    """True when a numeric/date comparison must stay À vérifier because of OCR."""
    if getattr(requirement, "verification_state", "pending") != "ocr_only":
        return False
    return not bool(getattr(requirement, "ocr_confirmed", False))


def resolve_deadline(date_limite: Any) -> tuple[date | None, bool]:
    """Return ``(date, usable)``; a usable deadline is verified (or OCR-confirmed).

    Accepts a plain ``date``, a ``DateLimite``, or any object with the same
    attributes (such as ``verification.VerifiedDateLimite``).
    """
    if date_limite is None:
        return None, False
    if isinstance(date_limite, datetime):
        return date_limite.date(), True
    if isinstance(date_limite, date):
        return date_limite, True
    state = getattr(date_limite, "verification_state", None)
    if state is None:
        return None, False
    valeur = getattr(date_limite, "valeur", None)
    if isinstance(valeur, datetime):
        valeur = valeur.date()
    usable = state == "verified" or (
        state == "ocr_only" and bool(getattr(date_limite, "ocr_confirmed", False))
    )
    if not usable or not isinstance(valeur, date):
        return None, False
    return valeur, True


def requirement_params(requirement: Any) -> dict:
    params = getattr(requirement, "structured_params", None)
    return params if isinstance(params, dict) else {}


def doc_type_from_params(params: dict) -> str | None:
    """Return a non-empty document type string, or ``None`` if absent/blank."""
    value = params.get("required_doc_type")
    if isinstance(value, str) and value.strip():
        return value
    return None


def param_value(params: dict, name: str) -> tuple[bool, Any]:
    """Return ``(present, value)`` for a verified structured parameter.

    Verified numeric parameters are ``{"brut": ..., "valeur": ...}``.
    A non-dict entry is treated as present but unusable (value ``None``).
    """
    if name not in params or params.get(name) is None:
        return False, None
    entry = params.get(name)
    if not isinstance(entry, dict):
        return True, None
    return True, entry.get("valeur")


def is_decimal_amount(value: Any) -> bool:
    return (
        isinstance(value, Decimal)
        and value.is_finite()
        and value >= Decimal(0)
    )


def is_non_negative_int(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return value >= 0


def format_date(value: date | None) -> str:
    return value.strftime("%d/%m/%Y") if value is not None else "date inconnue"


def merge_warnings(*warning_lists: list[str]) -> list[str]:
    merged: list[str] = []
    for warnings in warning_lists:
        for warning in warnings:
            if warning not in merged:
                merged.append(warning)
    return merged
