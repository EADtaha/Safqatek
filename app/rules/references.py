"""R5 — references: count passing amount and age filters (steering §10)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.rules.helpers import (
    base_check,
    is_decimal_amount,
    is_non_negative_int,
    is_ocr_unconfirmed,
    ocr_warnings,
    param_value,
    requirement_params,
    resolve_deadline,
)
from app.rules.models import Check, RuleConfig


def _filters_text(min_amount: Decimal | None, max_age: int | None) -> str:
    parts: list[str] = []
    if min_amount is not None:
        parts.append(f"montant minimal {min_amount} MAD")
    if max_age is not None:
        parts.append(f"ancienneté maximale {max_age} an(s)")
    return ", ".join(parts) if parts else "aucun filtre montant/ancienneté"


def check_references(
    requirement: Any,
    profile: Any,
    date_limite: Any,
    config: Any,
    rules_config: RuleConfig,
) -> Check:
    """R5: count below min_count → Non conforme; similarity/boundary → À vérifier."""
    params = requirement_params(requirement)
    warnings = ocr_warnings(requirement)

    if is_ocr_unconfirmed(requirement):
        return base_check(
            requirement, profile, "R5", "À vérifier",
            "Extrait OCR non confirmé : la comparaison chiffrée des références "
            "reste à vérifier.",
            warnings=warnings,
        )

    present_count, min_count = param_value(params, "min_count")
    if not present_count or not is_non_negative_int(min_count):
        return base_check(
            requirement, profile, "R5", "À vérifier",
            "Paramètre min_count absent ou invalide : nombre de références exigé "
            "non exploitable.",
            warnings=warnings,
        )

    present_amount, min_amount = param_value(params, "min_amount_mad")
    if present_amount and not is_decimal_amount(min_amount):
        return base_check(
            requirement, profile, "R5", "À vérifier",
            "Paramètre min_amount_mad invalide : montant minimal non exploitable.",
            warnings=warnings,
        )
    if not present_amount:
        min_amount = None

    present_age, max_age = param_value(params, "max_age_years")
    if present_age and not is_non_negative_int(max_age):
        return base_check(
            requirement, profile, "R5", "À vérifier",
            "Paramètre max_age_years invalide : ancienneté maximale non exploitable.",
            warnings=warnings,
        )
    if not present_age:
        max_age = None

    similarity = params.get("similarity_required", False)
    if not isinstance(similarity, bool):
        return base_check(
            requirement, profile, "R5", "À vérifier",
            "Paramètre similarity_required invalide : à vérifier.",
            warnings=warnings,
        )

    deadline = None
    boundary_year: int | None = None
    if max_age is not None:
        deadline, deadline_ok = resolve_deadline(date_limite)
        if not deadline_ok or deadline is None:
            return base_check(
                requirement, profile, "R5", "À vérifier",
                f"Date limite non vérifiée : filtre d'ancienneté ({max_age} an(s)) "
                "non applicable.",
                warnings=warnings,
            )
        boundary_year = deadline.year - max_age

    passing: list[Any] = []
    uncertain: list[Any] = []
    for reference in profile.references:
        if min_amount is not None:
            amount = getattr(reference, "montant", None)
            if (
                not isinstance(amount, Decimal)
                or not amount.is_finite()
                or amount < min_amount
            ):
                continue
        if max_age is not None and boundary_year is not None:
            year = getattr(reference, "annee", None)
            if isinstance(year, bool) or not isinstance(year, int) or year <= 0:
                uncertain.append(reference)
                continue
            if year < boundary_year:
                continue
            if year == boundary_year:
                uncertain.append(reference)
                continue
        passing.append(reference)

    count = len(passing)
    filters = _filters_text(min_amount, max_age)
    summary = (
        f"{count} référence(s) éligible(s) sur {min_count} exigée(s) ({filters})"
    )

    if count >= min_count:
        if similarity:
            return base_check(
                requirement, profile, "R5", "À vérifier",
                f"{summary} : la similarité des références doit être vérifiée "
                "manuellement.",
                warnings=warnings,
            )
        return base_check(
            requirement, profile, "R5", "Conforme",
            f"{summary} : seuil de références atteint.",
            warnings=warnings,
        )

    if uncertain and count + len(uncertain) >= min_count:
        return base_check(
            requirement, profile, "R5", "À vérifier",
            f"{summary} ; {len(uncertain)} référence(s) à l'année limite "
            f"{boundary_year} ou sans année renseignée : comptage à vérifier.",
            warnings=warnings,
        )

    return base_check(
        requirement, profile, "R5", "Non conforme",
        f"{summary} : nombre de références insuffisant.",
        warnings=warnings,
    )
