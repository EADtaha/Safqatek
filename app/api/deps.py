"""API dependencies: database session and application services."""

from __future__ import annotations

import re
from typing import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from app.api.errors import ApiError

_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def get_session(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def validate_id(value: str | None, label: str = "ressource") -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise ApiError(404, "not_found", f"{label.capitalize()} introuvable.")
    return value
