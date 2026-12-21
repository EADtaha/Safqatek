"""PDF text extraction using PyMuPDF (fitz).

Security constraints:
- Opens PDFs with fitz.open() only — no repair flags, no JavaScript execution.
- Calls page.get_text() only — no page.run_js() or any equivalent.
- Does NOT follow embedded links, attachments, or actions.
"""

import hashlib
from pathlib import Path

import fitz  # PyMuPDF

from app.config import Config
from app.ingestion.models import Page, SourceFile


def extract_pages(
    pdf_path: Path,
    file_id: str,
    config: Config,
    page_budget: int,  # MAX_PAGES minus pages already extracted
) -> tuple[list[Page], SourceFile]:
    """Extract native text from a PDF file using PyMuPDF.

    Parameters
    ----------
    pdf_path:
        Path to the PDF file on disk (UUID-named; never an original client path).
    file_id:
        The SourceFile UUID to embed in every Page record.
    config:
        Application configuration object (passed through for future use).
    page_budget:
        Maximum number of pages this call may extract (MAX_PAGES minus already-
        extracted pages from earlier files in the same dossier).

    Returns
    -------
    A ``(pages, source_file)`` tuple.  ``pages`` is empty when the PDF could
    not be opened or is encrypted.
    """
    sha256 = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    display_name = pdf_path.stem  # UUID hex — internal, not user-facing

    # ── Open ─────────────────────────────────────────────────────────────────
    try:
        doc = fitz.open(str(pdf_path))
    except Exception:
        return (
            [],
            SourceFile(
                id=file_id,
                original_name=display_name,
                sha256=sha256,
                type="pdf",
                page_count=0,
                status="failed",
                failure_reason="open_error",
            ),
        )

    # ── Encryption check ─────────────────────────────────────────────────────
    if doc.is_encrypted:
        return (
            [],
            SourceFile(
                id=file_id,
                original_name=display_name,
                sha256=sha256,
                type="pdf",
                page_count=len(doc),
                status="failed",
                failure_reason="encrypted_pdf",
            ),
        )

    # ── Page extraction ───────────────────────────────────────────────────────
    pages: list[Page] = []
    failed_pages: list[int] = []
    limit = min(len(doc), page_budget)

    for i in range(limit):
        try:
            # get_text() is the only call made on a page — no JS, no links.
            # It returns "" for image-only pages; that is the correct behaviour.
            text = doc[i].get_text()
            pages.append(
                Page(file_id=file_id, num=i + 1, method="native", text=text)
            )
        except Exception:
            failed_pages.append(i + 1)  # 1-based; surfaced in SourceFile

    # ── Build status ─────────────────────────────────────────────────────────
    if not pages and failed_pages:
        status = "failed"
    elif failed_pages:
        status = "partial"
    else:
        status = "ok"

    return (
        pages,
        SourceFile(
            id=file_id,
            original_name=display_name,
            sha256=sha256,
            type="pdf",
            page_count=len(doc),
            status=status,
            failure_reason=None,
            failed_pages=failed_pages,
        ),
    )
