"""R6 — qualification / classification level comparison (steering §10)."""

from __future__ import annotations

from typing import Any

from app.verification.normalize import normalize_text

from app.rules.helpers import (
    base_check,
    is_ocr_unconfirmed,
    ocr_warnings,
    requirement_params,
)
from app.rules.models import Check, RuleConfig


def _norm(value: Any) -> str:
    return normalize_text(value) if isinstance(value, str) else ""


def check_qualification(
    requirement: Any,
    profile: Any,
    date_limite: Any,
    config: Any,
    rules_config: RuleConfig,
) -> Check:
    """R6: absent or below → Non conforme; ordering not configured → À vérifier."""
    params = requirement_params(requirement)
    warnings = ocr_warnings(requirement)

    if is_ocr_unconfirmed(requirement):
        return base_check(
            requirement, profile, "R6", "À vérifier",
            "Extrait OCR non confirmé : la classe de qualification ne peut pas "
            "être comparée.",
            warnings=warnings,
        )

    qualification = params.get("required_qualification")
    if not isinstance(qualification, dict):
        return base_check(
            requirement, profile, "R6", "À vérifier",
            "Qualification exigée absente ou invalide dans les paramètres vérifiés.",
            warnings=warnings,
        )
    secteur = qualification.get("secteur")
    classe = qualification.get("classe")
    if (
        not isinstance(secteur, str) or not secteur.strip()
        or not isinstance(classe, str) or not classe.strip()
    ):
        return base_check(
            requirement, profile, "R6", "À vérifier",
            "Secteur ou classe de qualification manquant : comparaison impossible.",
            warnings=warnings,
        )

    order_map = dict(rules_config.qualification_order or {})
    target_sector = _norm(secteur)
    sector_key = next(
        (key for key in order_map if _norm(key) == target_sector),
        None,
    )
    if sector_key is None:
        return base_check(
            requirement, profile, "R6", "À vérifier",
            f"Ordre des classes non configuré pour le secteur « {secteur} » : "
            "comparaison impossible.",
            warnings=warnings,
        )

    raw_order = order_map.get(sector_key)
    order = [_norm(item) for item in (raw_order or ())]
    if not order or any(not item for item in order) or len(set(order)) != len(order):
        return base_check(
            requirement, profile, "R6", "À vérifier",
            f"Ordre des classes invalide ou non configuré pour le secteur "
            f"« {secteur} » : comparaison impossible.",
            warnings=warnings,
        )

    required_class = _norm(classe)
    if required_class not in order:
        return base_check(
            requirement, profile, "R6", "À vérifier",
            f"Classe exigée « {classe} » absente de l'ordre configuré pour le "
            f"secteur « {secteur} » : comparaison impossible.",
            warnings=warnings,
        )
    required_index = order.index(required_class)

    matches = [
        item for item in profile.qualifications
        if _norm(getattr(item, "secteur", "")) == target_sector
    ]
    if not matches:
        return base_check(
            requirement, profile, "R6", "Non conforme",
            f"Qualification absente du profil pour le secteur « {secteur} » "
            f"(classe exigée « {classe} »).",
            warnings=warnings,
        )

    comparable: list[tuple[int, str]] = []
    unknown_classes: list[str] = []
    for item in matches:
        item_classe = getattr(item, "classe", "")
        normalized = _norm(item_classe)
        if normalized in order:
            comparable.append((order.index(normalized), str(item_classe)))
        else:
            unknown_classes.append(str(item_classe))

    if comparable:
        best_index, best_class = max(comparable, key=lambda pair: pair[0])
        if best_index >= required_index:
            return base_check(
                requirement, profile, "R6", "Conforme",
                f"Qualification « {best_class} » conforme ou supérieure à la "
                f"classe exigée « {classe} » pour le secteur « {secteur} ».",
                warnings=warnings,
            )

    if unknown_classes:
        return base_check(
            requirement, profile, "R6", "À vérifier",
            f"Classe(s) du profil non reconnue(s) pour le secteur « {secteur} » : "
            f"{', '.join(unknown_classes)} (classe exigée « {classe} »).",
            warnings=warnings,
        )

    _, best_class = max(comparable, key=lambda pair: pair[0])
    return base_check(
        requirement, profile, "R6", "Non conforme",
        f"Qualification du profil « {best_class} » inférieure à la classe exigée "
        f"« {classe} » pour le secteur « {secteur} ».",
        warnings=warnings,
    )
