"""R7 — guard rule, always runs first (steering §10).

Returns a ``À vérifier`` Check when the requirement is not recognised,
unverified, below the confidence threshold, references an unknown document
type, or carries no usable structured parameter. Returns ``None`` when the
requirement can be evaluated by a specific rule.
"""

from __future__ import annotations

from typing import Any

from app.verification.normalize import normalize_text

from app.rules.helpers import (
    USABLE_STATES,
    base_check,
    doc_type_from_params,
    ocr_warnings,
    requirement_params,
)
from app.rules.models import Check, RuleConfig

ALLOWED_CATEGORIES = (
    "administratif",
    "technique",
    "financier",
    "qualification",
    "delai",
)


def _has_usable_family(params: dict) -> bool:
    if doc_type_from_params(params) is not None:
        return True
    if params.get("required_qualification") is not None:
        return True
    return any(
        params.get(name) is not None
        for name in ("min_count", "min_amount_mad", "max_age_years")
    )


def check_r7_guard(
    requirement: Any,
    profile: Any,
    config: Any,
    rules_config: RuleConfig,
) -> Check | None:
    """Return an ``À vérifier`` Check if the R7 guard triggers, else ``None``."""
    warnings = ocr_warnings(requirement)
    categorie = getattr(requirement, "categorie", None)
    if categorie not in ALLOWED_CATEGORIES:
        return base_check(
            requirement, profile, "R7", "À vérifier",
            f"Catégorie inconnue « {categorie} » : exigence non reconnue.",
            warnings=warnings,
        )

    state = getattr(requirement, "verification_state", "pending")
    if state not in USABLE_STATES:
        labels = {
            "pending": "en attente de vérification",
            "failed": "vérification de l'extrait échouée",
            "image_only": "page image non vérifiée",
        }
        return base_check(
            requirement, profile, "R7", "À vérifier",
            f"Extrait non vérifié ({labels.get(state, state)}) : aucun statut de conformité calculé.",
            warnings=warnings,
        )

    confidence = getattr(requirement, "confiance", None)
    threshold = getattr(config, "MIN_CONFIDENCE", None)
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not isinstance(threshold, (int, float))
        or confidence < threshold
    ):
        return base_check(
            requirement, profile, "R7", "À vérifier",
            f"Confiance {confidence} inférieure au seuil minimal {threshold} : à vérifier.",
            warnings=warnings,
        )

    params = requirement_params(requirement)
    raw_doc_type = params.get("required_doc_type")
    if raw_doc_type is not None and not isinstance(raw_doc_type, str):
        return base_check(
            requirement, profile, "R7", "À vérifier",
            f"Type de pièce invalide « {raw_doc_type!r} » : à vérifier.",
            warnings=warnings,
        )
    doc_type = doc_type_from_params(params)
    if doc_type is not None:
        known = {
            normalize_text(item)
            for item in (rules_config.known_doc_types or ())
            if isinstance(item, str) and item.strip()
        }
        if not known or normalize_text(doc_type) not in known:
            if not known:
                reason = "liste des types de pièces non configurée"
            else:
                reason = f"type de pièce non reconnu « {doc_type} »"
            return base_check(
                requirement, profile, "R7", "À vérifier",
                f"Exigence non reconnue ({reason}) : à vérifier.",
                warnings=warnings,
            )

    if not _has_usable_family(params):
        return base_check(
            requirement, profile, "R7", "À vérifier",
            "Aucun paramètre structuré exploitable : exigence non reconnue.",
            warnings=warnings,
        )
    return None
