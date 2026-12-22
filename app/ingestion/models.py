"""Public data records for the dossier-intake-module.

All fields that originate from client-supplied content (original_name, text)
are stored for display only and are never used in filesystem paths. Generated
identifiers (SourceFile.id) are UUIDs assigned by the intake pipeline.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass
class SourceFile:
    id: str                        # UUID assigned by DossierIntake
    original_name: str             # Client-supplied name (display only, never in paths)
    sha256: str
    type: Literal["pdf", "docx", "zip"]
    page_count: int
    status: Literal["ok", "failed", "partial"]
    failure_reason: str | None = None
    failed_pages: list[int] = field(default_factory=list)  # 1-based page nums
    pdf_path: Path | None = None   # internal UUID-named PDF path; never displayed


@dataclass
class Page:
    file_id: str                   # References SourceFile.id
    num: int                       # 1-based
    method: Literal["native", "ocr", "image"]
    text: str                      # Empty string for image-only pages; never omitted


@dataclass
class UnsupportedFile:
    original_name: str
    detected_type: str | None      # MIME-like string or None if unknown
    reason: Literal[
        "unsupported_type",
        "path_traversal",
        "symlink",
        "nested_zip",
        "encrypted_entry",
        "encrypted_pdf",
        "size_limit",
        "entry_count_limit",
        "conversion_failed",
    ]


@dataclass
class IntakeResult:
    pages: list[Page]
    source_files: list[SourceFile]
    unsupported: list[UnsupportedFile]
    truncated_at_page_limit: bool = False  # True when MAX_PAGES was hit mid-dossier
    work_dir: Path | None = None           # Path to the working temp directory;
                                           # None if no directory was created (e.g., rejected before processing).
                                           # On success, the caller owns this directory and must delete it.
                                           # On failure (exception), the directory is deleted before the exception propagates.
