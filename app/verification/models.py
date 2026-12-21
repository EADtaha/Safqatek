"""Data models for the verification stage.

Pure dataclasses: no I/O, no LLM, no database (steering §9, dependency direction).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

VerificationState = Literal["verified", "ocr_only", "image_only", "failed"]


@dataclass
class ExcerptCheck:
    """Result of checking one verbatim excerpt against its cited source page."""

    state: VerificationState
    reasons: list[str] = field(default_factory=list)
    used_next_page: bool = False


@dataclass
class ParamCheck:
    """Result of verifying one structured parameter against the verified excerpt."""

    name: str
    ok: bool
    value: Any = None
    reason: str | None = None


@dataclass
class VerificationResult:
    """Verification outcome for one extracted requirement."""

    state: VerificationState
    verified_params: dict
    param_checks: list[ParamCheck]
    reasons: list[str]
    used_next_page: bool = False


@dataclass
class OmissionCandidate:
    """A page passage containing a configured eliminatory keyword with no matching
    requirement. Displayed as « Passage à contrôler » (steering §9)."""

    file_id: str
    page: int
    keyword: str


@dataclass
class VerifiedDateLimite:
    """Verified tender deadline. Field names match ``rules.DateLimite`` so the
    rules engine can consume it directly (duck typing, no import cycle)."""

    valeur: date | None
    verification_state: VerificationState
    brut: str | None = None
    page: int | None = None
    file_id: str | None = None
    reasons: list[str] = field(default_factory=list)
    used_next_page: bool = False
    ocr_confirmed: bool = False


@dataclass
class VerifiedCaution:
    """Verified provisional guarantee. Field names match ``rules.CautionProvisoire``."""

    montant: Decimal | None
    forme: str | None
    verification_state: VerificationState
    brut: str | None = None
    page: int | None = None
    file_id: str | None = None
    reasons: list[str] = field(default_factory=list)
    used_next_page: bool = False
    ocr_confirmed: bool = False


@dataclass
class VerifiedTenderFields:
    """Verified tender-level date and provisional guarantee (may be absent)."""

    date_limite: VerifiedDateLimite | None = None
    caution_provisoire: VerifiedCaution | None = None
