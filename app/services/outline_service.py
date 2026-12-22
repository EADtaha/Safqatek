"""Persist generated memo outlines on the tender (steering §13)."""

from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from app.db import CompanyProfile, Tender
from app.outline import OutlineError, generate_outline


def run_outline(
    session: Session,
    tender: Tender,
    profile: CompanyProfile,
    config: Any,
    *,
    llm_call: Callable[[str, Any], str] | None = None,
) -> dict[str, Any]:
    """Generate and store the outline; never invents profile or tender data."""
    result = generate_outline(
        list(tender.criteres_attribution or []),
        profile,
        config,
        llm_call=llm_call,
    )
    tender.outline = result
    session.commit()
    return result


__all__ = ["OutlineError", "run_outline"]
