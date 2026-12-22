"""Safe storage helpers for uploads and source-page rendering.

All paths are derived from generated UUID identifiers, never from client
filenames. Files live outside ``static/`` and are deleted with their tender.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import fitz

_ID_RE = re.compile(r"^[0-9a-f]{32}$")


class StorageError(ValueError):
    """Invalid storage identifier or missing source file."""


def _check_id(value: str, label: str = "identifiant") -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise StorageError(f"{label} invalide.")
    return value


def tender_dir(upload_dir: str | Path, tender_id: str) -> Path:
    _check_id(tender_id, "identifiant de dossier")
    return Path(upload_dir).resolve() / tender_id


def store_upload(upload_dir: str | Path, tender_id: str, data: bytes) -> Path:
    directory = tender_dir(upload_dir, tender_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "upload.bin"
    path.write_bytes(data)
    return path


def delete_upload(upload_dir: str | Path, tender_id: str) -> None:
    directory = tender_dir(upload_dir, tender_id)
    if directory.exists():
        shutil.rmtree(directory, ignore_errors=True)


def delete_tender_files(upload_dir: str | Path, tender_id: str) -> None:
    delete_upload(upload_dir, tender_id)


def copy_source_pdf(
    work_dir: str | Path,
    pdf_path: str | Path,
    upload_dir: str | Path,
    tender_id: str,
    file_id: str,
) -> Path:
    """Copy an ingested PDF into the tender's private directory."""
    _check_id(tender_id, "identifiant de dossier")
    _check_id(file_id, "identifiant de fichier")
    source = Path(pdf_path).resolve()
    root = Path(work_dir).resolve()
    if not source.is_relative_to(root):
        raise StorageError("Chemin source hors du dossier de travail.")
    if source.suffix.lower() != ".pdf" or not source.is_file():
        raise StorageError("PDF source introuvable.")
    destination = tender_dir(upload_dir, tender_id) / "files" / f"{file_id}.pdf"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    return destination


def source_pdf_path(upload_dir: str | Path, tender_id: str, file_id: str) -> Path:
    _check_id(tender_id, "identifiant de dossier")
    _check_id(file_id, "identifiant de fichier")
    return tender_dir(upload_dir, tender_id) / "files" / f"{file_id}.pdf"


def render_page_png(
    upload_dir: str | Path,
    tender_id: str,
    file_id: str,
    page_num: int,
    config,
) -> bytes:
    """Render one source page to PNG with bounded pixel size."""
    if isinstance(page_num, bool) or not isinstance(page_num, int) or page_num < 1:
        raise StorageError("Numéro de page invalide.")
    path = source_pdf_path(upload_dir, tender_id, file_id)
    if not path.is_file():
        raise StorageError("Source PDF introuvable.")
    try:
        document = fitz.open(str(path))
    except Exception as exc:
        raise StorageError("PDF source illisible.") from exc
    try:
        if document.is_encrypted:
            raise StorageError("PDF source chiffré.")
        if page_num > len(document):
            raise StorageError("Page hors limites.")
        page = document[page_num - 1]
        width = max(float(page.rect.width), 1.0)
        height = max(float(page.rect.height), 1.0)
        zoom = float(getattr(config, "PAGE_IMAGE_DPI", 120)) / 72.0
        max_pixels = int(getattr(config, "PAGE_IMAGE_MAX_PIXELS", 4_000_000))
        if width * zoom * height * zoom > max_pixels > 0:
            zoom = (max_pixels / (width * height)) ** 0.5
        pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return pixmap.tobytes("png")
    finally:
        document.close()
