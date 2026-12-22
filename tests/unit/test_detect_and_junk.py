"""Tests for item 2 (xlsx detection) and item 3 (junk-entry skipping).

Item 2 — ZIP-based file classification:
  word/document.xml → "docx"
  xl/workbook.xml   → "xlsx"
  otherwise         → "zip"  (nested_zip classification in expander)

Item 3 — Junk entries silently skipped in zip_expander:
  directory entries (name ending with "/")
  files starting with "~$"
  .DS_Store
  __MACOSX/ prefixed entries
"""

from __future__ import annotations

import io
import zipfile

import pytest

from app.config import Config
from app.ingestion.detect import detect_format
from app.ingestion.zip_expander import expand_zip


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def cfg() -> Config:
    return Config(MAX_ZIP_ENTRIES=1_000, MAX_UNZIPPED_MB=200.0)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, content in members.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _make_zip_with_dir(dir_name: str, also: dict[str, bytes] | None = None) -> bytes:
    """Return a ZIP that contains an explicit directory entry."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        # Explicit directory entry — name ends with /
        dir_info = zipfile.ZipInfo(dir_name if dir_name.endswith("/") else dir_name + "/")
        zf.writestr(dir_info, b"")
        for name, content in (also or {}).items():
            zf.writestr(name, content)
    return buf.getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# Item 2: XLSX detection in detect_format
# ─────────────────────────────────────────────────────────────────────────────

class TestXlsxDetection:
    def test_xlsx_via_workbook_xml(self, cfg):
        data = _make_zip({"xl/workbook.xml": b"<workbook/>"})
        assert detect_format(data, cfg) == "xlsx"

    def test_docx_wins_over_xlsx_when_both_present(self, cfg):
        """word/document.xml takes priority over xl/workbook.xml."""
        data = _make_zip({
            "word/document.xml": b"<w:document/>",
            "xl/workbook.xml": b"<workbook/>",
        })
        assert detect_format(data, cfg) == "docx"

    def test_plain_zip_still_zip(self, cfg):
        data = _make_zip({"readme.txt": b"hello"})
        assert detect_format(data, cfg) == "zip"

    def test_xlsx_exact_path_required(self, cfg):
        """xl/Workbook.xml (wrong case) must NOT trigger xlsx."""
        data = _make_zip({"xl/Workbook.xml": b"<workbook/>"})
        assert detect_format(data, cfg) == "zip"

    def test_xlsx_subdir_not_matched(self, cfg):
        """sub/xl/workbook.xml is not an exact match for xl/workbook.xml."""
        data = _make_zip({"sub/xl/workbook.xml": b"<workbook/>"})
        assert detect_format(data, cfg) == "zip"


# ─────────────────────────────────────────────────────────────────────────────
# Item 2: XLSX treated as unsupported_type in zip_expander (not nested_zip)
# ─────────────────────────────────────────────────────────────────────────────

class TestXlsxInExpander:
    def test_xlsx_entry_reported_as_unsupported_type(self, cfg, tmp_path):
        xlsx_data = _make_zip({"xl/workbook.xml": b"<workbook/>"})
        outer = _make_zip({"prices.xlsx": xlsx_data})

        safe, unsupported = expand_zip(outer, cfg, tmp_path)

        reasons = {u.reason for u in unsupported}
        assert "unsupported_type" in reasons
        assert "nested_zip" not in reasons

    def test_xlsx_entry_not_nested_zip(self, cfg, tmp_path):
        xlsx_data = _make_zip({"xl/workbook.xml": b"<workbook/>"})
        outer = _make_zip({"bordereau.xlsx": xlsx_data})

        _, unsupported = expand_zip(outer, cfg, tmp_path)

        xlsx_records = [u for u in unsupported if u.reason == "unsupported_type"]
        assert any(u.original_name == "bordereau.xlsx" for u in xlsx_records)

    def test_xlsx_entry_detected_type_recorded(self, cfg, tmp_path):
        xlsx_data = _make_zip({"xl/workbook.xml": b"<workbook/>"})
        outer = _make_zip({"bordereau.xlsx": xlsx_data})

        _, unsupported = expand_zip(outer, cfg, tmp_path)

        xlsx_records = [u for u in unsupported if u.original_name == "bordereau.xlsx"]
        assert len(xlsx_records) == 1
        assert xlsx_records[0].detected_type == "xlsx"

    def test_xlsx_rejection_does_not_abort_other_entries(self, cfg, tmp_path):
        """An xlsx entry is per-entry; a sibling PDF still appears in safe."""
        xlsx_data = _make_zip({"xl/workbook.xml": b"<workbook/>"})
        pdf_data = b"%PDF-1.4 body"
        outer = _make_zip({"bordereau.xlsx": xlsx_data, "cahier.pdf": pdf_data})

        safe, unsupported = expand_zip(outer, cfg, tmp_path)

        safe_names = [s[1] for s in safe]
        assert "cahier.pdf" in safe_names
        assert any(u.reason == "unsupported_type" for u in unsupported)


# ─────────────────────────────────────────────────────────────────────────────
# Item 3: Junk entries silently skipped
# ─────────────────────────────────────────────────────────────────────────────

class TestJunkEntries:
    def test_directory_entry_skipped(self, cfg, tmp_path):
        data = _make_zip_with_dir("somedir", also={"real.txt": b"content"})

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        # Directory must not appear in safe or unsupported
        safe_names = [s[1] for s in safe]
        unsupported_names = [u.original_name for u in unsupported]
        assert "somedir/" not in safe_names
        assert "somedir/" not in unsupported_names
        # The real file still comes through
        assert "real.txt" in safe_names

    def test_tilde_dollar_entry_skipped(self, cfg, tmp_path):
        data = _make_zip({
            "~$document.docx": b"lock file bytes",
            "real.txt": b"content",
        })

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        safe_names = [s[1] for s in safe]
        unsupported_names = [u.original_name for u in unsupported]
        assert "~$document.docx" not in safe_names
        assert "~$document.docx" not in unsupported_names
        assert "real.txt" in safe_names

    def test_ds_store_skipped(self, cfg, tmp_path):
        data = _make_zip({
            ".DS_Store": b"\x00\x00\x00",
            "real.txt": b"content",
        })

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        safe_names = [s[1] for s in safe]
        unsupported_names = [u.original_name for u in unsupported]
        assert ".DS_Store" not in safe_names
        assert ".DS_Store" not in unsupported_names
        assert "real.txt" in safe_names

    def test_macosx_prefix_entry_skipped(self, cfg, tmp_path):
        data = _make_zip({
            "__MACOSX/._document.pdf": b"\x00\x05",
            "document.pdf": b"%PDF-1.4 real",
        })

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        safe_names = [s[1] for s in safe]
        unsupported_names = [u.original_name for u in unsupported]
        assert "__MACOSX/._document.pdf" not in safe_names
        assert "__MACOSX/._document.pdf" not in unsupported_names
        # The real PDF still comes through
        assert "document.pdf" in safe_names

    def test_nested_ds_store_skipped(self, cfg, tmp_path):
        """A .DS_Store that is inside a subdirectory should also be skipped."""
        data = _make_zip({
            "subdir/.DS_Store": b"\x00\x00",
            "subdir/real.txt": b"content",
        })

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        safe_names = [s[1] for s in safe]
        assert "subdir/.DS_Store" not in safe_names
        assert "subdir/real.txt" in safe_names

    def test_multiple_junk_entries_all_skipped(self, cfg, tmp_path):
        data = _make_zip({
            ".DS_Store": b"\x00",
            "__MACOSX/._hello.pdf": b"\x00",
            "~$temp.docx": b"\x00",
            "real_document.txt": b"real content",
        })

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        safe_names = [s[1] for s in safe]
        unsupported_names = [u.original_name for u in unsupported]
        for junk in [".DS_Store", "__MACOSX/._hello.pdf", "~$temp.docx"]:
            assert junk not in safe_names, f"Junk entry leaked into safe: {junk}"
            assert junk not in unsupported_names, f"Junk entry leaked into unsupported: {junk}"
        assert "real_document.txt" in safe_names

    def test_junk_entries_do_not_count_toward_entry_limit(self, tmp_path):
        """Junk entries should not consume the MAX_ZIP_ENTRIES budget."""
        cfg_tight = Config(MAX_ZIP_ENTRIES=3, MAX_UNZIPPED_MB=200.0)
        # 2 junk + 3 real = would exceed limit if junk counted, but shouldn't
        data = _make_zip({
            ".DS_Store": b"\x00",
            "__MACOSX/._x": b"\x00",
            "a.txt": b"a",
            "b.txt": b"b",
            "c.txt": b"c",
        })

        safe, unsupported = expand_zip(data, cfg_tight, tmp_path)

        safe_names = [s[1] for s in safe]
        # All three real entries should be present (junk didn't eat the budget)
        assert "a.txt" in safe_names
        assert "b.txt" in safe_names
        assert "c.txt" in safe_names
        assert len([u for u in unsupported if u.reason == "entry_count_limit"]) == 0
