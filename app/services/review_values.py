"""Parse and normalize human review correction values from API JSON or HTML forms."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from app.review import ReviewError

_MONEY_FIELDS = {"structured_params.min_amount_mad"}
_INT_FIELDS = {"structured_params.min_count", "structured_params.max_age_years"}


def _parse_decimal(value: Any, label: str = "Montant") -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise ReviewError(f"{label} invalide : décimal ou entier attendu (jamais de float).")
    if isinstance(value, int):
        amount = Decimal(value)
    elif isinstance(value, Decimal):
        amount = value
    elif isinstance(value, str):
        cleaned = value.strip().replace(" ", "").replace(",", ".")
        if not cleaned:
            raise ReviewError(f"{label} requis.")
        try:
            amount = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ReviewError(f"{label} invalide.") from exc
    else:
        raise ReviewError(f"{label} invalide.")
    if not amount.is_finite() or amount < 0:
        raise ReviewError(f"{label} invalide : valeur positive requise.")
    scaled = amount * Decimal(100)
    if scaled != scaled.to_integral_value():
        raise ReviewError(f"{label} invalide : deux décimales maximum.")
    return amount


def _parse_int(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise ReviewError(f"{label} invalide : entier positif ou nul requis.")
    if isinstance(value, int):
        if value < 0:
            raise ReviewError(f"{label} invalide : entier positif ou nul requis.")
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    raise ReviewError(f"{label} invalide : entier positif ou nul requis.")


def prepare_review_value(action: str, field: str | None, value: Any) -> Any:
    """Return a value accepted by :mod:`app.review` for a correction action."""
    if action != "correct" or field is None:
        return value
    if field in _MONEY_FIELDS:
        if value is None:
            return None
        if isinstance(value, dict):
            inner = value.get("valeur")
            if inner is None:
                raise ReviewError("Montant invalide : valeur requise.")
            amount = _parse_decimal(inner)
            brut = value.get("brut")
            if brut is not None and not isinstance(brut, str):
                raise ReviewError("Montant invalide : brut textuel attendu.")
            return {"brut": brut, "valeur": amount} if brut is not None else amount
        return _parse_decimal(value)
    if field in _INT_FIELDS:
        if value is None:
            return None
        if isinstance(value, dict):
            inner = value.get("valeur")
            if inner is None:
                raise ReviewError("Paramètre invalide : valeur requise.")
            number = _parse_int(inner, "Paramètre")
            brut = value.get("brut")
            if brut is not None and not isinstance(brut, str):
                raise ReviewError("Paramètre invalide : brut textuel attendu.")
            return {"brut": brut, "valeur": number} if brut is not None else number
        return _parse_int(value, "Paramètre")
    if field == "structured_params.similarity_required":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false", "on"):
            return value.strip().lower() != "false"
        raise ReviewError("similarity_required doit être un booléen.")
    if field == "structured_params.required_doc_type":
        if value is None:
            return None
        if not isinstance(value, str):
            raise ReviewError("Type de pièce invalide : chaîne non vide ou null.")
        cleaned = value.strip()
        return cleaned or None
    if field == "structured_params.required_qualification":
        if value is None:
            return None
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            parts = [part.strip() for part in value.split("|")]
            if len(parts) != 2 or not parts[0] or not parts[1]:
                raise ReviewError("Qualification invalide : format « secteur | classe » attendu.")
            return {"secteur": parts[0], "classe": parts[1]}
        raise ReviewError("Qualification invalide : objet {secteur, classe} attendu.")
    return value
