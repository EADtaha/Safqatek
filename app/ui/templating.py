"""Jinja2 templates setup and response helper for the French UI."""

from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.ui.csrf import COOKIE_NAME
from app.ui.presenters import (
    format_date_filter,
    format_datetime_filter,
    format_mad_filter,
)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def create_templates() -> Jinja2Templates:
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.filters["mad"] = format_mad_filter
    templates.env.filters["date_fr"] = format_date_filter
    templates.env.filters["datetime_fr"] = format_datetime_filter
    return templates


def render(
    request: Request,
    name: str,
    context: dict,
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
):
    ctx = {
        "request": request,
        "csrf_token": getattr(request.state, "csrf_token", ""),
        **context,
    }
    response = request.app.state.templates.TemplateResponse(
        request=request,
        name=name,
        context=ctx,
        status_code=status_code,
        headers=headers,
    )
    cookie = getattr(request.state, "csrf_cookie", None)
    if cookie:
        response.set_cookie(
            COOKIE_NAME,
            cookie,
            httponly=True,
            samesite="strict",
            secure=False,
            path="/",
        )
    return response
