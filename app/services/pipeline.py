"""Background ingestion → extraction → verification pipeline for one tender."""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.extraction import extract as default_extract
from app.ingestion import intake
from app.ingestion.errors import ConfigurationError
from app.ingestion.models import Page as IngestPage
from app.db import Page, Requirement, SourceFile, Tender
from app.services.storage import StorageError, copy_source_pdf, tender_dir
from app.verification import verify_requirement, verify_tender_fields
from app.verification.models import VerificationState

logger = logging.getLogger(__name__)

_IMAGE_METHOD = "image"


def _fail(session, tender: Tender, code: str, progress: int = 100) -> None:
    tender.state = "failed"
    tender.error_message = code
    tender.progress = progress
    session.commit()


def _update_progress(session, tender: Tender, state: str, progress: int) -> None:
    tender.state = state
    tender.progress = progress
    session.commit()


def process_tender(
    tender_id: str,
    *,
    config,
    domain,
    session_factory,
    upload_dir: str | Path,
    original_name: str,
    extractor=None,
) -> None:
    """Process a stored tender upload. Failures are recorded on the tender, never raised."""
    extract_fn = extractor or default_extract

    with session_factory() as session:
        tender = session.get(Tender, tender_id)
        if tender is None:
            return
        try:
            upload_path = tender_dir(upload_dir, tender_id) / "upload.bin"
            if not upload_path.is_file():
                _fail(session, tender, "upload_missing")
                return
            data = upload_path.read_bytes()
            _update_progress(session, tender, "reading", 10)

            result = intake(data, original_name, config)
            pages: list[IngestPage] = list(result.pages)
            source_files = list(result.source_files)
            unsupported = [
                {
                    "original_name": item.original_name,
                    "detected_type": item.detected_type,
                    "reason": item.reason,
                }
                for item in result.unsupported
            ]
            tender.unsupported_files = unsupported
            tender.truncated_at_page_limit = bool(result.truncated_at_page_limit)

            stored_file_ids: set[str] = set()
            copy_failed = False
            try:
                for sf in source_files:
                    db_file = SourceFile(
                        id=sf.id,
                        tender_id=tender.id,
                        original_name=sf.original_name,
                        sha256=sf.sha256,
                        type=sf.type,
                        page_count=sf.page_count,
                        status=sf.status,
                        failure_reason=sf.failure_reason,
                        failed_pages=list(sf.failed_pages),
                    )
                    session.add(db_file)
                    stored_file_ids.add(sf.id)
                    if sf.pdf_path is not None and sf.status in ("ok", "partial"):
                        try:
                            copy_source_pdf(
                                result.work_dir or Path(),
                                sf.pdf_path,
                                upload_dir,
                                tender.id,
                                sf.id,
                            )
                        except (StorageError, OSError):
                            copy_failed = True
            finally:
                if result.work_dir is not None:
                    shutil.rmtree(result.work_dir, ignore_errors=True)

            image_pages = 0
            extract_pages: list[IngestPage] = []
            verification_pages: list[IngestPage] = []
            for page in pages:
                method = page.method
                text = page.text or ""
                if method == "native" and not text.strip():
                    method = _IMAGE_METHOD
                    status = "image_only"
                    image_pages += 1
                else:
                    status = "ok"
                clean_page = IngestPage(
                    file_id=page.file_id,
                    num=page.num,
                    method=method,  # type: ignore[arg-type]
                    text=text,
                )
                verification_pages.append(clean_page)
                if status == "ok":
                    extract_pages.append(clean_page)
                session.add(Page(
                    tender_id=tender.id,
                    file_id=page.file_id,
                    num=page.num,
                    method=method,
                    text=text,
                    status=status,
                ))

            failed_files = any(sf.status != "ok" for sf in source_files)
            partial = bool(
                unsupported
                or result.truncated_at_page_limit
                or failed_files
                or image_pages
                or copy_failed
            )
            if not source_files or not pages:
                session.commit()
                _fail(session, tender, "no_usable_content")
                return
            if not extract_pages:
                session.commit()
                _fail(session, tender, "no_extractable_text")
                return

            session.commit()
            _update_progress(session, tender, "extracting", 40)

            try:
                extraction = extract_fn(extract_pages, config)
            except ConfigurationError:
                _fail(session, tender, "llm_configuration_error")
                return
            except Exception:
                logger.exception("Tender %s extraction failed", tender_id)
                _fail(session, tender, "extraction_error")
                return

            tender = session.get(Tender, tender_id)
            if tender is None:
                return
            _update_progress(session, tender, "verifying", 80)

            try:
                verified_tender = verify_tender_fields(
                    extraction.tender_fields, verification_pages
                )
            except Exception:
                logger.exception("Tender %s tender verification failed", tender_id)
                _fail(session, tender, "verification_error")
                return

            fields = extraction.tender_fields
            tender.reference = fields.reference if not _has_conflict(fields, "reference") else None
            tender.maitre_ouvrage = (
                fields.maitre_ouvrage if not _has_conflict(fields, "maitre_ouvrage") else None
            )
            tender.objet = fields.objet if not _has_conflict(fields, "objet") else None
            tender.conflicts = list(fields.conflicts or [])
            tender.criteres_attribution = list(fields.criteres_attribution or [])

            date_field = verified_tender.date_limite
            if date_field is not None:
                tender.date_limite = date_field.valeur
                tender.date_limite_brut = date_field.brut
                tender.date_limite_page = date_field.page
                tender.date_limite_file_id = date_field.file_id
                tender.date_limite_state = date_field.verification_state
            caution = verified_tender.caution_provisoire
            if caution is not None:
                tender.caution_montant = caution.montant
                tender.caution_forme = caution.forme
                tender.caution_brut = caution.brut
                tender.caution_page = caution.page
                tender.caution_file_id = caution.file_id
                tender.caution_state = caution.verification_state

            for req in extraction.requirements:
                verification = verify_requirement(req, verification_pages, config)
                state: VerificationState = verification.state
                session.add(Requirement(
                    tender_id=tender.id,
                    categorie=req.categorie,
                    texte=req.texte,
                    file_id=req.file_id,
                    page=req.page,
                    extrait_source=req.extrait_source,
                    eliminatoire=bool(req.eliminatoire),
                    confiance=float(req.confiance),
                    structured_params=verification.verified_params,
                    verification_state=state,
                ))

            failed_windows = []
            for failure in extraction.failed_windows or []:
                failed_windows.append({
                    "page_start": failure.page_start,
                    "page_end": failure.page_end,
                    "file_id": failure.file_id,
                    "reason": failure.reason,
                    "detail": failure.detail,
                })
            tender.failed_windows = failed_windows
            if failed_windows:
                partial = True
            tender.state = "partial" if partial else "ready"
            tender.progress = 100
            session.commit()
        except Exception:
            session.rollback()
            logger.exception("Tender %s pipeline failed", tender_id)
            tender = session.get(Tender, tender_id)
            if tender is not None:
                _fail(session, tender, "pipeline_error")


def _has_conflict(fields, name: str) -> bool:
    return any(
        isinstance(item, dict) and item.get("field") == name
        for item in (fields.conflicts or [])
    )
