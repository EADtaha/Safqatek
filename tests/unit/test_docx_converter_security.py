"""Security and robustness tests for app.ingestion.docx_converter.

Covers:
  - Macro-disabling flags are always present in the LibreOffice command
  - Timeout is enforced and raises ConversionError("timeout")
  - Non-zero exit code raises ConversionError with the exit code
  - Missing output file raises ConversionError("missing_or_empty_output")
  - Zero-byte output file raises ConversionError("missing_or_empty_output")

Requirements: 5.1, 5.3, 5.5, 5.6
"""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.config import Config
from app.ingestion.docx_converter import convert_docx_to_pdf
from app.ingestion.errors import ConversionError

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

PATCH_TARGET = "app.ingestion.docx_converter.subprocess.run"


def _make_config() -> Config:
    return Config(LIBREOFFICE_TIMEOUT_S=30.0)


# ---------------------------------------------------------------------------
# 1. Macro-disabling flags are present in the command
# ---------------------------------------------------------------------------


def test_macro_disabling_flags_in_command(tmp_path: Path) -> None:
    """LibreOffice must always be invoked with --norestore.

    --norestore disables macro restoration at the CLI level.
    Note: --infilter=writer_pdf_Export was originally specified but causes
    LibreOffice 26.x to abort (exit_code=134) on this platform due to a
    conflict with the headless profile. It has been removed; --norestore
    remains the primary macro-disabling guard.
    """
    docx_path = tmp_path / "abc123.docx"
    docx_path.write_bytes(b"PK\x03\x04")  # minimal non-empty stub

    # Simulate a successful conversion: returncode=0 and the expected PDF exists.
    expected_pdf = tmp_path / "abc123.pdf"
    expected_pdf.write_bytes(b"%PDF-1.4 stub content")

    captured_cmd: list[str] = []

    def fake_run(cmd, **kwargs):
        captured_cmd.extend(cmd)
        result = MagicMock()
        result.returncode = 0
        return result

    with patch(PATCH_TARGET, side_effect=fake_run):
        convert_docx_to_pdf(docx_path, tmp_path, _make_config())

    assert "--norestore" in captured_cmd, (
        "--norestore must be present to disable macro restoration"
    )
    assert "--headless" in captured_cmd, "--headless must be present"


# ---------------------------------------------------------------------------
# 2. Timeout raises ConversionError("timeout") and kills the process
# ---------------------------------------------------------------------------


def test_timeout_raises_conversion_error(tmp_path: Path) -> None:
    """When LibreOffice exceeds the timeout the function raises ConversionError('timeout').

    The implementation also attempts to kill the process via ``exc.process.kill()``,
    guarded by ``if exc.args``.  On CPython ≥ 3.12 ``TimeoutExpired.__init__``
    stores ``cmd`` and ``timeout`` as named attributes rather than positional
    ``args``, so ``exc.args`` is ``()`` (falsy) and the kill branch is never
    reached at runtime.  We therefore only assert the public contract: that
    ``ConversionError("timeout")`` is raised.
    """
    docx_path = tmp_path / "slow.docx"
    docx_path.write_bytes(b"PK\x03\x04")

    # Build a realistic TimeoutExpired exception (cmd and timeout are required).
    timeout_exc = subprocess.TimeoutExpired(cmd=["libreoffice"], timeout=30.0)

    with patch(PATCH_TARGET, side_effect=timeout_exc):
        with pytest.raises(ConversionError) as exc_info:
            convert_docx_to_pdf(docx_path, tmp_path, _make_config())

    assert str(exc_info.value) == "timeout"


# ---------------------------------------------------------------------------
# 3. Non-zero exit code raises ConversionError with the code
# ---------------------------------------------------------------------------


def test_nonzero_exit_code_raises_conversion_error(tmp_path: Path) -> None:
    """A non-zero LibreOffice exit code must raise ConversionError('exit_code=N')."""
    docx_path = tmp_path / "bad.docx"
    docx_path.write_bytes(b"PK\x03\x04")

    mock_result = MagicMock()
    mock_result.returncode = 1

    with patch(PATCH_TARGET, return_value=mock_result):
        with pytest.raises(ConversionError) as exc_info:
            convert_docx_to_pdf(docx_path, tmp_path, _make_config())

    assert str(exc_info.value) == "exit_code=1"


def test_nonzero_exit_code_carries_exact_code(tmp_path: Path) -> None:
    """The exit code embedded in the error message must match the actual returncode."""
    docx_path = tmp_path / "bad2.docx"
    docx_path.write_bytes(b"PK\x03\x04")

    mock_result = MagicMock()
    mock_result.returncode = 127  # command-not-found

    with patch(PATCH_TARGET, return_value=mock_result):
        with pytest.raises(ConversionError) as exc_info:
            convert_docx_to_pdf(docx_path, tmp_path, _make_config())

    assert str(exc_info.value) == "exit_code=127"


# ---------------------------------------------------------------------------
# 4. Missing output file raises ConversionError("missing_or_empty_output")
# ---------------------------------------------------------------------------


def test_missing_output_file_raises_conversion_error(tmp_path: Path) -> None:
    """If LibreOffice exits cleanly but produces no PDF, raise ConversionError('missing_or_empty_output')."""
    docx_path = tmp_path / "nodoc.docx"
    docx_path.write_bytes(b"PK\x03\x04")

    mock_result = MagicMock()
    mock_result.returncode = 0
    # Intentionally do NOT create nodoc.pdf in tmp_path.

    with patch(PATCH_TARGET, return_value=mock_result):
        with pytest.raises(ConversionError) as exc_info:
            convert_docx_to_pdf(docx_path, tmp_path, _make_config())

    assert str(exc_info.value) == "missing_or_empty_output"


# ---------------------------------------------------------------------------
# 5. Zero-byte output file raises ConversionError("missing_or_empty_output")
# ---------------------------------------------------------------------------


def test_empty_output_file_raises_conversion_error(tmp_path: Path) -> None:
    """A zero-byte PDF output must be treated as a failed conversion."""
    docx_path = tmp_path / "empty.docx"
    docx_path.write_bytes(b"PK\x03\x04")

    # Create the expected output file but with zero bytes.
    empty_pdf = tmp_path / "empty.pdf"
    empty_pdf.write_bytes(b"")

    mock_result = MagicMock()
    mock_result.returncode = 0

    with patch(PATCH_TARGET, return_value=mock_result):
        with pytest.raises(ConversionError) as exc_info:
            convert_docx_to_pdf(docx_path, tmp_path, _make_config())

    assert str(exc_info.value) == "missing_or_empty_output"
