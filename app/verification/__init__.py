"""Verification package — public API (steering §9).

Pure, deterministic module: imports nothing from ``app.llm``, ``app.db``,
``app.api`` or ``app.ui``.
"""

from app.verification.excerpt import verify_excerpt
from app.verification.models import (
    ExcerptCheck,
    OmissionCandidate,
    ParamCheck,
    VerificationResult,
    VerificationState,
    VerifiedCaution,
    VerifiedDateLimite,
    VerifiedTenderFields,
)
from app.verification.normalize import (
    contains_exact_phrase,
    extract_dates,
    extract_numbers,
    normalize_exact,
    normalize_text,
)
from app.verification.omission import find_omission_candidates
from app.verification.params import (
    verify_params,
    verify_requirement,
    verify_requirements,
)
from app.verification.parsing import (
    parse_amount_mad,
    parse_count_int,
    parse_french_date,
    parse_number_literal,
)
from app.verification.tender import (
    verify_caution_provisoire,
    verify_date_limite,
    verify_tender_fields,
)

__all__ = [
    "ExcerptCheck",
    "OmissionCandidate",
    "ParamCheck",
    "VerificationResult",
    "VerificationState",
    "VerifiedCaution",
    "VerifiedDateLimite",
    "VerifiedTenderFields",
    "contains_exact_phrase",
    "extract_dates",
    "extract_numbers",
    "find_omission_candidates",
    "normalize_exact",
    "normalize_text",
    "parse_amount_mad",
    "parse_count_int",
    "parse_french_date",
    "parse_number_literal",
    "verify_caution_provisoire",
    "verify_date_limite",
    "verify_excerpt",
    "verify_params",
    "verify_requirement",
    "verify_requirements",
    "verify_tender_fields",
]
