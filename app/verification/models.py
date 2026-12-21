"""Data models for the verification stage.

Pure dataclasses: no I/O, no LLM, no database (steering §9, dependency direction).
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
