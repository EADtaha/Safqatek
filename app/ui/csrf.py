"""Cookie + HMAC based CSRF protection for state-changing UI requests."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

from fastapi import Form, Request

from app.ui.errors import UiError

COOKIE_NAME = "safqatek_csrf"
_SID_RE = re.compile(r"^[A-Za-z0-9_-]{20,128}$")


def _sign(secret: str, session_id: str) -> str:
    return hmac.new(
        secret.encode("utf-8"), session_id.encode("ascii"), hashlib.sha256
    ).hexdigest()


def get_csrf(request: Request) -> str:
    """Return the CSRF token for this browser; the render helper sets the cookie."""
    secret = request.app.state.csrf_secret
    session_id = request.cookies.get(COOKIE_NAME, "")
    if not _SID_RE.match(session_id):
        session_id = secrets.token_urlsafe(32)
        request.state.csrf_cookie = session_id
    token = _sign(secret, session_id)
    request.state.csrf_token = token
    return token


def verify_csrf(
    request: Request,
    csrf_token: str = Form(default=""),
) -> str:
    """Reject POSTs whose hidden form token does not match the signed cookie."""
    session_id = request.cookies.get(COOKIE_NAME, "")
    token = (csrf_token or "").strip()
    if not _SID_RE.match(session_id) or not token:
        raise UiError(403, "Jeton CSRF manquant ou invalide.")
    expected = _sign(request.app.state.csrf_secret, session_id)
    if not hmac.compare_digest(token, expected):
        raise UiError(403, "Jeton CSRF invalide.")
    request.state.csrf_token = token
    return token
