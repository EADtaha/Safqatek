"""Tender routes: upload, status, requirements, checks, matrix, gaps, source pages, delete."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_session, validate_id
from app.api.errors import ApiError
from app.db import (
    Check as DBCheck,
    CompanyProfile,
    Page as DBPage,
    Requirement as DBRequirement,
    SourceFile,
    Tender,
)
from app.export import ExportError, build_export_report
from app.outline import OutlineError
from app.services.analysis_service import (
    build_gaps,
    build_matrix,
    json_safe,
    latest_run,
    run_checks,
)
from app.services.outline_service import run_outline
from app.services.pipeline import process_tender
from app.services.storage import (
    StorageError,
    render_page_png,
)
from app.services.tender_service import (
    UploadError,
    create_uploaded_tender,
    delete_tender as purge_tender,
    is_active_state,
)

router = APIRouter()


async def _read_upload_limited(file: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ApiError(413, "upload_too_large", "Fichier trop volumineux.")
        chunks.append(chunk)
    return b"".join(chunks)


def _get_tender(session: Session, tender_id: str) -> Tender:
    tender_id = validate_id(tender_id, "dossier")
    tender = session.get(Tender, tender_id)
    if tender is None:
        raise ApiError(404, "not_found", "Dossier introuvable.")
    return tender


@router.post("/tenders", status_code=202)
async def upload_tender(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    config = request.app.state.config
    data = await _read_upload_limited(file, int(config.MAX_UPLOAD_MB * 1_048_576))
    if not data:
        raise ApiError(422, "empty_upload", "Fichier vide.")

    original_name = (file.filename or "sans_nom").strip()[:255] or "sans_nom"
    try:
        tender = create_uploaded_tender(
            session, request.app.state.upload_dir, original_name, data
        )
    except UploadError as exc:
        code = "empty_upload" if str(exc) == "Fichier vide." else "storage_error"
        raise ApiError(422 if code == "empty_upload" else 500, code, str(exc)) from exc

    background_tasks.add_task(
        process_tender,
        tender.id,
        config=config,
        domain=request.app.state.domain,
        session_factory=request.app.state.session_factory,
        upload_dir=request.app.state.upload_dir,
        original_name=original_name,
        extractor=request.app.state.extractor,
    )
    return JSONResponse(
        status_code=202,
        content={"tender_id": tender.id, "state": "queued"},
    )


@router.get("/tenders/{tender_id}/status")
def tender_status(
    tender_id: str,
    session: Session = Depends(get_session),
):
    tender = _get_tender(session, tender_id)
    files = session.execute(
        select(SourceFile).where(SourceFile.tender_id == tender.id)
    ).scalars().all()
    image_pages = session.execute(
        select(DBPage).where(
            DBPage.tender_id == tender.id, DBPage.status == "image_only"
        )
    ).scalars().all()
    failed_pages = [
        {
            "file_id": sf.id,
            "original_name": sf.original_name,
            "pages": list(sf.failed_pages or []),
            "failure_reason": sf.failure_reason,
            "status": sf.status,
        }
        for sf in files
        if sf.failed_pages or sf.status == "failed"
    ]
    return json_safe({
        "tender_id": tender.id,
        "state": tender.state,
        "step": tender.state,
        "percent": tender.progress,
        "partial": tender.state == "partial",
        "error_message": tender.error_message,
        "truncated_at_page_limit": bool(tender.truncated_at_page_limit),
        "failed_pages": failed_pages,
        "failed_windows": list(tender.failed_windows or []),
        "unsupported_files": list(tender.unsupported_files or []),
        "image_only_pages": len(image_pages),
        "files": [
            {
                "id": sf.id,
                "original_name": sf.original_name,
                "type": sf.type,
                "page_count": sf.page_count,
                "status": sf.status,
                "failure_reason": sf.failure_reason,
                "failed_pages": list(sf.failed_pages or []),
            }
            for sf in files
        ],
    })


@router.get("/tenders/{tender_id}/requirements")
def tender_requirements(
    tender_id: str,
    session: Session = Depends(get_session),
):
    tender = _get_tender(session, tender_id)
    rows = session.execute(
        select(DBRequirement)
        .where(DBRequirement.tender_id == tender.id)
        .order_by(DBRequirement.file_id.asc(), DBRequirement.page.asc(), DBRequirement.id.asc())
    ).scalars().all()
    return json_safe({
        "tender_id": tender.id,
        "state": tender.state,
        "partial": tender.state == "partial",
        "requirements": [
            {
                "id": req.id,
                "categorie": req.categorie,
                "texte": req.texte,
                "eliminatoire": bool(req.eliminatoire),
                "confiance": float(req.confiance),
                "verification_state": req.verification_state,
                "structured_params": req.structured_params or {},
                "source": {
                    "file_id": req.file_id,
                    "page": req.page,
                    "extrait": req.extrait_source,
                },
            }
            for req in rows
        ],
    })


@router.post("/tenders/{tender_id}/check")
def check_tender(
    tender_id: str,
    request: Request,
    profile_id: str = Query(...),
    session: Session = Depends(get_session),
):
    tender = _get_tender(session, tender_id)
    profile_id = validate_id(profile_id, "profil")
    profile = session.get(CompanyProfile, profile_id)
    if profile is None:
        raise ApiError(404, "not_found", "Profil introuvable.")
    if is_active_state(tender.state):
        raise ApiError(409, "not_ready", "Analyse du dossier en cours.")
    if tender.state == "failed":
        raise ApiError(409, "tender_failed", "Le dossier n'a pas pu être analysé.")
    info = run_checks(
        session,
        tender,
        profile,
        request.app.state.config,
        request.app.state.domain,
    )
    count = session.execute(
        select(DBCheck).where(DBCheck.run_id == info.run_id)
    ).scalars().all()
    return json_safe({
        "tender_id": tender.id,
        "profile_id": info.profile_id,
        "run_id": info.run_id,
        "state": tender.state,
        "checks_count": len(count),
    })


def _resolve_run(
    session: Session,
    tender: Tender,
    profile_id: str | None,
) -> tuple[CompanyProfile, "object"]:
    if profile_id is not None:
        profile_id = validate_id(profile_id, "profil")
        profile = session.get(CompanyProfile, profile_id)
        if profile is None:
            raise ApiError(404, "not_found", "Profil introuvable.")
        run = latest_run(session, tender, profile.id)
    else:
        run = latest_run(session, tender)
        profile = session.get(CompanyProfile, run.profile_id) if run else None
    if run is None or profile is None:
        raise ApiError(409, "not_checked", "Aucune vérification n'a encore été lancée.")
    return profile, run


def _resolve_matrix(
    request: Request,
    session: Session,
    tender_id: str,
    profile_id: str | None,
) -> dict:
    tender = _get_tender(session, tender_id)
    profile, run = _resolve_run(session, tender, profile_id)
    return build_matrix(
        session,
        tender,
        profile,
        run,
        request.app.state.config,
        request.app.state.domain,
    )


@router.post("/tenders/{tender_id}/outline")
def tender_outline(
    tender_id: str,
    request: Request,
    profile_id: str | None = Query(default=None),
    session: Session = Depends(get_session),
):
    tender = _get_tender(session, tender_id)
    if is_active_state(tender.state):
        raise ApiError(409, "not_ready", "Analyse du dossier en cours.")
    if tender.state == "failed":
        raise ApiError(409, "tender_failed", "Le dossier n'a pas pu être analysé.")
    if profile_id is not None:
        profile_id = validate_id(profile_id, "profil")
        profile = session.get(CompanyProfile, profile_id)
        if profile is None:
            raise ApiError(404, "not_found", "Profil introuvable.")
    else:
        run = latest_run(session, tender)
        profile = session.get(CompanyProfile, run.profile_id) if run else None
    if profile is None:
        raise ApiError(422, "profile_required", "Profil requis pour générer le plan.")
    try:
        result = run_outline(
            session,
            tender,
            profile,
            request.app.state.config,
            llm_call=request.app.state.outline_llm,
        )
    except OutlineError as exc:
        message = str(exc)
        if "Clé API" in message:
            raise ApiError(503, "llm_configuration_error", message) from exc
        raise ApiError(502, "outline_failed", message) from exc
    return json_safe({
        "tender_id": tender.id,
        "profile_id": profile.id,
        "outline": result,
    })


@router.get("/tenders/{tender_id}/export")
def export_tender(
    tender_id: str,
    request: Request,
    format: str = Query(...),
    profile_id: str | None = Query(default=None),
    session: Session = Depends(get_session),
):
    if format != "pdf":
        raise ApiError(422, "unsupported_format", "Format d'export non pris en charge (pdf uniquement).")
    tender = _get_tender(session, tender_id)
    profile, run = _resolve_run(session, tender, profile_id)
    try:
        pdf = build_export_report(
            session,
            tender,
            profile,
            run,
            request.app.state.config,
            request.app.state.domain,
            request.app.state.upload_dir,
        )
    except ExportError as exc:
        raise ApiError(500, "export_failed", str(exc)) from exc
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="safqatek-{tender.id[:8]}.pdf"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/tenders/{tender_id}/matrix")
def tender_matrix(
    tender_id: str,
    request: Request,
    profile_id: str | None = Query(default=None),
    session: Session = Depends(get_session),
):
    return JSONResponse(_resolve_matrix(request, session, tender_id, profile_id))


@router.get("/tenders/{tender_id}/gaps")
def tender_gaps(
    tender_id: str,
    request: Request,
    profile_id: str | None = Query(default=None),
    session: Session = Depends(get_session),
):
    matrix = _resolve_matrix(request, session, tender_id, profile_id)
    return JSONResponse(build_gaps(matrix))


@router.get("/tenders/{tender_id}/files/{file_id}/page/{page_num}")
def source_page_image(
    tender_id: str,
    file_id: str,
    page_num: int,
    request: Request,
    session: Session = Depends(get_session),
):
    tender = _get_tender(session, tender_id)
    file_id = validate_id(file_id, "fichier")
    source_file = session.get(SourceFile, file_id)
    if source_file is None or source_file.tender_id != tender.id:
        raise ApiError(404, "not_found", "Fichier introuvable.")
    if page_num < 1 or page_num > source_file.page_count:
        raise ApiError(404, "page_not_found", "Page introuvable.")
    try:
        png = render_page_png(
            request.app.state.upload_dir,
            tender.id,
            source_file.id,
            page_num,
            request.app.state.config,
        )
    except StorageError as exc:
        raise ApiError(404, "source_unavailable", str(exc)) from exc
    return Response(
        content=png,
        media_type="image/png",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/tenders/{tender_id}", status_code=204)
def delete_tender(
    tender_id: str,
    request: Request,
    session: Session = Depends(get_session),
):
    tender = _get_tender(session, tender_id)
    purge_tender(session, request.app.state.upload_dir, tender)
    return Response(status_code=204)
