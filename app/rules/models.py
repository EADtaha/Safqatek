"""Pure data models for the deterministic rules engine (steering §6, §10).

No I/O, no LLM, no system clock. ``rules/`` imports nothing from ``llm/``,
``db/``, ``api/`` or ``ui/``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal, Mapping, Sequence

Statut = Literal["Conforme", "Non conforme", "Manquant", "Expiré", "À vérifier"]
Gravite = Literal["éliminatoire", "majeur", "mineur"]
ReviewState = Literal["unreviewed", "confirmed", "corrected", "rejected"]
VerificationState = Literal[
    "pending", "verified", "ocr_only", "image_only", "failed"
]


@dataclass
class Document:
    type: str
    date_expiration: date | None = None


@dataclass
class Reference:
    objet: str = ""
    montant: Decimal | None = None
    annee: int = 0
    client: str = ""


@dataclass
class Qualification:
    secteur: str
    classe: str


@dataclass
class Guarantee:
    tender_reference: str = ""
    montant: Decimal | None = None
    forme: str = ""


@dataclass
class Profile:
    """Pure profile view used by the rules (no I/O, no DB coupling)."""

    id: str | None = None
    documents: list[Document] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)
    qualifications: list[Qualification] = field(default_factory=list)
    guarantees: list[Guarantee] = field(default_factory=list)


@dataclass(frozen=True)
class Requirement:
    """Pure requirement view consumed by the rules.

    ``structured_params`` must hold the *verified* parameters produced by
    ``app.verification`` (never raw LLM values). Callers may also pass an
    ``ExtractedRequirement`` with the same attributes.
    """

    categorie: str
    texte: str
    eliminatoire: bool
    confiance: float
    verification_state: VerificationState = "pending"
    structured_params: dict = field(default_factory=dict)
    id: str | None = None
    ocr_confirmed: bool = False


@dataclass(frozen=True)
class DateLimite:
    """Tender deadline plus its verification state.

    A plain ``datetime.date`` passed to the rules is treated as verified;
    ``None`` or a non-verified ``DateLimite`` means the deadline cannot be
    compared (steering §10 R3).
    """

    valeur: date | None = None
    verification_state: VerificationState = "pending"
    brut: str | None = None
    ocr_confirmed: bool = False


@dataclass(frozen=True)
class CautionProvisoire:
    """Provisional guarantee required by the tender (tender-level fields)."""

    montant: Decimal | None = None
    forme: str | None = None
    verification_state: VerificationState = "pending"
    ocr_confirmed: bool = False


@dataclass(frozen=True)
class RuleConfig:
    """Verified domain data loaded from config (never guessed).

    ``qualification_order`` maps a sector to its classes ordered from lowest
    to highest. ``days_needed`` maps a document type to the estimated number
    of days required to obtain it. Empty values lead to ``À vérifier`` /
    "délai non estimable".
    """

    known_doc_types: frozenset[str] = frozenset()
    days_needed: Mapping[str, int] = field(default_factory=dict)
    qualification_order: Mapping[str, Sequence[str]] = field(default_factory=dict)


@dataclass
class Check:
    rule_id: str
    statut: Statut
    justification: str
    gravite: Gravite
    id: str | None = None
    requirement_id: str | None = None
    profile_id: str | None = None
    review_state: ReviewState = "unreviewed"
    warnings: list[str] = field(default_factory=list)


@dataclass
class GlobalAlert:
    """R1 global alert — never a Check (steering §10)."""

    triggered: bool
    message: str
    days_left: int | None = None
    days_needed: int | None = None
    missing_documents: list[str] = field(default_factory=list)
    unestimated_documents: list[str] = field(default_factory=list)
    rule_id: str = "R1"
