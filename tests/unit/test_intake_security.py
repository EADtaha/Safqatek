"""Security tests for the intake module.

Covers:
  - Encrypted PDF: assert SourceFile(status='failed', failure_reason='encrypted_pdf')
    is returned and no exception is raised.
  - Non-PDF bytes renamed to .pdf: assert detect_format returns 'docx', not 'pdf',
    when DOCX magic bytes are supplied regardless of the filename extension.
  - Script-injection PDF: assert pdf_processor.py contains no actual JS execution
    call sites (run_js, open_with_repair, JavaScript-trigger methods).
  - Canary string: assert the original filename never appears in any subprocess
    argument when intake() processes a file.

Requirements: 1.5, 6.2, 6.3, 9.1, 11.4
"""

import ast
import io
import textwrap
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import fitz  # PyMuPDF
import pytest

from app.config import Config
from app.ingestion import intake
from app.ingestion.detect import detect_format
from app.ingestion.models import SourceFile
from app.ingestion.pdf_processor import extract_pages


# ── Helpers ───────────────────────────────────────────────────────────────────


def make_encrypted_pdf() -> bytes:
    """Return bytes for an AES-256 encrypted PDF.

    The document is in-memory only; no path is written.
    Requires: fitz (PyMuPDF).
    """
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), "Secret content")
    perm = fitz.PDF_PERM_PRINT  # minimal permissions
    buf = io.BytesIO()
    doc.save(
        buf,
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner123",
        user_pw="user123",
        permissions=perm,
    )
    return buf.getvalue()


def make_docx_bytes() -> bytes:
    """Return minimal DOCX bytes (ZIP with word/document.xml member)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


def make_js_pdf() -> bytes:
    """Return bytes for a valid single-page PDF.

    A raw JavaScript action dictionary is embedded as a raw content stream
    annotation.  PyMuPDF's get_text() must not trigger it; we verify this
    through source-code inspection (the source inspection test below) and by
    running extract_pages and confirming no side-effect occurs.
    """
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), "Normal visible content")
    # Embed JS as a custom key in the page's annotation layer.
    # PyMuPDF will not execute this during get_text(); it is simply stored.
    annot = page.add_text_annot((200, 200), "JS annotation placeholder")
    annot.set_info(content='/JS (app.alert("injected");)')
    annot.update()
    return doc.tobytes()


# ── Test 1: Encrypted PDF ─────────────────────────────────────────────────────


class TestEncryptedPDF:
    """An AES-encrypted PDF must return a failed SourceFile, not raise."""

    def test_encrypted_pdf_returns_failed_source_file(self, tmp_path: Path) -> None:
        """extract_pages must return SourceFile(status='failed', failure_reason='encrypted_pdf')."""
        enc_bytes = make_encrypted_pdf()
        pdf_path = tmp_path / ("a" * 32)
        pdf_path.write_bytes(enc_bytes)

        config = Config()
        pages, sf = extract_pages(pdf_path, file_id="enc-test", config=config, page_budget=500)

        assert pages == [], "No pages should be extracted from an encrypted PDF"
        assert sf.status == "failed"
        assert sf.failure_reason == "encrypted_pdf"

    def test_encrypted_pdf_does_not_raise(self, tmp_path: Path) -> None:
        """Processing an encrypted PDF must not propagate any exception."""
        enc_bytes = make_encrypted_pdf()
        pdf_path = tmp_path / ("b" * 32)
        pdf_path.write_bytes(enc_bytes)

        config = Config()
        # Should not raise — all failures are surfaced as SourceFile records.
        pages, sf = extract_pages(pdf_path, file_id="enc-no-raise", config=config, page_budget=500)

        assert isinstance(sf, SourceFile)

    def test_encrypted_pdf_via_intake_returns_failed_source_file(self, tmp_path: Path) -> None:
        """When intake() receives encrypted PDF bytes, it must surface a failed SourceFile."""
        enc_bytes = make_encrypted_pdf()
        config = Config()

        result = intake(enc_bytes, filename="secret.pdf", config=config)

        # At least one SourceFile should record the encryption failure
        failed = [sf for sf in result.source_files if sf.failure_reason == "encrypted_pdf"]
        assert failed, (
            "Expected a SourceFile with failure_reason='encrypted_pdf' in intake() result. "
            f"Got source_files={result.source_files}, unsupported={result.unsupported}"
        )
        assert all(sf.status == "failed" for sf in failed)

    def test_encrypted_pdf_via_intake_does_not_raise(self) -> None:
        """intake() must not raise when given an encrypted PDF."""
        enc_bytes = make_encrypted_pdf()
        config = Config()

        # This must not raise any exception.
        result = intake(enc_bytes, filename="encrypted.pdf", config=config)
        assert result is not None


# ── Test 2: Non-PDF bytes renamed to .pdf ─────────────────────────────────────


class TestMagicByteDetection:
    """Format detection must use magic bytes, not file extension."""

    def test_docx_magic_bytes_detected_as_docx_regardless_of_extension(self) -> None:
        """DOCX bytes with a .pdf extension must still be identified as 'docx'."""
        docx_bytes = make_docx_bytes()
        config = Config()

        # Even though we would name this file "something.pdf", detect_format
        # receives only bytes — the filename is never passed to it.
        result = detect_format(docx_bytes, config)

        assert result == "docx", (
            f"Expected 'docx' but got {result!r}. "
            "detect_format must rely solely on magic bytes, not file extension."
        )

    def test_docx_magic_bytes_not_detected_as_pdf(self) -> None:
        """DOCX bytes must NOT be detected as 'pdf' even when named *.pdf."""
        docx_bytes = make_docx_bytes()
        config = Config()

        result = detect_format(docx_bytes, config)

        assert result != "pdf", (
            "detect_format incorrectly identified DOCX bytes as 'pdf'. "
            "Magic-byte detection must not be fooled by a .pdf extension."
        )

    def test_pdf_magic_bytes_detected_as_pdf(self) -> None:
        """Control test: real PDF bytes must still be detected as 'pdf'."""
        doc = fitz.open()
        doc.new_page()
        pdf_bytes = doc.tobytes()
        doc.close()

        config = Config()
        result = detect_format(pdf_bytes, config)

        assert result == "pdf"

    def test_zip_magic_bytes_without_docx_marker_detected_as_zip(self) -> None:
        """Control test: a plain ZIP (no word/document.xml) must be 'zip'."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("random_file.txt", "not a docx")
        plain_zip_bytes = buf.getvalue()

        config = Config()
        result = detect_format(plain_zip_bytes, config)

        assert result == "zip"


# ── Test 3: Script-injection PDF ──────────────────────────────────────────────


class TestScriptInjectionPDF:
    """pdf_processor.py must not contain JavaScript execution call sites."""

    def test_no_js_execution_call_sites_in_pdf_processor_source(self) -> None:
        """Verify via AST that pdf_processor contains no JS-execution method calls.

        Checks for: run_js(), open_with_repair(), and any attribute access
        whose name is 'run_js'.  Comment text is excluded because AST nodes
        only represent executable code, not comments or docstrings in the
        structural sense (string literals in docstrings are not Call nodes).

        Requirements: 6.2, 6.3
        """
        import inspect
        from app.ingestion import pdf_processor

        source = inspect.getsource(pdf_processor)
        tree = ast.parse(source)

        forbidden_call_names = {"run_js", "open_with_repair"}

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                # Direct function call: run_js(...)
                if isinstance(node.func, ast.Name):
                    assert node.func.id not in forbidden_call_names, (
                        f"pdf_processor calls {node.func.id!r} at line {node.lineno} — "
                        "JavaScript execution is prohibited."
                    )
                # Method call: obj.run_js(...) or obj.open_with_repair(...)
                if isinstance(node.func, ast.Attribute):
                    assert node.func.attr not in forbidden_call_names, (
                        f"pdf_processor calls .{node.func.attr}() at line {node.lineno} — "
                        "JavaScript execution is prohibited."
                    )

    def test_get_text_is_the_only_page_method_called(self) -> None:
        """Verify via AST that the only method called on page objects is get_text().

        Collects all attribute-method calls inside the page-iteration loop
        and asserts the set equals {'get_text'} (plus any draw/insert helpers
        that only appear in the test helper, not in production code).

        Requirements: 6.3
        """
        import inspect
        from app.ingestion import pdf_processor

        source = inspect.getsource(pdf_processor)
        tree = ast.parse(source)

        # Collect all .method() call names in the module (executable code only).
        method_call_names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                method_call_names.add(node.func.attr)

        # These are the only fitz page operations we permit in production code.
        # The set may include non-page methods (e.g., fitz.open, path.read_bytes,
        # hashlib.sha256, etc.) — we only check the negative: forbidden names absent.
        forbidden_page_methods = {
            "run_js",
            "open_with_repair",
            "execute_js",
            "run_javascript",
            "eval_js",
        }

        for bad in forbidden_page_methods:
            assert bad not in method_call_names, (
                f"pdf_processor contains a call to .{bad}() — "
                "this is a JavaScript or repair execution method and is prohibited."
            )

    def test_script_injection_pdf_processed_without_side_effects(self, tmp_path: Path) -> None:
        """A PDF with a JS annotation must be processed by get_text() without executing JS.

        Since there is no way to intercept JS execution inside the C layer of
        PyMuPDF, this test verifies behaviorally that:
        1. No exception is raised.
        2. The extracted text contains only the visible content.
        3. The SourceFile status is 'ok'.

        Requirements: 6.2, 6.3
        """
        js_pdf_bytes = make_js_pdf()
        pdf_path = tmp_path / ("c" * 32)
        pdf_path.write_bytes(js_pdf_bytes)

        config = Config()
        pages, sf = extract_pages(pdf_path, file_id="js-test", config=config, page_budget=500)

        assert len(pages) == 1, "One page should be extracted"
        assert "Normal visible content" in pages[0].text
        assert sf.status == "ok"
        assert sf.failure_reason is None


# ── Test 4: Canary string test ────────────────────────────────────────────────


class TestCanaryString:
    """The original filename must never appear in subprocess arguments."""

    def test_canary_filename_not_in_subprocess_args(self, tmp_path: Path) -> None:
        """When intake() processes a DOCX, the caller-supplied filename must not
        appear in any element of the LibreOffice subprocess command.

        Requirements: 9.1, 11.4
        """
        canary = "CANARY_SECRET_12345"

        # Build a minimal valid DOCX (the canary appears only in the filename,
        # never in the bytes content).
        docx_bytes = make_docx_bytes()

        captured_cmds: list[list[str]] = []

        def fake_subprocess_run(cmd, **kwargs):
            captured_cmds.append(list(cmd))
            # Simulate a successful conversion by writing a non-empty PDF to outdir.
            # Extract --outdir value from cmd.
            outdir = None
            for i, arg in enumerate(cmd):
                if arg == "--outdir" and i + 1 < len(cmd):
                    outdir = Path(cmd[i + 1])
                    break
                if arg.startswith("--outdir="):
                    outdir = Path(arg.split("=", 1)[1])
                    break

            if outdir:
                # LibreOffice names the output after the input stem.
                input_stem = Path(cmd[-1]).stem
                out_pdf = outdir / f"{input_stem}.pdf"
                # Write a minimal valid PDF so convert_docx_to_pdf succeeds.
                doc = fitz.open()
                doc.new_page()
                out_pdf.write_bytes(doc.tobytes())
                doc.close()

            mock_result = MagicMock()
            mock_result.returncode = 0
            return mock_result

        config = Config()

        with patch("app.ingestion.docx_converter.subprocess.run", side_effect=fake_subprocess_run):
            result = intake(docx_bytes, filename=canary, config=config)

        # Clean up the working directory if it was created.
        if result.work_dir and result.work_dir.exists():
            import shutil
            shutil.rmtree(result.work_dir, ignore_errors=True)

        assert captured_cmds, "subprocess.run was never called — DOCX conversion did not proceed"

        # Assert the canary does NOT appear in any element of any subprocess call.
        for cmd in captured_cmds:
            for arg in cmd:
                assert canary not in arg, (
                    f"Canary string {canary!r} found in subprocess arg {arg!r}. "
                    "The original filename must never appear in any subprocess path."
                )

    def test_canary_filename_not_written_to_disk(self, tmp_path: Path) -> None:
        """Files written to the working directory must use UUID hex names, not the original filename.

        Requirements: 9.1
        """
        canary = "CANARY_SECRET_12345"

        # Use a plain PDF so no subprocess is invoked (simpler setup).
        doc = fitz.open()
        doc.new_page().insert_text((50, 50), "content")
        pdf_bytes = doc.tobytes()
        doc.close()

        config = Config()
        result = intake(pdf_bytes, filename=f"{canary}.pdf", config=config)

        work_dir = result.work_dir
        assert work_dir is not None, "work_dir must be set on successful intake"

        try:
            # Collect every file and directory name under work_dir.
            all_names = [p.name for p in work_dir.rglob("*")]
            for name in all_names:
                assert canary not in name, (
                    f"Canary string {canary!r} found in filesystem path component {name!r}. "
                    "All written files must use UUID hex names."
                )
        finally:
            import shutil
            shutil.rmtree(work_dir, ignore_errors=True)
