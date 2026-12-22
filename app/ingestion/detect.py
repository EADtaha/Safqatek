"""Magic-byte format detection for the dossier-intake-module.

The function in this module identifies the true format of a byte stream
using only the leading magic bytes and (for ZIP-family formats) the archive
member list. The caller-supplied filename and file extension are ignored
entirely — they play no part in format detection.
"""

import zipfile
from io import BytesIO
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.config import Config

# Magic byte signatures
_PDF_MAGIC = b"%PDF"
_ZIP_MAGIC = b"PK\x03\x04"

# DOCX membership markers
_DOCX_MEMBER_EXACT = "word/document.xml"
_DOCX_CONTENT_TYPES_MEMBER = "[Content_Types].xml"
_DOCX_CONTENT_TYPES_NEEDLE = "WordprocessingML"

# XLSX membership marker
_XLSX_MEMBER_EXACT = "xl/workbook.xml"


def detect_format(
    data: bytes,
    config: "Config",
) -> Literal["pdf", "docx", "xlsx", "zip"] | None:
    """Identify the format of *data* using magic bytes and archive inspection.

    Parameters
    ----------
    data:
        Raw bytes of the file to identify.  The function reads only as much
        as it needs — the PDF check reads 4 bytes; the ZIP check opens the
        archive header in-memory.
    config:
        Application configuration supplying ``MAX_ZIP_ENTRIES`` and
        ``MAX_UNZIPPED_MB``.  These limits are applied while iterating the
        member list so that a maliciously large archive cannot exhaust memory
        during detection.

    Returns
    -------
    ``"pdf"``
        When *data* starts with ``b'%PDF'``.
    ``"docx"``
        When *data* starts with the ZIP magic bytes **and** the archive
        contains a member named exactly ``word/document.xml``, **or** a
        member named ``[Content_Types].xml`` whose content includes the
        string ``WordprocessingML``.
    ``"xlsx"``
        When *data* starts with the ZIP magic bytes **and** the archive
        contains a member named exactly ``xl/workbook.xml`` (and was not
        identified as DOCX first).
    ``"zip"``
        When *data* starts with the ZIP magic bytes but neither the DOCX
        nor XLSX condition is satisfied — including when either ZIP limit is
        exceeded during member-list inspection.
    ``None``
        For any other byte sequence.
    """
    # ── PDF ───────────────────────────────────────────────────────────────────
    if data[:4] == _PDF_MAGIC:
        return "pdf"

    # ── ZIP family (plain ZIP, DOCX, or XLSX) ─────────────────────────────────
    if data[:4] == _ZIP_MAGIC:
        return _inspect_zip(data, config)

    return None


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _inspect_zip(
    data: bytes,
    config: "Config",
) -> Literal["docx", "xlsx", "zip"]:
    """Open *data* as an in-memory ZIP and determine its Office format.

    Applies ``config.MAX_ZIP_ENTRIES`` and ``config.MAX_UNZIPPED_MB`` while
    iterating the member list.  If either limit is exceeded the function
    returns ``"zip"`` immediately (consistent with the security-first principle).

    Detection order:
      1. ``word/document.xml`` → ``"docx"``
      2. ``xl/workbook.xml``   → ``"xlsx"``
      3. ``[Content_Types].xml`` with WordprocessingML → ``"docx"``
      4. otherwise → ``"zip"``
    """
    max_entries: int = config.MAX_ZIP_ENTRIES
    max_unzipped_bytes: float = config.MAX_UNZIPPED_MB * 1_048_576

    try:
        zf = zipfile.ZipFile(BytesIO(data), "r")
    except (zipfile.BadZipFile, Exception):
        # Corrupt or truncated data that starts with PK magic but is not a
        # valid ZIP — treat as a plain ZIP so the caller can surface the error
        # via the ZIP expansion pipeline.
        return "zip"

    cumulative_uncompressed: int = 0
    has_xlsx_marker: bool = False

    with zf:
        members = zf.infolist()

        for idx, info in enumerate(members):
            # ── Entry count limit ─────────────────────────────────────────────
            if idx >= max_entries:
                return "zip"

            # ── Cumulative uncompressed size limit ────────────────────────────
            cumulative_uncompressed += info.file_size
            if cumulative_uncompressed > max_unzipped_bytes:
                return "zip"

            # ── DOCX marker: exact member name (highest priority) ─────────────
            if info.filename == _DOCX_MEMBER_EXACT:
                return "docx"

            # ── XLSX marker: exact member name ────────────────────────────────
            if info.filename == _XLSX_MEMBER_EXACT:
                has_xlsx_marker = True

        # ── XLSX: confirmed by member name ────────────────────────────────────
        if has_xlsx_marker:
            return "xlsx"

        # ── DOCX marker: [Content_Types].xml content scan ─────────────────────
        # Only reached when neither limit was exceeded and
        # 'word/document.xml' was not found in the member list.
        for info in members:
            if info.filename == _DOCX_CONTENT_TYPES_MEMBER:
                try:
                    content = zf.read(info.filename).decode("utf-8", errors="replace")
                    if _DOCX_CONTENT_TYPES_NEEDLE.lower() in content.lower():
                        return "docx"
                except Exception:
                    # Unreadable [Content_Types].xml — cannot confirm DOCX.
                    pass
                break

        return "zip"
