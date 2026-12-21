"""LibreOffice headless DOCX → PDF converter.

Runs LibreOffice in a fully isolated, ephemeral user profile directory so that
no state bleeds between conversions. The original DOCX filename never appears
in any path: callers must supply a UUID-named `docx_path`.

SECURITY NOTE — OS-level network isolation (Linux namespaces, Docker network
policy) is a deployment responsibility and is NOT enforced by this module.
Ensure the LibreOffice subprocess runs without network access in production.
"""

import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

from app.config import Config
from app.ingestion.errors import ConversionError


def convert_docx_to_pdf(
    docx_path: Path,
    output_dir: Path,
    config: Config,
) -> Path:
    """Convert *docx_path* to PDF and return the resulting PDF path.

    Parameters
    ----------
    docx_path:
        Path to the source DOCX file. The stem of this path is used to derive
        the output filename that LibreOffice will produce, so callers must
        supply a UUID-hex-named file (no original filename in the path).
    output_dir:
        Directory into which LibreOffice writes the output PDF.
    config:
        Application configuration providing ``LIBREOFFICE_TIMEOUT_S``.

    Returns
    -------
    Path
        Absolute path of the generated PDF inside *output_dir*.

    Raises
    ------
    ConversionError
        ``"timeout"`` — LibreOffice did not finish within the configured limit.
        ``"exit_code=N"`` — LibreOffice exited with a non-zero status code.
        ``"missing_or_empty_output"`` — the expected PDF was not created or is
        zero bytes.
    """
    # Create an isolated, ephemeral LibreOffice user-profile directory.
    # Using a UUID keeps the original DOCX filename out of all intermediate paths.
    isolated_profile_dir = output_dir / uuid4().hex
    isolated_profile_dir.mkdir(parents=True, exist_ok=True)

    try:
        cmd = [
            "libreoffice",
            "--headless",
            "--norestore",
            "--nofirststartwizard",
            "--convert-to", "pdf",
            "--outdir", str(output_dir),
            str(docx_path),
        ]

        # Set HOME to the isolated profile so LibreOffice never reads or writes
        # the real user home directory.  DISPLAY is intentionally not set —
        # the process must remain fully headless.
        env = {**os.environ, "HOME": str(isolated_profile_dir)}

        try:
            proc = subprocess.run(
                cmd,
                env=env,
                timeout=config.LIBREOFFICE_TIMEOUT_S,
                capture_output=True,
            )
        except subprocess.TimeoutExpired as exc:
            # Kill the process to avoid zombies; then surface the error.
            # On Python ≥ 3.12 exc.process is always set, so the guard is gone.
            try:
                exc.process.kill()  # type: ignore[union-attr]
            except Exception:
                pass
            raise ConversionError("timeout") from exc

        if proc.returncode != 0:
            raise ConversionError(f"exit_code={proc.returncode}")

        # LibreOffice names the output file after the input stem.
        expected_pdf = output_dir / (docx_path.stem + ".pdf")
        if not expected_pdf.exists() or expected_pdf.stat().st_size == 0:
            raise ConversionError("missing_or_empty_output")

        return expected_pdf

    finally:
        # Always remove the ephemeral profile directory regardless of outcome.
        shutil.rmtree(isolated_profile_dir, ignore_errors=True)
