"""End-to-end integration tests for app.ingestion.intake().

Each test exercises intake() with real files (synthetic PDFs) or minimal
fixtures, using real PyMuPDF for PDF extraction.  LibreOffice subprocess
calls are mocked so no LibreOffice installation is required.

Conventions:
- ``make_pdf(num_pages)`` creates a valid in-memory PDF using PyMuPDF.
- ``make_minimal_docx()`` creates a structurally valid DOCX (ZIP+XML) in memory.
- ``make_zip(*members)`` creates an in-memory ZIP from (name, bytes) pairs.
- After each test that produces a result, the caller-owned work_dir is removed.
"""

import io
import shutil
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import fitz  # PyMuPDF
import pytest

from app.config import Config
from app.ingestion import intake


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def make_pdf(num_pages: int, text_prefix: str = "Page") -> bytes:
    """Return raw bytes of a synthetic PDF with *num_pages* pages."""
    doc = fitz.open()
    for i in range(num_pages):
        page = doc.new_page()
        page.insert_text((50, 50), f"{text_prefix} {i + 1}")
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def make_minimal_docx() -> bytes:
    """Return raw bytes of a structurally valid DOCX archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p></w:body></w:document>",
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument'
            '.wordprocessingml.document.main+xml"/></Types>',
        )
    return buf.getvalue()


def make_zip(*members: tuple[str, bytes]) -> bytes:
    """Return raw bytes of a ZIP archive containing the given (name, data) pairs."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members:
            zf.writestr(name, data)
    return buf.getvalue()


def mock_libreoffice_success(pdf_bytes: bytes):
    """Return a context manager that makes subprocess.run succeed and writes a PDF."""

    def side_effect(cmd, **kwargs):
        # Find --outdir argument
        outdir_idx = cmd.index("--outdir") + 1
        outdir = Path(cmd[outdir_idx])
        # The DOCX path is the last argument
        docx_path = Path(cmd[-1])
        # Write the fake PDF output where LibreOffice would write it
        output_pdf = outdir / (docx_path.stem + ".pdf")
        output_pdf.write_bytes(pdf_bytes)
        result = MagicMock()
        result.returncode = 0
        return result

    return patch("app.ingestion.docx_converter.subprocess.run", side_effect=side_effect)


# ─────────────────────────────────────────────────────────────────────────────
# Tests
# ─────────────────────────────────────────────────────────────────────────────


class TestFullPDFFlow:
    """Full intake() flow for a directly submitted PDF file."""

    def test_three_page_pdf_produces_three_pages(self):
        """A 3-page synthetic PDF should yield exactly 3 Page records."""
        config = Config()
        pdf_bytes = make_pdf(3)

        result = intake(pdf_bytes, "dossier.pdf", config)
        try:
            assert len(result.pages) == 3
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_page_nums_are_one_based_contiguous(self):
        """Page.num values must be 1, 2, 3 — 1-based, in order."""
        config = Config()
        pdf_bytes = make_pdf(3)

        result = intake(pdf_bytes, "dossier.pdf", config)
        try:
            nums = [p.num for p in result.pages]
            assert nums == [1, 2, 3]
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_all_pages_have_method_native(self):
        """Every extracted page must carry method='native'."""
        config = Config()
        pdf_bytes = make_pdf(3)

        result = intake(pdf_bytes, "dossier.pdf", config)
        try:
            assert all(p.method == "native" for p in result.pages)
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_work_dir_exists_on_success(self):
        """work_dir must be a valid path that exists on disk after success."""
        config = Config()
        pdf_bytes = make_pdf(3)

        result = intake(pdf_bytes, "dossier.pdf", config)
        try:
            assert result.work_dir is not None
            assert result.work_dir.exists()
            assert result.work_dir.is_dir()
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)


class TestFullDOCXFlow:
    """Full intake() flow for a directly submitted DOCX file, with mocked LibreOffice."""

    def test_docx_pages_extracted_via_mocked_libreoffice(self):
        """Pages are extracted from the PDF produced by the mocked LibreOffice."""
        config = Config()
        docx_bytes = make_minimal_docx()
        pdf_bytes = make_pdf(2, text_prefix="Converted")

        with mock_libreoffice_success(pdf_bytes):
            result = intake(docx_bytes, "dossier.docx", config)

        try:
            assert len(result.pages) == 2
            assert [p.num for p in result.pages] == [1, 2]
            assert all(p.method == "native" for p in result.pages)
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_work_dir_preserved_on_success(self):
        """work_dir must be preserved (not deleted) when DOCX conversion succeeds."""
        config = Config()
        docx_bytes = make_minimal_docx()
        pdf_bytes = make_pdf(1)

        with mock_libreoffice_success(pdf_bytes):
            result = intake(docx_bytes, "dossier.docx", config)

        try:
            assert result.work_dir is not None
            assert result.work_dir.exists()
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_docx_sourcefile_has_correct_type(self):
        """SourceFile for a DOCX input must have type='docx'."""
        config = Config()
        docx_bytes = make_minimal_docx()
        pdf_bytes = make_pdf(1)

        with mock_libreoffice_success(pdf_bytes):
            result = intake(docx_bytes, "dossier.docx", config)

        try:
            assert len(result.source_files) == 1
            assert result.source_files[0].type == "docx"
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)


class TestFullZIPFlow:
    """Full intake() flow for a ZIP containing a mix of supported and unsupported files."""

    def test_zip_with_pdf_and_unsupported_file(self):
        """Pages from the PDF are extracted; the unsupported file is recorded."""
        config = Config()
        pdf_bytes = make_pdf(2)
        # Raw bytes that don't match any magic signature — treated as unsupported
        unsupported_bytes = b"This is not a valid file format"
        zip_bytes = make_zip(
            ("tender.pdf", pdf_bytes),
            ("readme.doc", unsupported_bytes),
        )

        result = intake(zip_bytes, "archive.zip", config)
        try:
            assert len(result.pages) == 2
            assert len(result.unsupported) >= 1
            # The .doc file must appear in unsupported
            unsupported_names = [u.original_name for u in result.unsupported]
            assert any("readme.doc" in name for name in unsupported_names)
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_zip_pdf_page_nums_correct(self):
        """Pages extracted from a ZIP-embedded PDF carry correct 1-based nums."""
        config = Config()
        pdf_bytes = make_pdf(3)
        zip_bytes = make_zip(("document.pdf", pdf_bytes))

        result = intake(zip_bytes, "archive.zip", config)
        try:
            assert [p.num for p in result.pages] == [1, 2, 3]
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)


class TestMixedZIPWithDOCX:
    """Full intake() flow for a ZIP containing both a DOCX and a PDF."""

    def test_both_docx_and_pdf_processed(self):
        """Pages from both the DOCX (via mocked LibreOffice) and PDF are combined."""
        config = Config()
        pdf_bytes_direct = make_pdf(2, text_prefix="PDF file")
        docx_bytes = make_minimal_docx()
        pdf_bytes_from_docx = make_pdf(1, text_prefix="Converted DOCX")

        zip_bytes = make_zip(
            ("document.pdf", pdf_bytes_direct),
            ("letter.docx", docx_bytes),
        )

        with mock_libreoffice_success(pdf_bytes_from_docx):
            result = intake(zip_bytes, "archive.zip", config)

        try:
            # 2 pages from PDF + 1 page from DOCX = 3 total
            assert len(result.pages) == 3
            # Two source files recorded
            assert len(result.source_files) == 2
            # No unsupported files
            assert len(result.unsupported) == 0
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_mixed_zip_work_dir_exists(self):
        """work_dir is a valid existing directory after processing a mixed ZIP."""
        config = Config()
        pdf_bytes_direct = make_pdf(1)
        docx_bytes = make_minimal_docx()
        pdf_bytes_from_docx = make_pdf(1)

        zip_bytes = make_zip(
            ("a.pdf", pdf_bytes_direct),
            ("b.docx", docx_bytes),
        )

        with mock_libreoffice_success(pdf_bytes_from_docx):
            result = intake(zip_bytes, "archive.zip", config)

        try:
            assert result.work_dir is not None
            assert result.work_dir.exists()
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)


class TestAllUnsupportedZIP:
    """ZIP containing only unsupported file formats."""

    def test_all_unsupported_zip_returns_zero_pages(self):
        """When every ZIP entry is unsupported, pages must be empty."""
        config = Config()
        zip_bytes = make_zip(
            ("legacy.doc", b"some legacy doc content"),
            ("compressed.rar", b"Rar!\x1a\x07\x00some rar content"),
        )

        result = intake(zip_bytes, "archive.zip", config)
        try:
            assert len(result.pages) == 0
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_all_unsupported_zip_records_unsupported_files(self):
        """Every unsupported file must appear in result.unsupported."""
        config = Config()
        zip_bytes = make_zip(
            ("legacy.doc", b"some legacy doc content"),
            ("compressed.rar", b"Rar!\x1a\x07\x00some rar content"),
        )

        result = intake(zip_bytes, "archive.zip", config)
        try:
            assert len(result.unsupported) == 2
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_all_unsupported_zip_does_not_raise(self):
        """An all-unsupported ZIP must return a valid IntakeResult, not raise."""
        config = Config()
        zip_bytes = make_zip(
            ("legacy.doc", b"some legacy doc content"),
            ("compressed.rar", b"Rar!\x1a\x07\x00some rar content"),
        )

        # Should not raise any exception
        result = intake(zip_bytes, "archive.zip", config)
        try:
            # IntakeResult is returned even with zero pages
            assert result is not None
            assert isinstance(result.pages, list)
            assert isinstance(result.unsupported, list)
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)

    def test_all_unsupported_zip_work_dir_returned(self):
        """work_dir must still be returned even when all files are unsupported."""
        config = Config()
        zip_bytes = make_zip(
            ("legacy.doc", b"some legacy doc content"),
        )

        result = intake(zip_bytes, "archive.zip", config)
        try:
            # work_dir is still set — a directory was created before we found nothing processable
            assert result.work_dir is not None
            assert result.work_dir.exists()
        finally:
            if result.work_dir:
                shutil.rmtree(result.work_dir, ignore_errors=True)


class TestTempDirCleanupOnFailure:
    """Temporary working directory is deleted when intake() raises an exception."""

    def test_work_dir_deleted_after_exception(self):
        """After an exception during processing, the temp directory must not exist."""
        config = Config()
        pdf_bytes = make_pdf(2)

        # We'll capture the work_dir path before the exception propagates.
        # To do that, patch extract_pages to raise after the temp dir is created.
        created_work_dirs: list[Path] = []
        original_extract_pages = __import__(
            "app.ingestion.pdf_processor", fromlist=["extract_pages"]
        ).extract_pages

        def capturing_extract_pages(pdf_path, file_id, config, page_budget):
            # Record the parent directory (the work_dir) before raising
            created_work_dirs.append(pdf_path.parent)
            raise RuntimeError("Simulated extraction failure")

        with patch(
            "app.ingestion.extract_pages",
            side_effect=capturing_extract_pages,
        ):
            with pytest.raises(RuntimeError, match="Simulated extraction failure"):
                intake(pdf_bytes, "dossier.pdf", config)

        # The work_dir that was created must have been deleted
        assert len(created_work_dirs) == 1, "Expected exactly one temp dir to be captured"
        work_dir = created_work_dirs[0]
        assert not work_dir.exists(), (
            f"Expected temp dir {work_dir} to be deleted after exception, but it still exists"
        )

    def test_work_dir_deleted_after_exception_in_zip_processing(self):
        """Temp dir is cleaned up even when the exception occurs deep in ZIP processing."""
        config = Config()
        pdf_bytes = make_pdf(1)
        zip_bytes = make_zip(("document.pdf", pdf_bytes))

        created_work_dirs: list[Path] = []

        def capturing_extract_pages(pdf_path, file_id, config, page_budget):
            created_work_dirs.append(pdf_path.parent)
            raise RuntimeError("Simulated ZIP processing failure")

        with patch(
            "app.ingestion.extract_pages",
            side_effect=capturing_extract_pages,
        ):
            with pytest.raises(RuntimeError, match="Simulated ZIP processing failure"):
                intake(zip_bytes, "archive.zip", config)

        assert len(created_work_dirs) == 1
        work_dir = created_work_dirs[0]
        assert not work_dir.exists(), (
            f"Expected temp dir {work_dir} to be deleted after exception, but it still exists"
        )
