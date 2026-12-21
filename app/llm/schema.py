"""Pydantic output models for LLM responses.

Every model uses ``extra="forbid"`` so that unexpected fields from the LLM
cause a validation error rather than silent acceptance.  All string fields
have explicit max lengths to bound memory and prevent injection via
oversized responses.

These models are the *only* gateway through which LLM output enters the rest
of the system.  Code outside ``app/llm/`` never touches raw LLM JSON.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


# ── Shared leaf types ──────────────────────────────────────────────────────────

class BrutValeur(BaseModel):
    """A monetary or decimal value paired with the verbatim source string."""
    model_config = ConfigDict(extra="forbid")

    brut: Annotated[str, Field(max_length=200)] = ""
    """Verbatim text as it appears in the tender."""

    valeur: float = 0.0
    """Parsed numeric value.  Code re-parses ``brut`` and ignores this field."""


class BrutValeurInt(BaseModel):
    """An integer value paired with the verbatim source string."""
    model_config = ConfigDict(extra="forbid")

    brut: Annotated[str, Field(max_length=200)] = ""
    valeur: int = 0


class RequiredQualification(BaseModel):
    """Qualification requirement extracted from the tender."""
    model_config = ConfigDict(extra="forbid")

    brut: Annotated[str, Field(max_length=200)] = ""
    secteur: Annotated[str, Field(max_length=200)] = ""
    classe: Annotated[str, Field(max_length=50)] = ""


# ── Structured parameters ──────────────────────────────────────────────────────

class StructuredParams(BaseModel):
    """Machine-readable parameters extracted from a single requirement."""
    model_config = ConfigDict(extra="forbid")

    min_amount_mad: BrutValeur | None = None
    min_count: BrutValeurInt | None = None
    max_age_years: BrutValeurInt | None = None
    required_doc_type: Annotated[str, Field(max_length=200)] | None = None
    required_qualification: RequiredQualification | None = None
    similarity_required: bool = False


# ── Source provenance ──────────────────────────────────────────────────────────

class LLMSource(BaseModel):
    """Page number and verbatim excerpt for a requirement."""
    model_config = ConfigDict(extra="forbid")

    page: int
    """Absolute 1-based page number within the dossier."""

    extrait: Annotated[str, Field(max_length=500)] = ""
    """Verbatim excerpt from the tender text (never paraphrased)."""


# ── Per-requirement model ─────────────────────────────────────────────────────

class LLMRequirement(BaseModel):
    """A single procurement requirement as returned by the LLM."""
    model_config = ConfigDict(extra="forbid")

    categorie: Literal[
        "administratif", "technique", "financier", "qualification", "delai"
    ]
    texte: Annotated[str, Field(max_length=2000)]
    eliminatoire: bool
    source: LLMSource
    confiance: Annotated[float, Field(ge=0.0, le=1.0)]
    structured_params: StructuredParams


# ── Tender-level fields ───────────────────────────────────────────────────────

class LLMDateLimite(BaseModel):
    """Deadline field extracted from the tender header."""
    model_config = ConfigDict(extra="forbid")

    brut: Annotated[str, Field(max_length=200)] | None = None
    valeur: Annotated[str, Field(max_length=100)] | None = None
    """ISO-8601 date string or null."""

    page: int | None = None


class LLMCautionProvisoire(BaseModel):
    """Provisional guarantee field extracted from the tender header."""
    model_config = ConfigDict(extra="forbid")

    brut: Annotated[str, Field(max_length=200)] | None = None
    montant: float | None = None
    forme: Annotated[str, Field(max_length=200)] | None = None
    page: int | None = None


class LLMTender(BaseModel):
    """Tender-level metadata extracted from the window."""
    model_config = ConfigDict(extra="forbid")

    reference: Annotated[str, Field(max_length=200)] | None = None
    maitre_ouvrage: Annotated[str, Field(max_length=500)] | None = None
    objet: Annotated[str, Field(max_length=1000)] | None = None
    date_limite: LLMDateLimite | None = None
    caution_provisoire: LLMCautionProvisoire | None = None


# ── Attribution criteria ──────────────────────────────────────────────────────

class LLMCritere(BaseModel):
    """A single award criterion with its weighting."""
    model_config = ConfigDict(extra="forbid")

    libelle: Annotated[str, Field(max_length=500)]
    ponderation: float | None = None
    page: int


# ── Top-level response ────────────────────────────────────────────────────────

class LLMResponse(BaseModel):
    """Complete structured response from one LLM extraction call."""
    model_config = ConfigDict(extra="forbid")

    tender: LLMTender
    requirements: list[LLMRequirement]
    criteres_attribution: list[LLMCritere]
