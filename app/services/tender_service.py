"""Tender upload lifecycle and purge helpers shared by API and UI."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SourceFile, Tender
from app.services.storage import StorageError, delete_tender_files, store_upload

ACTIVE_STATES = frozenset({"queued", "reading", "ocr", "extracting", "verifying"})


class UploadError(RuntimeError):
    """Upload could not be stored (message is user-facing French)."""


def create_uploaded_tender(
    session: Session, upload_dir: str | Path, original_name: str, data: bytes
) -> Tender:
    if not data:
        raise UploadError("Fichier vide.")
    tender = Tender(state="queued", progress=0)
    session.add(tender)
    session.commit()
    try:
        store_upload(upload_dir, tender.id, data)
    except (StorageError, OSError) as exc:
        session.delete(tender)
        session.commit()
        raise UploadError("Échec de l'enregistrement du fichier.") from exc
    return tender


def list_tenders(session: Session) -> list[Tender]:
    return list(
        session.execute(
            select(Tender).order_by(Tender.created_at.desc(), Tender.id.desc())
        ).scalars().all()
    )


def list_source_files(session: Session, tender_id: str) -> list[SourceFile]:
    return list(
        session.execute(
            select(SourceFile)
            .where(SourceFile.tender_id == tender_id)
            .order_by(SourceFile.original_name.asc(), SourceFile.id.asc())
        ).scalars().all()
    )


def delete_tender(session: Session, upload_dir: str | Path, tender: Tender) -> None:
    try:
        delete_tender_files(upload_dir, tender.id)
    except (StorageError, OSError):
        pass
    session.delete(tender)
    session.commit()


def is_active_state(state: str | None) -> bool:
    return state in ACTIVE_STATES


class UploadTooLarge(UploadError):
    """Upload exceeds the configured maximum size."""


async def read_upload_limited(file, max_bytes: int) -> bytes:
    """Read an UploadFile in chunks, aborting above *max_bytes*."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise UploadTooLarge("Fichier trop volumineux.")
        chunks.append(chunk)
    return b"".join(chunks)
