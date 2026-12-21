"""R4 — provisional guarantee (caution provisoire) amount and form (steering §10)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.verification.normalize import normalize_text

from app.rules.helpers import OCR_WARNING, is_decimal_amount
from app.rules.models import CautionProvisoire, Check, RuleConfig


def _caution_usable(caution: CautionProvisoire) -> bool:
    state = caution.verification_state
    if state == "verified":
        return True
    return state == "ocr_only" and bool(caution.ocr_confirmed)


def _caution_check(
    profile: Any,
    caution: CautionProvisoire | None,
    statut: str,
    justification: str,
) -> Check:
    warnings = (
        [OCR_WARNING]
        if caution is not None and caution.verification_state == "ocr_only"
        else []
    )
    return Check(
        rule_id="R4",
        statut=statut,  # type: ignore[arg-type]
        justification=justification,
        gravite="majeur",
        requirement_id=None,
        profile_id=getattr(profile, "id", None),
        warnings=warnings,
    )


def check_caution(
    caution: CautionProvisoire | None,
    profile: Any,
    config: Any,
    rules_config: RuleConfig,
    tender_reference: str = "",
) -> Check:
    """R4: absent → Manquant; amount or form differs → Non conforme."""
    if caution is None:
        return _caution_check(
            profile, None, "À vérifier",
            "Caution provisoire non détectée dans le dossier : "
            "montant et forme non vérifiés.",
        )
    if not _caution_usable(caution):
        labels = {
            "pending": "en attente de vérification",
            "failed": "vérification de l'extrait échouée",
            "image_only": "page image non vérifiée",
            "ocr_only": "OCR non confirmé par un humain",
        }
        return _caution_check(
            profile, caution, "À vérifier",
            f"Caution provisoire non vérifiée "
            f"({labels.get(caution.verification_state, caution.verification_state)}) : "
            "montant et forme non comparables.",
        )

    required_amount = caution.montant
    required_form = caution.forme
    if required_amount is not None and not is_decimal_amount(required_amount):
        return _caution_check(
            profile, caution, "À vérifier",
            f"Montant de caution exigé invalide ({required_amount!r}) : non comparable.",
        )
    if required_form is not None:
        if not isinstance(required_form, str) or not required_form.strip():
            return _caution_check(
                profile, caution, "À vérifier",
                "Forme de caution exigée invalide : non comparable.",
            )
    if required_amount is None and required_form is None:
        return _caution_check(
            profile, caution, "À vérifier",
            "Caution provisoire sans montant ni forme exploitables : à vérifier.",
        )

    ref_label = f"marché « {tender_reference} »" if tender_reference else "marché"
    guarantees = list(profile.guarantees)
    if tender_reference:
        target = normalize_text(tender_reference)
        guarantees = [
            item for item in guarantees
            if normalize_text(getattr(item, "tender_reference", "")) == target
        ]
    if not guarantees:
        required_parts: list[str] = []
        if required_amount is not None:
            required_parts.append(f"montant exigé {required_amount} MAD")
        if required_form is not None:
            required_parts.append(f"forme exigée « {required_form} »")
        return _caution_check(
            profile, caution, "Manquant",
            f"Caution provisoire absente du profil pour le {ref_label} "
            f"({', '.join(required_parts)}).",
        )

    first_issues: list[str] | None = None
    for guarantee in guarantees:
        issues: list[str] = []
        if required_amount is not None:
            amount = getattr(guarantee, "montant", None)
            if not isinstance(amount, Decimal) or not amount.is_finite():
                issues.append(
                    f"montant non renseigné dans le profil (exigé {required_amount} MAD)"
                )
            elif amount != required_amount:
                issues.append(
                    f"montant profil {amount} MAD différent du montant exigé "
                    f"{required_amount} MAD"
                )
        if required_form is not None:
            form = getattr(guarantee, "forme", "")
            if not isinstance(form, str) or normalize_text(form) != normalize_text(required_form):
                issues.append(
                    f"forme profil « {form} » différente de la forme exigée "
                    f"« {required_form} »"
                )
        if not issues:
            details: list[str] = []
            if required_amount is not None:
                details.append(f"montant {required_amount} MAD")
            if required_form is not None:
                details.append(f"forme « {required_form} »")
            return _caution_check(
                profile, caution, "Conforme",
                f"Caution provisoire conforme pour le {ref_label} "
                f"({', '.join(details)}).",
            )
        if first_issues is None:
            first_issues = issues

    return _caution_check(
        profile, caution, "Non conforme",
        f"Caution provisoire non conforme pour le {ref_label} : "
        f"{' ; '.join(first_issues or [])}.",
    )
