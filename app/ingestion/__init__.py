"""app.ingestion — dossier-intake-module public API.

Exposes a single entry point, `intake`, which accepts one file (ZIP, PDF,
or DOCX) as raw bytes, validates and expands it, converts DOCX to PDF via
LibreOffice headless, and extracts native text from every PDF page using
PyMuPDF.

The full implementation lives in the sub-modules:
  detect.py         — magic-byte format detection
  zip_expander.py   — safe entry-by-entry ZIP expansion
  docx_converter.py — LibreOffice headless DOCX → PDF wrapper
  pdf_processor.py  — PyMuPDF native text extraction
"""

import hashlib
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

from app.config import Config
from app.ingestion.detect import detect_format
from app.ingestion.docx_converter import convert_docx_to_pdf
from app.ingestion.errors import ConversionError
from app.ingestion.models import (
    IntakeResult,
    Page,
    SourceFile,
    UnsupportedFile,
)
from app.ingestion.pdf_processor import extract_pages
from app.ingestion.zip_expander import expand_zip


def intake(
    data: bytes,
    filename: str,
    config: Config,
) -> IntakeResult:
    """Accept one file (ZIP, PDF, or DOCX) and return structured extraction results.

    Parameters
    ----------
    data:
        Raw bytes of the uploaded file.
    filename:
        Caller-supplied original filename.  Used only for display / error
        records; it never appears in any filesystem path.
    config:
        Application configuration supplying all numeric limits and timeouts.

    Returns
    -------
    IntakeResult
        Contains every ``Page``, ``SourceFile``, and ``UnsupportedFile``
        record produced during processing.  ``work_dir`` is ``None`` only
        when the file was rejected before any disk I/O was performed.
        On success the caller owns the working directory and must delete it.

    Raises
    ------
    Any unhandled exception from a sub-module propagates to the caller after
    the working directory has been deleted.
    """
    # ── Step 1: direct-file size check ───────────────────────────────────────
    # Reject before any disk I/O so work_dir stays None.
    if len(data) > config.MAX_UPLOAD_MB * 1_048_576:
        return IntakeResult(
            pages=[],
            source_files=[],
            unsupported=[
                UnsupportedFile(
                    original_name=filename,
                    detected_type=None,
                    reason="size_limit",
                )
            ],
            work_dir=None,
        )

    # ── Step 2: format detection ──────────────────────────────────────────────
    fmt = detect_format(data, config)
    if fmt is None:
        return IntakeResult(
            pages=[],
            source_files=[],
            unsupported=[
                UnsupportedFile(
                    original_name=filename,
                    detected_type=None,
                    reason="unsupported_type",
                )
            ],
            work_dir=None,
        )

    # ── Step 3: create a temporary working directory ──────────────────────────
    # tempfile.mkdtemp() defaults to the system temp dir, which is never under
    # the application's static/ tree.
    tmp_dir = Path(tempfile.mkdtemp())

    try:
        pages: list[Page] = []
        source_files: list[SourceFile] = []
        unsupported: list[UnsupportedFile] = []
        page_budget: int = config.MAX_PAGES
        truncated: bool = False

        # ── Step 4a: dispatch to format-specific expander ─────────────────────
        if fmt == "zip":
            entries, zip_unsupported = expand_zip(data, config, tmp_dir)
            unsupported.extend(zip_unsupported)
        else:
            # fmt is 'pdf' or 'docx' — write raw bytes under a UUID path.
            # Keep the correct extension so LibreOffice can detect the format.
            ext = ".docx" if fmt == "docx" else ".pdf"
            entry_path = tmp_dir / (uuid4().hex + ext)
            entry_path.write_bytes(data)
            entries = [(entry_path, filename, data)]

        # ── Step 4b: process each entry ───────────────────────────────────────
        for entry_path, orig_name, raw in entries:
            # Determine format from the generated path's extension (the expander
            # and the direct-file branch both set a correct extension).
            # Fall back to magic-byte detection for edge cases.
            suffix = entry_path.suffix.lower()
            if suffix == ".docx":
                inner_fmt = "docx"
            elif suffix == ".pdf":
                inner_fmt = "pdf"
            else:
                inner_fmt = detect_format(raw, config)

            # Page budget exhausted — record remaining files and stop
            if page_budget <= 0:
                unsupported.append(
                    UnsupportedFile(
                        original_name=orig_name,
                        detected_type=inner_fmt,
                        reason="size_limit",
                    )
                )
                truncated = True
                continue

            if inner_fmt == "docx":
                # Compute sha256 before conversion so we have it for failures
                sha256 = hashlib.sha256(raw).hexdigest()
                file_id = uuid4().hex
                try:
                    pdf_path = convert_docx_to_pdf(entry_path, tmp_dir, config)
                    inner_pages, sf = extract_pages(
                        pdf_path,
                        file_id=file_id,
                        config=config,
                        page_budget=page_budget,
                    )
                    # Overlay the original name from the caller (extract_pages
                    # uses the UUID stem as a placeholder).
                    sf.original_name = orig_name
                    sf.type = "docx"
                    if sf.status in ("ok", "partial"):
                        sf.pdf_path = pdf_path
                    pages.extend(inner_pages)
                    source_files.append(sf)
                    page_budget -= len(inner_pages)
                except ConversionError as exc:
                    source_files.append(
                        SourceFile(
                            id=file_id,
                            original_name=orig_name,
                            sha256=sha256,
                            type="docx",
                            page_count=0,
                            status="failed",
                            failure_reason=str(exc),
                        )
                    )

            elif inner_fmt == "pdf":
                file_id = uuid4().hex
                inner_pages, sf = extract_pages(
                    entry_path,
                    file_id=file_id,
                    config=config,
                    page_budget=page_budget,
                )
                sf.original_name = orig_name
                if sf.status in ("ok", "partial"):
                    sf.pdf_path = entry_path
                pages.extend(inner_pages)
                source_files.append(sf)
                page_budget -= len(inner_pages)

            else:
                # Unknown or nested-ZIP type — unsupported
                unsupported.append(
                    UnsupportedFile(
                        original_name=orig_name,
                        detected_type=inner_fmt,
                        reason="unsupported_type",
                    )
                )

    except Exception:
        # On any unhandled exception: clean up the temp dir and re-raise
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise

    # ── Step 5: return results with the working directory ─────────────────────
    # The caller is responsible for deleting work_dir when no longer needed.
    return IntakeResult(
        pages=pages,
        source_files=source_files,
        unsupported=unsupported,
        truncated_at_page_limit=truncated,
        work_dir=tmp_dir,
    )
