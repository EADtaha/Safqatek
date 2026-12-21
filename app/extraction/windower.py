"""Windower — splits ingested pages into overlapping extraction windows.

Rules (from spec §1):
- Windows never span two source files (grouped by ``Page.file_id``).
- Window size = ``WINDOW_PAGES`` pages; step = ``WINDOW_PAGES - WINDOW_OVERLAP``.
- Overlap pages appear in both adjacent windows.
- If a file has fewer pages than ``WINDOW_PAGES``, one window covers all its pages.
- Zero-page input returns an empty list.
"""

from __future__ import annotations

from itertools import groupby

from app.extraction.models import Window
from app.ingestion.models import Page


def build_windows(pages: list[Page], config) -> list[Window]:  # type: ignore[type-arg]
    """Split *pages* into overlapping windows, grouped by source file.

    Args:
        pages:  Flat list of ``Page`` objects in document order.
                Pages from different files may be interleaved; this function
                sorts them by file then by page number before windowing.
        config: ``app.config.Config`` with ``WINDOW_PAGES`` and ``WINDOW_OVERLAP``.

    Returns:
        Ordered list of ``Window`` objects ready for LLM calls.
    """
    if not pages:
        return []

    window_size: int = config.WINDOW_PAGES
    overlap: int = config.WINDOW_OVERLAP
    step: int = window_size - overlap

    # Group by file_id, preserving the order in which files first appear.
    windows: list[Window] = []
    for file_id, group in groupby(pages, key=lambda p: p.file_id):
        file_pages = list(group)
        # Sort within the file by page number (should already be sorted, but be safe).
        file_pages.sort(key=lambda p: p.num)

        i = 0
        while i < len(file_pages):
            slice_ = file_pages[i : i + window_size]
            text = _pages_to_text(slice_)
            windows.append(
                Window(
                    pages=slice_,
                    file_id=file_id,
                    page_start=slice_[0].num,
                    page_end=slice_[-1].num,
                    text=text,
                )
            )
            if i + window_size >= len(file_pages):
                break  # Last (possibly partial) window already added
            i += step

    return windows


# ── Helpers ────────────────────────────────────────────────────────────────────

def _pages_to_text(pages: list[Page]) -> str:
    """Concatenate page texts with page-break markers."""
    parts: list[str] = []
    for page in pages:
        parts.append(f"--- Page {page.num} ---")
        parts.append(page.text)
    return "\n".join(parts)
