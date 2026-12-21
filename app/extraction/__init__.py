"""Extraction package — public API.

The only symbol callers outside this package should import is ``extract``.
"""

from app.extraction.merger import deduplicate_requirements
from app.extraction.models import ExtractionResult, TenderFields
from app.extraction.orchestrator import run_extraction
from app.extraction.windower import build_windows


def extract(pages: list, config) -> ExtractionResult:  # type: ignore[type-arg]
    """Extract structured requirements from a list of ingested pages.

    Args:
        pages:  List of ``app.ingestion.models.Page`` objects produced by ingestion.
        config: ``app.config.Config`` instance with LLM and windowing settings.

    Returns:
        ``ExtractionResult`` with requirements, tender fields, and any failed windows.
    """
    windows = build_windows(pages, config)
    reqs, tender_fields, failed_windows = run_extraction(windows, config)
    reqs = deduplicate_requirements(reqs, config.FUZZY_THRESHOLD)

    return ExtractionResult(
        requirements=reqs,
        tender_fields=tender_fields,
        failed_windows=failed_windows,
        windows_total=len(windows),
        windows_succeeded=len(windows) - len(failed_windows),
    )


__all__ = ["extract", "ExtractionResult"]
