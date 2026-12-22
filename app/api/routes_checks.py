"""Review route: PATCH /checks/{id} (steering §11, §12)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import get_session, validate_id
from app.api.errors import ApiError
from app.api.schemas import ReviewIn
from app.db import Check as DBCheck
from app.review import ReviewError
from app.services.analysis_service import apply_review, effective_check_json
from app.services.review_values import prepare_review_value

router = APIRouter()


@router.patch("/checks/{check_id}")
def review_check(
    check_id: str,
    payload: ReviewIn,
    request: Request,
    session: Session = Depends(get_session),
):
    check_id = validate_id(check_id, "contrôle")
    db_check = session.get(DBCheck, check_id)
    if db_check is None:
        raise ApiError(404, "not_found", "Contrôle introuvable.")
    try:
        value = prepare_review_value(payload.action, payload.field, payload.value)
        effective = apply_review(
            session,
            check_id,
            action=payload.action,
            field=payload.field.strip() if isinstance(payload.field, str) else payload.field,
            value=value,
            config=request.app.state.config,
            domain=request.app.state.domain,
        )
    except ReviewError as exc:
        message = str(exc)
        status_code = 409 if ("déjà revu" in message or "rejeté" in message) else 422
        code = "already_reviewed" if status_code == 409 else "invalid_correction"
        raise ApiError(status_code, code, message) from exc
    return {"check": effective_check_json(effective)}
