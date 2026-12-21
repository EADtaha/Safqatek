"""Human review and append-only correction log (steering §11, invariant I7).

Machine checks are never mutated. Every human action (confirm, reject, correct a
check field or a structured parameter) is recorded as an immutable
:class:`Correction`. The effective check is recomputed by replaying the log;
correcting a parameter reruns the deterministic rule with the corrected value.
Timestamps are explicit arguments (no system clock).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.rules import Check, ReviewState, evaluate_requirement

_STATUTS = frozenset({"Conforme", "Non conforme", "Manquant", "Expiré", "À vérifier"})
_GRAVITES = frozenset({"éliminatoire", "majeur", "mineur"})
_CHECK_FIELDS = frozenset({"statut", "justification", "gravite"})
_PARAM_NAMES = frozenset({
    "min_amount_mad",
    "min_count",
    "max_age_years",
    "required_doc_type",
    "required_qualification",
    "similarity_required",
})
_PARAM_PREFIX = "structured_params."


class ReviewError(ValueError):
    """Invalid review action or correction."""


@dataclass(frozen=True)
class Correction:
    """Append-only human review record (steering §6, §11)."""

    check_id: str
    field: str
    ancienne_valeur: Any
    nouvelle_valeur: Any
    horodatage: datetime
    id: str | None = None


@dataclass(frozen=True)
class EffectiveCheck:
    """Machine check overlaid with its correction log (never mutating it)."""

    machine_check: Check
    review_state: ReviewState
    rule_id: str
    statut: str
    justification: str
    gravite: str
    warnings: tuple[str, ...] = ()
    corrections: tuple[Correction, ...] = ()


def _validate_timestamp(value: Any) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ReviewError("Horodatage invalide : datetime avec fuseau horaire requis.")


def _validate_check_id(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReviewError("Identifiant de contrôle invalide.")
    return value.strip()


def _normalize_amount(value: Any) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise ReviewError("Montant invalide : Decimal ou entier attendu (jamais float).")
    if isinstance(value, int):
        converted = Decimal(value)
    elif isinstance(value, Decimal):
        converted = value
    else:
        raise ReviewError("Montant invalide : Decimal ou entier attendu.")
    if not converted.is_finite() or converted < 0:
        raise ReviewError("Montant invalide : valeur finie positive requise.")
    return converted


def _normalize_param_value(name: str, value: Any) -> Any:
    """Validate and canonicalize a corrected structured parameter value."""
    if name == "required_doc_type":
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ReviewError("Type de pièce invalide : chaîne non vide ou null.")
        return value.strip()

    if name == "similarity_required":
        if not isinstance(value, bool):
            raise ReviewError("similarity_required doit être un booléen.")
        return value

    if name == "required_qualification":
        if value is None:
            return None
        if not isinstance(value, dict):
            raise ReviewError("Qualification invalide : objet {secteur, classe} attendu.")
        secteur = value.get("secteur")
        classe = value.get("classe")
        if (
            not isinstance(secteur, str) or not secteur.strip()
            or not isinstance(classe, str) or not classe.strip()
        ):
            raise ReviewError("Qualification invalide : secteur et classe requis.")
        result = copy.deepcopy(value)
        result["secteur"] = secteur.strip()
        result["classe"] = classe.strip()
        return result

    if name == "min_amount_mad":
        inner = value.get("valeur") if isinstance(value, dict) else value
        if inner is None:
            if isinstance(value, dict):
                raise ReviewError("Montant invalide : valeur requise.")
            return None
        amount = _normalize_amount(inner)
        brut = value.get("brut") if isinstance(value, dict) else None
        if isinstance(value, dict) and brut is not None:
            if not isinstance(brut, str):
                raise ReviewError("Montant invalide : brut textuel attendu.")
            return {"brut": brut, "valeur": amount}
        return {"brut": None, "valeur": amount}

    # min_count / max_age_years
    inner = value.get("valeur") if isinstance(value, dict) else value
    if inner is None:
        if isinstance(value, dict):
            raise ReviewError(f"Paramètre {name} invalide : valeur requise.")
        return None
    if isinstance(inner, bool) or not isinstance(inner, int) or inner < 0:
        raise ReviewError(f"Paramètre {name} invalide : entier positif ou nul requis.")
    brut = value.get("brut") if isinstance(value, dict) else None
    if isinstance(value, dict) and brut is not None:
        if not isinstance(brut, str):
            raise ReviewError(f"Paramètre {name} invalide : brut textuel attendu.")
        return {"brut": brut, "valeur": inner}
    return {"brut": None, "valeur": inner}


def _validate_field_value(field: str, value: Any) -> Any:
    if field == "review_state":
        if value not in ("confirmed", "rejected"):
            raise ReviewError("État de revue invalide.")
        return value
    if field == "statut":
        if value not in _STATUTS:
            raise ReviewError("Statut invalide.")
        return value
    if field == "gravite":
        if value not in _GRAVITES:
            raise ReviewError("Gravité invalide.")
        return value
    if field == "justification":
        if not isinstance(value, str) or not value.strip():
            raise ReviewError("Justification invalide : texte non vide requis.")
        return value.strip()
    if field.startswith(_PARAM_PREFIX):
        name = field[len(_PARAM_PREFIX):]
        if name not in _PARAM_NAMES:
            raise ReviewError(f"Paramètre inconnu : {name}.")
        return _normalize_param_value(name, value)
    raise ReviewError(f"Champ de correction inconnu : {field}.")


def _copy_correction(correction: Correction) -> Correction:
    """Defensive copy so callers cannot mutate values stored in the log."""
    return Correction(
        check_id=correction.check_id,
        field=correction.field,
        ancienne_valeur=copy.deepcopy(correction.ancienne_valeur),
        nouvelle_valeur=copy.deepcopy(correction.nouvelle_valeur),
        horodatage=correction.horodatage,
        id=correction.id,
    )


class CorrectionLog:
    """Append-only in-memory log of human corrections."""

    def __init__(self) -> None:
        self._entries: list[Correction] = []

    @property
    def entries(self) -> tuple[Correction, ...]:
        return tuple(_copy_correction(entry) for entry in self._entries)

    def append(self, correction: Correction) -> Correction:
        _validate_check_id(correction.check_id)
        if not isinstance(correction.field, str) or not correction.field.strip():
            raise ReviewError("Champ de correction invalide.")
        _validate_timestamp(correction.horodatage)
        if correction.id is not None:
            if not isinstance(correction.id, str) or not correction.id.strip():
                raise ReviewError("Identifiant de correction invalide.")
            if any(entry.id == correction.id for entry in self._entries):
                raise ReviewError("Identifiant de correction déjà utilisé.")
        # Rejected lines stay rejected: nothing may be appended after a rejection.
        if any(
            entry.check_id == correction.check_id
            and entry.field == "review_state"
            and entry.nouvelle_valeur == "rejected"
            for entry in self._entries
        ):
            raise ReviewError("Ce contrôle a été rejeté : aucune modification ultérieure.")

        validated_new = _validate_field_value(correction.field, correction.nouvelle_valeur)
        if _values_equal(correction.ancienne_valeur, validated_new):
            raise ReviewError("Aucun changement : la valeur est identique.")

        stored = Correction(
            check_id=correction.check_id.strip(),
            field=correction.field,
            ancienne_valeur=copy.deepcopy(correction.ancienne_valeur),
            nouvelle_valeur=copy.deepcopy(validated_new),
            horodatage=correction.horodatage,
            id=correction.id,
        )
        self._entries.append(stored)
        return _copy_correction(stored)

    def _raw_for_check(self, check_id: str) -> tuple[Correction, ...]:
        return tuple(entry for entry in self._entries if entry.check_id == check_id)

    def for_check(self, check_id: str) -> tuple[Correction, ...]:
        return tuple(_copy_correction(entry) for entry in self._raw_for_check(check_id))

    def current_review_state(self, check_id: str) -> ReviewState:
        state: ReviewState = "unreviewed"
        for entry in self._raw_for_check(check_id):
            if entry.field == "review_state":
                state = entry.nouvelle_valeur
            else:
                state = "corrected"
        return state


def _values_equal(left: Any, right: Any) -> bool:
    if type(left) is not type(right):
        # Decimal(1500000) vs Decimal(1500000.0) compare equal; int vs Decimal do not
        # silently collapse for review purposes.
        if isinstance(left, (int, Decimal)) and isinstance(right, (int, Decimal)):
            if isinstance(left, bool) or isinstance(right, bool):
                return False
            return Decimal(left) == Decimal(right)
        return False
    return left == right


def _require_unreviewed(log: CorrectionLog, check: Check) -> str:
    check_id = _validate_check_id(getattr(check, "id", None))
    state = log.current_review_state(check_id)
    if state != "unreviewed":
        raise ReviewError(f"Contrôle déjà revu ({state}) : aucune action supplémentaire.")
    return check_id


def confirm_check(
    log: CorrectionLog,
    check: Check,
    *,
    horodatage: datetime,
    correction_id: str | None = None,
) -> Correction:
    """Confirm a machine line as-is; the machine check is not modified."""
    check_id = _require_unreviewed(log, check)
    return log.append(Correction(
        check_id=check_id,
        field="review_state",
        ancienne_valeur="unreviewed",
        nouvelle_valeur="confirmed",
        horodatage=horodatage,
        id=correction_id,
    ))


def reject_check(
    log: CorrectionLog,
    check: Check,
    *,
    horodatage: datetime,
    correction_id: str | None = None,
) -> Correction:
    """Reject a machine line; it stays visible in the log."""
    check_id = _require_unreviewed(log, check)
    return log.append(Correction(
        check_id=check_id,
        field="review_state",
        ancienne_valeur="unreviewed",
        nouvelle_valeur="rejected",
        horodatage=horodatage,
        id=correction_id,
    ))


def correct_check_field(
    log: CorrectionLog,
    check: Check,
    field: str,
    value: Any,
    *,
    horodatage: datetime,
    correction_id: str | None = None,
) -> Correction:
    """Correct ``statut``, ``justification`` or ``gravite`` of a check."""
    if field not in _CHECK_FIELDS:
        raise ReviewError(
            "Champ non corrigeable ici : utiliser correct_parameter ou confirm/reject."
        )
    check_id = _require_unreviewed(log, check)
    return log.append(Correction(
        check_id=check_id,
        field=field,
        ancienne_valeur=getattr(check, field),
        nouvelle_valeur=value,
        horodatage=horodatage,
        id=correction_id,
    ))


def correct_parameter(
    log: CorrectionLog,
    check: Check,
    requirement: Any,
    name: str,
    value: Any,
    *,
    horodatage: datetime,
    correction_id: str | None = None,
) -> Correction:
    """Correct a verified requirement parameter; replaying the log reruns its rule."""
    if name not in _PARAM_NAMES:
        raise ReviewError(f"Paramètre inconnu : {name}.")
    check_id = _require_unreviewed(log, check)
    params = getattr(requirement, "structured_params", None)
    if not isinstance(params, dict):
        params = {}
    old_value = copy.deepcopy(params.get(name))
    return log.append(Correction(
        check_id=check_id,
        field=f"{_PARAM_PREFIX}{name}",
        ancienne_valeur=old_value,
        nouvelle_valeur=value,
        horodatage=horodatage,
        id=correction_id,
    ))


def replay_check(
    log: CorrectionLog,
    check: Check,
    requirement: Any,
    profile: Any,
    date_limite: Any,
    config: Any,
    domain: Any,
) -> EffectiveCheck:
    """Overlay the correction log on a machine check without mutating it.

    Applying a ``structured_params.<name>`` correction updates a copy of the
    requirement (its verification state is preserved) and reruns the rule with
    the supplied profile, deadline, config and domain.
    """
    check_id = _validate_check_id(getattr(check, "id", None))
    corrections = log.for_check(check_id)
    state: ReviewState = "unreviewed"
    rule_id = check.rule_id
    statut = check.statut
    justification = check.justification
    gravite = check.gravite
    warnings = tuple(check.warnings)

    for correction in corrections:
        field = correction.field
        if field == "review_state":
            state = correction.nouvelle_valeur
        elif field in _CHECK_FIELDS:
            if field == "statut":
                statut = correction.nouvelle_valeur
            elif field == "justification":
                justification = correction.nouvelle_valeur
            else:
                gravite = correction.nouvelle_valeur
            state = "corrected"
        elif field.startswith(_PARAM_PREFIX):
            name = field[len(_PARAM_PREFIX):]
            params = getattr(requirement, "structured_params", None)
            working_params = copy.deepcopy(params) if isinstance(params, dict) else {}
            working_params[name] = copy.deepcopy(correction.nouvelle_valeur)
            try:
                working_requirement = replace(requirement, structured_params=working_params)
                rerun = evaluate_requirement(
                    working_requirement, profile, date_limite, config, domain
                )
            except (AttributeError, TypeError) as exc:
                raise ReviewError(
                    "Impossible de rejouer la règle après correction du paramètre."
                ) from exc
            rule_id = rerun.rule_id
            statut = rerun.statut
            justification = rerun.justification
            gravite = rerun.gravite
            warnings = tuple(rerun.warnings)
            state = "corrected"
        else:  # pragma: no cover - log validation prevents this
            raise ReviewError(f"Champ de correction inconnu : {field}.")

    return EffectiveCheck(
        machine_check=check,
        review_state=state,
        rule_id=rule_id,
        statut=statut,
        justification=justification,
        gravite=gravite,
        warnings=warnings,
        corrections=corrections,
    )
