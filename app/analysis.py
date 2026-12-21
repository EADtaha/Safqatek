"""End-to-end pure analysis pipeline: verification → rules → omission guard.

Consumes an extraction result, ingested pages, a profile and domain data.
Machine output is never mutated: verified requirements are new copies carrying
``verification_state`` and the recomputed ``structured_params`` (I7).
No system clock: ``today`` is an explicit argument for R1.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from app.rules import (
    Check,
    GlobalAlert,
    check_caution,
    check_deadline_alert,
    evaluate_requirement,
)
from app.verification import (
    OmissionCandidate,
    VerificationResult,
    VerifiedTenderFields,
    find_omission_candidates,
    verify_requirement,
    verify_tender_fields,
)


@dataclass
class AnalyzedRequirement:
    """Verified copy of a requirement, its verification result and rule check."""

    requirement: Any
    verification: VerificationResult
    check: Check


@dataclass
class AnalysisResult:
    """All deterministic outputs for one dossier against one profile."""

    requirements: list[AnalyzedRequirement] = field(default_factory=list)
    tender: VerifiedTenderFields = field(default_factory=VerifiedTenderFields)
    checks: list[Check] = field(default_factory=list)
    caution_check: Check | None = None
    global_alert: GlobalAlert | None = None
    omission_candidates: list[OmissionCandidate] = field(default_factory=list)
    failed_windows: list = field(default_factory=list)


def _missing_documents(rows: list[AnalyzedRequirement]) -> list[str]:
    missing: list[str] = []
    seen: set[str] = set()
    for row in rows:
        if row.check.statut != "Manquant" or "R2" not in row.check.rule_id.split("+"):
            continue
        params = getattr(row.requirement, "structured_params", None) or {}
        doc_type = params.get("required_doc_type")
        if isinstance(doc_type, str) and doc_type.strip():
            key = doc_type.casefold()
            if key not in seen:
                seen.add(key)
                missing.append(doc_type)
    return missing


def analyze_dossier(
    extraction: Any,
    pages: list,
    profile: Any,
    config: Any,
    domain: Any,
    *,
    today: date,
    tender_reference: str = "",
) -> AnalysisResult:
    """Run verification, rules and omission guard for one dossier/profile.

    ``extraction`` needs ``requirements``, ``tender_fields`` and
    ``failed_windows`` attributes (e.g. ``ExtractionResult``). ``domain`` is a
    ``DomainData`` (compatible with ``RuleConfig``).
    """
    verified_tender = verify_tender_fields(extraction.tender_fields, pages)
    deadline = verified_tender.date_limite

    rows: list[AnalyzedRequirement] = []
    for original in extraction.requirements:
        verification = verify_requirement(original, pages, config)
        verified_copy = replace(
            original,
            verification_state=verification.state,
            structured_params=verification.verified_params,
        )
        check = evaluate_requirement(
            verified_copy, profile, deadline, config, domain
        )
        rows.append(AnalyzedRequirement(
            requirement=verified_copy,
            verification=verification,
            check=check,
        ))

    caution_check: Check | None = None
    if verified_tender.caution_provisoire is not None:
        caution_check = check_caution(
            verified_tender.caution_provisoire,
            profile,
            config,
            domain,
            tender_reference,
        )

    missing_docs = _missing_documents(rows)
    alert = check_deadline_alert(today, deadline, missing_docs, domain)
    omissions = find_omission_candidates(
        pages,
        [row.requirement for row in rows],
        list(getattr(domain, "eliminatory_keywords", ()) or ()),
    )

    checks = [row.check for row in rows]
    if caution_check is not None:
        checks.append(caution_check)

    return AnalysisResult(
        requirements=rows,
        tender=verified_tender,
        checks=checks,
        caution_check=caution_check,
        global_alert=alert,
        omission_candidates=omissions,
        failed_windows=list(getattr(extraction, "failed_windows", None) or []),
    )
