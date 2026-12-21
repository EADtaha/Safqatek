"""Data models for the extraction pipeline.

These dataclasses are the currency between windower → orchestrator → merger
→ caller.  They are pure data: no I/O, no LLM, no database.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.ingestion.models import Page


@dataclass
class Window:
    """A contiguous slice of pages from a single source file."""

    pages: list  # list[Page]
    file_id: str
    page_start: int  # 1-based, absolute
    page_end: int    # 1-based, absolute, inclusive
    text: str        # Pages joined with '\n--- Page {num} ---\n' markers


@dataclass
class ExtractedRequirement:
    """A single procurement requirement extracted by the LLM and mapped to its source."""

    categorie: Literal["administratif", "technique", "financier", "qualification", "delai"]
    texte: str
    eliminatoire: bool
    file_id: str
    page: int           # Absolute 1-based page number
    extrait_source: str # Verbatim excerpt returned by the LLM
    confiance: float    # [0.0, 1.0]
    structured_params: dict
    verification_state: Literal[
        "pending", "verified", "ocr_only", "image_only", "failed"
    ] = "pending"


@dataclass
class TenderFields:
    """Tender-level metadata accumulated across all windows."""

    reference: str | None = None
    maitre_ouvrage: str | None = None
    objet: str | None = None
    date_limite: dict | None = None          # {brut, valeur, page, file_id}
    caution_provisoire: dict | None = None   # {brut, montant, forme, page, file_id}
    criteres_attribution: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    """Conflicting field values from different windows.
    Each entry: {field, value_a, window_a, value_b, window_b}
    """


@dataclass
class FailedWindow:
    """Records a window that could not be extracted after all retries."""

    page_start: int
    page_end: int
    file_id: str
    reason: Literal["llm_validation_error", "llm_timeout", "llm_transport_error"]
    detail: str  # Sanitised — never contains API key or profile data


@dataclass
class ExtractionResult:
    """Complete output of the extraction stage for one dossier."""

    requirements: list        # list[ExtractedRequirement]
    tender_fields: TenderFields
    failed_windows: list      # list[FailedWindow]
    windows_total: int
    windows_succeeded: int
