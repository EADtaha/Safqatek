"""Unit tests for app/ingestion/detect.py — magic-byte format detection.

Covers every branch described in the design and task specification:
  - PDF magic bytes
  - DOCX via 'word/document.xml' member
  - DOCX via '[Content_Types].xml' + WordprocessingML content
  - Plain ZIP (PK magic but not DOCX)
  - Unknown / random bytes → None
  - ZIP size-limit exceeded during detect → returns 'zip' (not error)
  - ZIP entry-count limit exceeded during detect → returns 'zip' (not error)
  - File extension / filename is ignored (Property 1)
  - Corrupt ZIP with PK magic → 'zip'
"""

import io
import zipfile

import pytest

from app.config import Config
from app.ingestion.detect import detect_format


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def cfg() -> Config:
    """Default Config with generous limits so limits don't interfere."""
    return Config(MAX_ZIP_ENTRIES=1_000, MAX_UNZIPPED_MB=200.0)


@pytest.fixture()
def tight_cfg() -> Config:
    """Config with very tight limits for limit-enforcement tests."""
    return Config(MAX_ZIP_ENTRIES=2, MAX_UNZIPPED_MB=0.000001)  # ~1 byte


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _make_zip(members: dict[str, bytes]) -> bytes:
    """Return in-memory ZIP bytes containing the given {name: content} pairs."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, content in members.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _make_docx_via_member() -> bytes:
    """Minimal DOCX: ZIP with 'word/document.xml' present."""
    return _make_zip({"word/document.xml": b"<w:document/>", "other.txt": b"hello"})


def _make_docx_via_content_types() -> bytes:
    """DOCX identified by [Content_Types].xml containing wordprocessingml.

    Real DOCX files write the MIME type in lowercase
    ('wordprocessingml'), so the detection must match case-insensitively.
    """
    content_types = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Override PartName="/word/document.xml" '
        b'ContentType="application/vnd.openxmlformats-officedocument.'
        b'wordprocessingml.document.main+xml"/>'
        b"</Types>"
    )
    # Note: NO 'word/document.xml' member so the first check is skipped.
    return _make_zip({"[Content_Types].xml": content_types, "README": b"hi"})


def _make_plain_zip() -> bytes:
    """ZIP with no DOCX markers."""
    return _make_zip({"data.csv": b"a,b\n1,2\n", "readme.txt": b"plain"})


# ─────────────────────────────────────────────────────────────────────────────
# PDF detection
# ─────────────────────────────────────────────────────────────────────────────

class TestPDFDetection:
    def test_pdf_magic_returns_pdf(self, cfg):
        data = b"%PDF-1.4 some content follows"
        assert detect_format(data, cfg) == "pdf"

    def test_pdf_exact_magic_only(self, cfg):
        """Four-byte PDF signature alone is enough."""
        assert detect_format(b"%PDF", cfg) == "pdf"

    def test_pdf_takes_priority_over_nothing(self, cfg):
        """PDF bytes are not confused with ZIP."""
        assert detect_format(b"%PDF" + b"PK\x03\x04", cfg) == "pdf"


# ─────────────────────────────────────────────────────────────────────────────
# DOCX detection
# ─────────────────────────────────────────────────────────────────────────────

class TestDOCXDetection:
    def test_docx_via_word_document_xml_member(self, cfg):
        assert detect_format(_make_docx_via_member(), cfg) == "docx"

    def test_docx_via_content_types_wordprocessingml(self, cfg):
        assert detect_format(_make_docx_via_content_types(), cfg) == "docx"

    def test_docx_word_document_xml_exact_match(self, cfg):
        """'word/Document.xml' (wrong case) should NOT trigger DOCX."""
        data = _make_zip({"word/Document.xml": b"content", "other": b"x"})
        assert detect_format(data, cfg) == "zip"

    def test_docx_partial_path_not_matched(self, cfg):
        """'subdir/word/document.xml' is not an exact match."""
        data = _make_zip({"subdir/word/document.xml": b"x"})
        assert detect_format(data, cfg) == "zip"


# ─────────────────────────────────────────────────────────────────────────────
# Plain ZIP detection
# ─────────────────────────────────────────────────────────────────────────────

class TestZIPDetection:
    def test_plain_zip_returns_zip(self, cfg):
        assert detect_format(_make_plain_zip(), cfg) == "zip"

    def test_empty_zip_returns_none(self, cfg):
        """An empty ZIP archive starts with PK\\x05\\x06 (end-of-central-directory),
        not PK\\x03\\x04 (local file header).  The spec checks for PK\\x03\\x04
        only, so an empty ZIP correctly returns None."""
        empty = _make_zip({})
        # Confirm the magic bytes are NOT the local-file-header signature.
        assert empty[:4] != b"PK\x03\x04"
        assert detect_format(empty, cfg) is None

    def test_content_types_without_wordprocessingml_is_zip(self, cfg):
        """[Content_Types].xml present but content lacks WordprocessingML."""
        data = _make_zip({"[Content_Types].xml": b"<Types/>"})
        assert detect_format(data, cfg) == "zip"


# ─────────────────────────────────────────────────────────────────────────────
# None for unknown bytes
# ─────────────────────────────────────────────────────────────────────────────

class TestUnknownBytes:
    def test_empty_bytes_returns_none(self, cfg):
        assert detect_format(b"", cfg) is None

    def test_random_bytes_returns_none(self, cfg):
        assert detect_format(b"\x00\x01\x02\x03", cfg) is None

    def test_html_bytes_returns_none(self, cfg):
        assert detect_format(b"<html><body>", cfg) is None

    def test_exe_magic_returns_none(self, cfg):
        assert detect_format(b"MZ\x90\x00", cfg) is None

    def test_png_magic_returns_none(self, cfg):
        assert detect_format(b"\x89PNG\r\n\x1a\n", cfg) is None

    def test_partial_pdf_magic_returns_none(self, cfg):
        """'%PD' (3 bytes) is not the full PDF signature."""
        assert detect_format(b"%PD", cfg) is None

    def test_partial_zip_magic_returns_none(self, cfg):
        """'PK' alone is not the full ZIP signature."""
        assert detect_format(b"PK", cfg) is None


# ─────────────────────────────────────────────────────────────────────────────
# Limit enforcement during detection
# ─────────────────────────────────────────────────────────────────────────────

class TestLimitsDuringDetection:
    def test_entry_count_exceeded_returns_zip_not_docx(self):
        """When entry count > MAX_ZIP_ENTRIES, return 'zip' immediately."""
        # Build a DOCX (has word/document.xml) with 5 entries total.
        members = {f"file_{i}.txt": b"x" * 10 for i in range(4)}
        members["word/document.xml"] = b"<w:document/>"
        data = _make_zip(members)

        cfg = Config(MAX_ZIP_ENTRIES=2, MAX_UNZIPPED_MB=200.0)
        # Should bail out at entry limit before confirming DOCX
        assert detect_format(data, cfg) == "zip"

    def test_uncompressed_size_exceeded_returns_zip_not_docx(self):
        """When cumulative size > MAX_UNZIPPED_MB, return 'zip' immediately."""
        # Each entry is 100 bytes; limit is effectively 0 MB (1 byte)
        members = {"file_a.txt": b"A" * 100, "word/document.xml": b"<w:document/>"}
        data = _make_zip(members)

        cfg = Config(MAX_ZIP_ENTRIES=1_000, MAX_UNZIPPED_MB=0.000001)
        assert detect_format(data, cfg) == "zip"


# ─────────────────────────────────────────────────────────────────────────────
# Corrupt ZIP with PK magic bytes
# ─────────────────────────────────────────────────────────────────────────────

class TestCorruptZIP:
    def test_corrupt_zip_with_pk_magic_returns_zip(self, cfg):
        """PK magic followed by garbage — cannot parse, treated as 'zip'."""
        data = b"PK\x03\x04" + b"\xff\xfe\xfd\xfc" * 100
        assert detect_format(data, cfg) == "zip"


# ─────────────────────────────────────────────────────────────────────────────
# Property 1: filename / extension has no effect on detection
# ─────────────────────────────────────────────────────────────────────────────

class TestFilenameIgnored:
    """detect_format only receives bytes and Config — no filename parameter.

    These tests confirm that the same bytes always produce the same result
    regardless of how the caller might label the data externally.
    """

    def test_pdf_bytes_always_pdf_regardless_of_apparent_name(self, cfg):
        """The same PDF bytes yield 'pdf' every time."""
        pdf_bytes = b"%PDF-1.4 body"
        assert detect_format(pdf_bytes, cfg) == "pdf"
        assert detect_format(pdf_bytes, cfg) == "pdf"  # called again, same result

    def test_docx_bytes_always_docx(self, cfg):
        docx = _make_docx_via_member()
        assert detect_format(docx, cfg) == "docx"

    def test_zip_bytes_always_zip(self, cfg):
        zp = _make_plain_zip()
        assert detect_format(zp, cfg) == "zip"
