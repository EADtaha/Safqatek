"""Rules dispatcher: R7 guard first, then rule selection and combination."""

from __future__ import annotations

from typing import Any

from app.rules.documents import check_document
from app.rules.guard import check_r7_guard
from app.rules.helpers import (
    FAIL_STATUSES,
    base_check,
    doc_type_from_params,
    merge_warnings,
    requirement_params,
)
from app.rules.models import Check, RuleConfig
from app.rules.qualification import check_qualification
from app.rules.references import check_references

_REFERENCE_PARAMS = ("min_count", "min_amount_mad", "max_age_years")


def _combine_checks(
    requirement: Any,
    profile: Any,
    conditions: list[Check],
) -> Check:
    rule_ids: list[str] = []
    for condition in conditions:
        if condition.rule_id not in rule_ids:
            rule_ids.append(condition.rule_id)
    rule_id = "+".join(rule_ids)
    justification = " | ".join(condition.justification for condition in conditions)
    warnings = merge_warnings(*(condition.warnings for condition in conditions))

    fails = [c for c in conditions if c.statut in FAIL_STATUSES]
    if fails:
        statut = fails[0].statut
    elif any(c.statut == "À vérifier" for c in conditions):
        statut = "À vérifier"
    else:
        statut = "Conforme"

    return base_check(
        requirement,
        profile,
        rule_id,
        statut,
        justification,
        warnings=warnings,
    )


def evaluate_requirement(
    requirement: Any,
    profile: Any,
    date_limite: Any,
    config: Any,
    rules_config: RuleConfig,
) -> Check:
    """Run R7 first, then every applicable rule; combine several conditions."""
    guard = check_r7_guard(requirement, profile, config, rules_config)
    if guard is not None:
        return guard

    params = requirement_params(requirement)
    conditions: list[Check] = []

    if doc_type_from_params(params) is not None:
        conditions.append(
            check_document(requirement, profile, date_limite, config, rules_config)
        )
    if params.get("required_qualification") is not None:
        conditions.append(
            check_qualification(
                requirement, profile, date_limite, config, rules_config
            )
        )
    if any(params.get(name) is not None for name in _REFERENCE_PARAMS):
        conditions.append(
            check_references(requirement, profile, date_limite, config, rules_config)
        )

    if not conditions:
        return base_check(
            requirement, profile, "R7", "À vérifier",
            "Aucun paramètre structuré exploitable : exigence non reconnue.",
        )
    if len(conditions) == 1:
        return conditions[0]
    return _combine_checks(requirement, profile, conditions)


def evaluate_requirements(
    requirements: list,
    profile: Any,
    date_limite: Any,
    config: Any,
    rules_config: RuleConfig,
) -> list[Check]:
    """Evaluate every requirement, preserving input order."""
    return [
        evaluate_requirement(requirement, profile, date_limite, config, rules_config)
        for requirement in requirements
    ]
