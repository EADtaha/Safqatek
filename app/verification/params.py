"""Structured parameter verification (steering §9, spec §8 control rule).

For every numeric parameter the code:
1. requires a non-empty ``brut`` found exactly (after normalization) in the
   verified excerpt;
2. parses ``brut`` itself (ignoring the LLM ``valeur``);
3. ignores the parameter and fails the requirement when invalid or ambiguous.
"""

from __future__ import annotations

from app.verification.models import ParamCheck, VerificationResult
from app.verification.normalize import contains_exact_phrase, normalize_exact
from app.verification.parsing import parse_amount_mad, parse_count_int

_NUMERIC_PARAMS = ("min_amount_mad", "min_count", "max_age_years")


def _base_params(raw: dict) -> dict:
    return {
        "min_amount_mad": None,
        "min_count": None,
        "max_age_years": None,
        "required_doc_type": raw.get("required_doc_type"),
        "required_qualification": None,
        "similarity_required": bool(raw.get("similarity_required", False)),
    }


def verify_params(
    structured_params: dict,
    excerpt: str,
    excerpt_state: str,
) -> tuple[dict, list[ParamCheck]]:
    """Return sanitized params (recomputed values) and per-parameter checks."""
    raw = structured_params or {}
    cleaned = _base_params(raw)
    checks: list[ParamCheck] = []

    if excerpt_state not in ("verified", "ocr_only"):
        return cleaned, checks

    norm_excerpt = normalize_exact(excerpt)

    def brut_present(brut: object) -> bool:
        if not isinstance(brut, str) or not brut.strip():
            return False
        return contains_exact_phrase(norm_excerpt, normalize_exact(brut))

    for name in _NUMERIC_PARAMS:
        param = raw.get(name)
        if param is None:
            continue
        if not isinstance(param, dict):
            checks.append(ParamCheck(name, False, None, "invalid_param_shape"))
            continue
        brut = param.get("brut")
        if not brut_present(brut):
            checks.append(ParamCheck(name, False, None, "brut_not_in_excerpt"))
            continue
        value = parse_amount_mad(brut) if name == "min_amount_mad" else parse_count_int(brut)
        if value is None:
            checks.append(ParamCheck(name, False, None, "unparseable_or_ambiguous"))
            continue
        cleaned[name] = {"brut": brut, "valeur": value}
        checks.append(ParamCheck(name, True, value, None))

    qualification = raw.get("required_qualification")
    if qualification is not None:
        if not isinstance(qualification, dict):
            checks.append(ParamCheck(
                "required_qualification", False, None, "invalid_param_shape"
            ))
        elif not brut_present(qualification.get("brut")):
            checks.append(ParamCheck(
                "required_qualification", False, None, "brut_not_in_excerpt"
            ))
        else:
            cleaned["required_qualification"] = dict(qualification)
            checks.append(ParamCheck(
                "required_qualification", True,
                cleaned["required_qualification"], None,
            ))

    return cleaned, checks


def verify_requirement(requirement, pages: list, config) -> VerificationResult:
    """Verify one ``ExtractedRequirement`` against the ingested pages."""
    from app.verification.excerpt import verify_excerpt

    excerpt_check = verify_excerpt(
        requirement.extrait_source,
        requirement.file_id,
        requirement.page,
        pages,
        config,
    )
    cleaned, checks = verify_params(
        requirement.structured_params or {},
        requirement.extrait_source,
        excerpt_check.state,
    )
    reasons = list(excerpt_check.reasons)
    state = excerpt_check.state
    if excerpt_check.state in ("verified", "ocr_only"):
        failed = [c for c in checks if not c.ok]
        if failed:
            state = "failed"
            for check in failed:
                reasons.append(f"param_{check.name}:{check.reason}")
    return VerificationResult(
        state=state,
        verified_params=cleaned,
        param_checks=checks,
        reasons=reasons,
        used_next_page=excerpt_check.used_next_page,
    )


def verify_requirements(requirements: list, pages: list, config) -> list[VerificationResult]:
    """Verify every requirement, preserving input order."""
    return [verify_requirement(req, pages, config) for req in requirements]
