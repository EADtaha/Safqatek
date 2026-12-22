"""French HTMX/Jinja2 UI routes (steering §12).

Routes stay thin: persistence, rules, pipeline and export live in services.
State-changing requests require a valid CSRF token.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.db import Check as DBCheck
from app.db import CompanyProfile, Page as DBPage, SourceFile, Tender
from app.outline import OutlineError
from app.review import ReviewError
from app.services.analysis_service import (
    apply_review,
    build_gaps,
    build_matrix,
    latest_run,
    run_checks,
)
from app.services.outline_service import run_outline
from app.services.pipeline import process_tender
from app.services.profile_service import (
    create_profile,
    list_profiles,
    profile_json,
)
from app.services.review_values import prepare_review_value
from app.services.storage import StorageError, render_page_png
from app.services.tender_service import (
    UploadError,
    UploadTooLarge,
    create_uploaded_tender,
    delete_tender as purge_tender,
    is_active_state,
    list_source_files,
    list_tenders,
    read_upload_limited,
)
from app.ui.csrf import get_csrf, verify_csrf
from app.ui.errors import UiError
from app.ui.forms import parse_profile_form
from app.ui.presenters import (
    PAGE_METHOD_LABELS,
    PAGE_STATUS_LABELS,
    build_status,
    decorate_matrix,
    state_info,
)
from app.ui.templating import render

router = APIRouter(prefix="/ui")

_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _check_id(value: str, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise UiError(404, f"{label} introuvable.")
    return value


def _get_tender(session: Session, tender_id: str) -> Tender:
    _check_id(tender_id, "Dossier")
    tender = session.get(Tender, tender_id)
    if tender is None:
        raise UiError(404, "Dossier introuvable.")
    return tender


def _get_profile(session: Session, profile_id: str) -> CompanyProfile:
    _check_id(profile_id, "Profil")
    profile = session.get(CompanyProfile, profile_id)
    if profile is None:
        raise UiError(404, "Profil introuvable.")
    return profile


def _detail_redirect(tender_id: str, profile_id: str | None = None) -> RedirectResponse:
    url = f"/ui/tenders/{tender_id}"
    if profile_id:
        url += f"?profile_id={profile_id}"
    return RedirectResponse(url=url, status_code=303)


# ── Home ───────────────────────────────────────────────────────────────────────

@router.get("")
@router.get("/")
def ui_index(
    request: Request,
    session: Session = Depends(get_session),
    csrf: str = Depends(get_csrf),
):
    profiles = [_profile_card(p) for p in list_profiles(session)]
    tenders = []
    for tender in list_tenders(session):
        info = state_info(tender.state)
        tenders.append({
            "id": tender.id,
            "short_id": tender.id[:8],
            "created_at": tender.created_at,
            "state": info,
        })
    return render(request, "index.html", {
        "profiles": profiles,
        "tenders": tenders,
    })


def _profile_card(profile: CompanyProfile) -> dict:
    return {
        "id": profile.id,
        "raison_sociale": profile.raison_sociale,
        "forme_juridique": profile.forme_juridique,
        "effectif": profile.effectif,
        "profil_test": bool(profile.profil_test),
    }


# ── Profiles ───────────────────────────────────────────────────────────────────

@router.get("/profiles/new")
def ui_profile_new(
    request: Request,
    csrf: str = Depends(get_csrf),
):
    return render(request, "profiles_new.html", {"form": {}})


@router.post("/profiles")
def ui_profile_create(
    request: Request,
    raison_sociale: str = Form(default=""),
    ice: str = Form(default=""),
    forme_juridique: str = Form(default=""),
    effectif: str = Form(default=""),
    profil_test: str = Form(default=""),
    documents: str = Form(default=""),
    references: str = Form(default=""),
    qualifications: str = Form(default=""),
    guarantees: str = Form(default=""),
    session: Session = Depends(get_session),
    csrf: str = Depends(verify_csrf),
):
    form = {
        "raison_sociale": raison_sociale,
        "ice": ice,
        "forme_juridique": forme_juridique,
        "effectif": effectif,
        "profil_test": profil_test,
        "documents": documents,
        "references": references,
        "qualifications": qualifications,
        "guarantees": guarantees,
    }
    payload = parse_profile_form(form)
    profile = create_profile(session, payload)
    return RedirectResponse(url=f"/ui/profiles/{profile.id}", status_code=303)


@router.get("/profiles/{profile_id}")
def ui_profile_view(
    profile_id: str,
    request: Request,
    session: Session = Depends(get_session),
    csrf: str = Depends(get_csrf),
):
    profile = _get_profile(session, profile_id)
    return render(request, "profile_view.html", {
        "profile": profile_json(profile),
    })


# ── Tender upload ──────────────────────────────────────────────────────────────

@router.get("/tenders/new")
def ui_tender_new(
    request: Request,
    session: Session = Depends(get_session),
    csrf: str = Depends(get_csrf),
):
    return render(request, "tenders_new.html", {
        "profiles_count": len(list_profiles(session)),
    })


@router.post("/tenders")
async def ui_tender_upload(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    csrf: str = Depends(verify_csrf),
):
    config = request.app.state.config
    max_bytes = int(config.MAX_UPLOAD_MB * 1_048_576)
    try:
        data = await read_upload_limited(file, max_bytes)
    except UploadTooLarge as exc:
        raise UiError(413, str(exc)) from exc
    original_name = (file.filename or "sans_nom").strip()[:255] or "sans_nom"
    try:
        tender = create_uploaded_tender(
            session, request.app.state.upload_dir, original_name, data
        )
    except UploadError as exc:
        status = 422 if str(exc) == "Fichier vide." else 500
        raise UiError(status, str(exc)) from exc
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
    return _detail_redirect(tender.id)


# ── Tender detail and fragments ────────────────────────────────────────────────

def _image_only_count(session: Session, tender_id: str) -> int:
    return int(session.execute(
        select(func.count()).select_from(DBPage).where(
            DBPage.tender_id == tender_id, DBPage.status == "image_only"
        )
    ).scalar_one())


@router.get("/tenders/{tender_id}")
def ui_tender_detail(
    tender_id: str,
    request: Request,
    profile_id: str | None = Query(default=None),
    session: Session = Depends(get_session),
    csrf: str = Depends(get_csrf),
):
    tender = _get_tender(session, tender_id)
    files = list_source_files(session, tender.id)
    status = build_status(tender, files, _image_only_count(session, tender.id))
    profiles = list_profiles(session)
    selected_profile = None
    selected_profile_id = None
    if profile_id:
        selected_profile = _get_profile(session, profile_id)
        selected_profile_id = selected_profile.id
        run = latest_run(session, tender, selected_profile.id)
    else:
        run = latest_run(session, tender)
        if run is not None:
            selected_profile = session.get(CompanyProfile, run.profile_id)
            selected_profile_id = run.profile_id if selected_profile else None
    matrix_view = None
    if (
        run is not None
        and selected_profile is not None
        and tender.state in ("ready", "partial", "done")
    ):
        matrix = build_matrix(
            session, tender, selected_profile, run,
            request.app.state.config, request.app.state.domain,
        )
        gaps = build_gaps(matrix)
        matrix_view = decorate_matrix(
            matrix, gaps, files, tender, selected_profile_id
        )
    outline = tender.outline if isinstance(tender.outline, dict) else None
    return render(request, "tender_detail.html", {
        "tender": {"id": tender.id, "short_id": tender.id[:8], "state": tender.state},
        "status": status,
        "profiles": profiles,
        "selected_profile_id": selected_profile_id,
        "selected_profile": selected_profile,
        "matrix": matrix_view,
        "outline": outline,
        "can_check": not status["active"] and not status["is_failed"],
        "has_run": run is not None,
    })


@router.get("/tenders/{tender_id}/status")
def ui_tender_status(
    tender_id: str,
    request: Request,
    session: Session = Depends(get_session),
    csrf: str = Depends(get_csrf),
):
    tender = _get_tender(session, tender_id)
    files = list_source_files(session, tender.id)
    status = build_status(tender, files, _image_only_count(session, tender.id))
    return render(request, "partials/status.html", {
        "tender": {"id": tender.id},
        "status": status,
    })


@router.post("/tenders/{tender_id}/check")
def ui_tender_check(
    tender_id: str,
    request: Request,
    profile_id: str = Form(...),
    session: Session = Depends(get_session),
    csrf: str = Depends(verify_csrf),
):
    tender = _get_tender(session, tender_id)
    profile = _get_profile(session, profile_id)
    if is_active_state(tender.state):
        raise UiError(409, "Analyse du dossier en cours : réessayez quand elle sera terminée.")
    if tender.state == "failed":
        raise UiError(409, "Le dossier n'a pas pu être analysé : la vérification est impossible.")
    run_checks(
        session, tender, profile,
        request.app.state.config, request.app.state.domain,
    )
    return _detail_redirect(tender.id, profile.id)


@router.post("/tenders/{tender_id}/outline")
def ui_tender_outline(
    tender_id: str,
    request: Request,
    profile_id: str = Form(default=""),
    session: Session = Depends(get_session),
    csrf: str = Depends(verify_csrf),
):
    tender = _get_tender(session, tender_id)
    if is_active_state(tender.state):
        raise UiError(409, "Analyse du dossier en cours : réessayez plus tard.")
    if tender.state == "failed":
        raise UiError(409, "Le dossier n'a pas pu être analysé.")
    if profile_id:
        profile = _get_profile(session, profile_id)
    else:
        run = latest_run(session, tender)
        profile = session.get(CompanyProfile, run.profile_id) if run else None
    if profile is None:
        raise UiError(422, "Choisissez un profil avant de générer le plan de mémoire.")
    try:
        run_outline(
            session, tender, profile, request.app.state.config,
            llm_call=request.app.state.outline_llm,
        )
    except OutlineError as exc:
        message = str(exc)
        status = 503 if "Clé API" in message else 502
        raise UiError(status, message) from exc
    return _detail_redirect(tender.id, profile.id)


@router.post("/tenders/{tender_id}/delete")
def ui_tender_delete(
    tender_id: str,
    request: Request,
    session: Session = Depends(get_session),
    csrf: str = Depends(verify_csrf),
):
    tender = _get_tender(session, tender_id)
    purge_tender(session, request.app.state.upload_dir, tender)
    return RedirectResponse(url="/ui/", status_code=303)


@router.get("/tenders/{tender_id}/source/{file_id}/{page_num}")
def ui_source_fragment(
    tender_id: str,
    file_id: str,
    page_num: int,
    request: Request,
    session: Session = Depends(get_session),
    csrf: str = Depends(get_csrf),
):
    tender = _get_tender(session, tender_id)
    _check_id(file_id, "Fichier")
    source_file = session.get(SourceFile, file_id)
    if source_file is None or source_file.tender_id != tender.id:
        raise UiError(404, "Fichier introuvable.")
    if page_num < 1 or page_num > source_file.page_count:
        raise UiError(404, "Page introuvable.")
    page_row = session.execute(
        select(DBPage).where(
            DBPage.tender_id == tender.id,
            DBPage.file_id == source_file.id,
            DBPage.num == page_num,
        )
    ).scalar_one_or_none()
    image_available = True
    try:
        render_page_png(
            request.app.state.upload_dir, tender.id, source_file.id, page_num,
            request.app.state.config,
        )
    except StorageError:
        image_available = False
    method = page_row.method if page_row else None
    page_status = page_row.status if page_row else None
    return render(request, "partials/source_panel.html", {
        "tender_id": tender.id,
        "file_id": source_file.id,
        "file_name": source_file.original_name,
        "file_type": source_file.type,
        "page": page_num,
        "image_url": f"/tenders/{tender.id}/files/{source_file.id}/page/{page_num}",
        "image_available": image_available,
        "page_text": page_row.text if page_row else "",
        "method_label": PAGE_METHOD_LABELS.get(method, method or "Inconnu"),
        "page_status_label": PAGE_STATUS_LABELS.get(page_status, page_status or "Inconnu"),
        "image_only": page_status == "image_only",
        "docx_note": source_file.type == "docx",
    })


# ── Human review ───────────────────────────────────────────────────────────────

@router.post("/checks/{check_id}/review")
def ui_check_review(
    check_id: str,
    request: Request,
    action: str = Form(...),
    field: str = Form(default=""),
    value: str = Form(default=""),
    session: Session = Depends(get_session),
    csrf: str = Depends(verify_csrf),
):
    _check_id(check_id, "Contrôle")
    db_check = session.get(DBCheck, check_id)
    if db_check is None:
        raise UiError(404, "Contrôle introuvable.")
    tender_id = db_check.tender_id
    profile_id = db_check.profile_id
    if action not in ("confirm", "reject", "correct"):
        raise UiError(422, "Action de revue invalide.")
    field_value = field.strip() or None
    try:
        if action == "correct":
            if not field_value:
                raise ReviewError("Champ de correction requis.")
            if field_value == "structured_params.similarity_required":
                raw_value = None if value == "" else value
            elif value == "" and field_value in (
                "structured_params.required_doc_type",
                "structured_params.required_qualification",
            ):
                raw_value = None
            else:
                raw_value = value
            prepared = prepare_review_value(action, field_value, raw_value)
            apply_review(
                session, check_id, action=action, field=field_value,
                value=prepared, config=request.app.state.config,
                domain=request.app.state.domain,
            )
        else:
            apply_review(
                session, check_id, action=action,
                config=request.app.state.config,
                domain=request.app.state.domain,
            )
    except ReviewError as exc:
        message = str(exc)
        status = 409 if ("déjà revu" in message or "rejeté" in message) else 422
        raise UiError(status, message) from exc
    return _detail_redirect(tender_id, profile_id)
