"""Profile routes: POST /profiles, GET|PUT /profiles/{id} (steering §12)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_session, validate_id
from app.api.errors import ApiError
from app.api.schemas import ProfileIn
from app.db import CompanyProfile
from app.services import profile_service

router = APIRouter()


@router.post("/profiles", status_code=201)
def create_profile(
    payload: ProfileIn,
    session: Session = Depends(get_session),
):
    profile = profile_service.create_profile(session, payload)
    return profile_service.profile_json(profile)


@router.get("/profiles/{profile_id}")
def get_profile(
    profile_id: str,
    session: Session = Depends(get_session),
):
    profile_id = validate_id(profile_id, "profil")
    profile = session.get(CompanyProfile, profile_id)
    if profile is None:
        raise ApiError(404, "not_found", "Profil introuvable.")
    return profile_service.profile_json(profile)


@router.put("/profiles/{profile_id}")
def update_profile(
    profile_id: str,
    payload: ProfileIn,
    session: Session = Depends(get_session),
):
    profile_id = validate_id(profile_id, "profil")
    profile = session.get(CompanyProfile, profile_id)
    if profile is None:
        raise ApiError(404, "not_found", "Profil introuvable.")
    profile_service.update_profile(session, profile, payload)
    return profile_service.profile_json(profile)
