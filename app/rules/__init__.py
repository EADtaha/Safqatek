"""Rules package — public API (steering §10).

Pure, deterministic functions: no I/O, no LLM, no system clock. Imports
nothing from ``app.llm``, ``app.db``, ``app.api`` or ``app.ui``.
"""

from app.rules.caution import check_caution
from app.rules.deadline import check_deadline_alert
from app.rules.documents import check_document
from app.rules.engine import evaluate_requirement, evaluate_requirements
from app.rules.guard import check_r7_guard
from app.rules.models import (
    CautionProvisoire,
    Check,
    DateLimite,
    Document,
    GlobalAlert,
    Gravite,
    Guarantee,
    Profile,
    Qualification,
    Reference,
    Requirement,
    ReviewState,
    RuleConfig,
    Statut,
)
from app.rules.qualification import check_qualification
from app.rules.references import check_references

__all__ = [
    "CautionProvisoire",
    "Check",
    "DateLimite",
    "Document",
    "GlobalAlert",
    "Gravite",
    "Guarantee",
    "Profile",
    "Qualification",
    "Reference",
    "Requirement",
    "ReviewState",
    "RuleConfig",
    "Statut",
    "check_caution",
    "check_deadline_alert",
    "check_document",
    "check_qualification",
    "check_r7_guard",
    "check_references",
    "evaluate_requirement",
    "evaluate_requirements",
]
