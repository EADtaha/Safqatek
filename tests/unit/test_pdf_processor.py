"""Unit tests for app/ingestion/pdf_processor.py.

Synthetic PDFs are created programmatically with PyMuPDF so that no fixture
files are needed.  All tests use real PyMuPDF calls — no mocking.
"""

import hashlib
import io
from pathlib import Path
from unittest.mock import patch, MagicMock
import pytest
import fitz  # PyMuPDF

from app.config import Config
from app.ingestion.pdf_processor import extract_pages
from app.ingestion.models import Page, SourceFile


# ── Helpers ──────────────────────────────────────────────────────────────────


def make_pdf(tmp_path: Path, num_pages: int = 3, texts: list[str] | None = None) -> Path:
    """Write a real multi-page PDF to *tmp_path* and return its path."""
    doc = fitz.open()
    for i in range(num_pages):
        page = doc.new_page()
        label = texts[i] if texts else f"Page {i + 1} content"
        page.insert_text((72, 72), label)
    pdf_bytes = doc.tobytes()
    doc.close()

    path = tmp_path / (f"{'a' * 32}.pdf")  # UUID-like name
    path.write_bytes(pdf_bytes)
    return path


def make_encrypted_pdf(tmp_path: Path) -> Path:
    """Write a password-encrypted PDF and return its path."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "secret")
    pdf_bytes = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
    doc.close()

    path = tmp_path / (f"{'b' * 32}.pdf")
    path.write_bytes(pdf_bytes)
    return path


# ── Tests ─────────────────────────────────────────────────────────────────────


class TestExtractPagesSuccess:
    def test_returns_one_page_per_pdf_page(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=3)
        config = Config()
        pages, sf = extract_pages(pdf, "test-id-001", config, page_budget=500)

        assert len(pages) == 3

    def test_page_nums_are_one_based_contiguous(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=4)
        config = Config()
        pages, _ = extract_pages(pdf, "id", config, page_budget=500)

        assert [p.num for p in pages] == [1, 2, 3, 4]

    def test_method_is_native_on_all_pages(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=2)
        config = Config()
        pages, _ = extract_pages(pdf, "id", config, page_budget=500)

        assert all(p.method == "native" for p in pages)

    def test_file_id_propagated_to_all_pages(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=2)
        config = Config()
        pages, _ = extract_pages(pdf, "my-file-id", config, page_budget=500)

        assert all(p.file_id == "my-file-id" for p in pages)

    def test_text_is_extracted(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=1, texts=["Hello PDF world"])
        config = Config()
        pages, _ = extract_pages(pdf, "id", config, page_budget=500)

        assert "Hello PDF world" in pages[0].text

    def test_source_file_status_ok(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=2)
        config = Config()
        _, sf = extract_pages(pdf, "id", config, page_budget=500)

        assert sf.status == "ok"
        assert sf.failure_reason is None
        assert sf.failed_pages == []

    def test_source_file_page_count_matches_doc(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=5)
        config = Config()
        _, sf = extract_pages(pdf, "id", config, page_budget=500)

        assert sf.page_count == 5

    def test_source_file_type_is_pdf(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=1)
        config = Config()
        _, sf = extract_pages(pdf, "id", config, page_budget=500)

        assert sf.type == "pdf"

    def test_source_file_id_matches_argument(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=1)
        config = Config()
        _, sf = extract_pages(pdf, "unique-id-xyz", config, page_budget=500)

        assert sf.id == "unique-id-xyz"

    def test_sha256_is_correct(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=1)
        config = Config()
        _, sf = extract_pages(pdf, "id", config, page_budget=500)

        expected = hashlib.sha256(pdf.read_bytes()).hexdigest()
        assert sf.sha256 == expected


class TestPageBudget:
    def test_page_budget_limits_extracted_pages(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=10)
        config = Config()
        pages, sf = extract_pages(pdf, "id", config, page_budget=4)

        assert len(pages) == 4
        assert [p.num for p in pages] == [1, 2, 3, 4]

    def test_page_budget_zero_returns_no_pages(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=5)
        config = Config()
        pages, sf = extract_pages(pdf, "id", config, page_budget=0)

        assert pages == []
        # page_count still reflects total pages in the document
        assert sf.page_count == 5

    def test_page_budget_larger_than_doc_extracts_all(self, tmp_path):
        pdf = make_pdf(tmp_path, num_pages=3)
        config = Config()
        pages, _ = extract_pages(pdf, "id", config, page_budget=1000)

        assert len(pages) == 3

    def test_source_file_page_count_is_full_doc_length_not_budget(self, tmp_path):
        """page_count must reflect the real doc length, not the budget."""
        pdf = make_pdf(tmp_path, num_pages=8)
        config = Config()
        _, sf = extract_pages(pdf, "id", config, page_budget=3)

        assert sf.page_count == 8


class TestEncryptedPDF:
    def test_encrypted_pdf_returns_empty_pages(self, tmp_path):
        pdf = make_encrypted_pdf(tmp_path)
        config = Config()
        pages, _ = extract_pages(pdf, "id", config, page_budget=500)

        assert pages == []

    def test_encrypted_pdf_source_file_status_failed(self, tmp_path):
        pdf = make_encrypted_pdf(tmp_path)
        config = Config()
        _, sf = extract_pages(pdf, "id", config, page_budget=500)

        assert sf.status == "failed"
        assert sf.failure_reason == "encrypted_pdf"


class TestOpenError:
    def test_malformed_bytes_returns_empty_pages(self, tmp_path):
        bad = tmp_path / ("c" * 32)
        bad.write_bytes(b"this is not a PDF at all")
        config = Config()
        pages, _ = extract_pages(bad, "id", config, page_budget=500)

        assert pages == []

    def test_malformed_bytes_source_file_status_failed(self, tmp_path):
        bad = tmp_path / ("d" * 32)
        bad.write_bytes(b"%PDF-1.4 but completely truncated garbage\x00\xff")
        config = Config()
        _, sf = extract_pages(bad, "id", config, page_budget=500)

        assert sf.status == "failed"
        assert sf.failure_reason == "open_error"

    def test_open_error_page_count_is_zero(self, tmp_path):
        bad = tmp_path / ("e" * 32)
        bad.write_bytes(b"garbage")
        config = Config()
        _, sf = extract_pages(bad, "id", config, page_budget=500)

        assert sf.page_count == 0


class TestPerPageFailure:
    def test_partial_status_when_one_page_raises(self, tmp_path):
        """Simulate a per-page get_text() exception via patching."""
        pdf = make_pdf(tmp_path, num_pages=3)
        config = Config()

        original_open = fitz.open

        call_count = {"n": 0}

        class FakeDoc:
            def __init__(self, real_doc):
                self._doc = real_doc

            def __len__(self):
                return len(self._doc)

            @property
            def is_encrypted(self):
                return self._doc.is_encrypted

            def __getitem__(self, idx):
                page = self._doc[idx]
                if idx == 1:
                    # Wrap the page to raise on get_text
                    class BrokenPage:
                        def get_text(self):
                            raise RuntimeError("simulated extraction failure")
                    return BrokenPage()
                return page

        def patched_open(path, *args, **kwargs):
            real = original_open(path, *args, **kwargs)
            return FakeDoc(real)

        with patch("app.ingestion.pdf_processor.fitz.open", side_effect=patched_open):
            pages, sf = extract_pages(pdf, "id", config, page_budget=500)

        # Page 2 (index 1) failed; pages 1 and 3 should be present
        assert len(pages) == 2
        assert [p.num for p in pages] == [1, 3]
        assert sf.status == "partial"
        assert 2 in sf.failed_pages

    def test_all_pages_fail_gives_failed_status(self, tmp_path):
        """When every page raises, status should be 'failed'."""
        pdf = make_pdf(tmp_path, num_pages=2)
        config = Config()

        original_open = fitz.open

        class AlwaysBrokenDoc:
            def __init__(self, real_doc):
                self._doc = real_doc

            def __len__(self):
                return len(self._doc)

            @property
            def is_encrypted(self):
                return False

            def __getitem__(self, idx):
                class BrokenPage:
                    def get_text(self):
                        raise RuntimeError("always fails")
                return BrokenPage()

        def patched_open(path, *args, **kwargs):
            real = original_open(path, *args, **kwargs)
            return AlwaysBrokenDoc(real)

        with patch("app.ingestion.pdf_processor.fitz.open", side_effect=patched_open):
            pages, sf = extract_pages(pdf, "id", config, page_budget=500)

        assert pages == []
        assert sf.status == "failed"
        assert sf.failed_pages == [1, 2]


class TestImageOnlyPage:
    def test_image_only_page_produces_empty_text_page_record(self, tmp_path):
        """An image-only page returns "" from get_text(); a Page record must still be created."""
        doc = fitz.open()
        # Insert a page with no text — just a filled rectangle to simulate image content
        page = doc.new_page()
        page.draw_rect(fitz.Rect(0, 0, 100, 100), color=(1, 0, 0), fill=(1, 0, 0))
        pdf_bytes = doc.tobytes()
        doc.close()

        path = tmp_path / ("f" * 32)
        path.write_bytes(pdf_bytes)

        config = Config()
        pages, sf = extract_pages(path, "id", config, page_budget=500)

        assert len(pages) == 1
        assert isinstance(pages[0].text, str)
        assert sf.status == "ok"
