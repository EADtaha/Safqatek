"""FastAPI application factory and JSON API wiring."""

from __future__ import annotations

import logging
import secrets
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.errors import ApiError
from app.api.routes_checks import router as checks_router
from app.api.routes_profiles import router as profiles_router
from app.api.routes_tenders import router as tenders_router
from app.config import Config, load_domain_config
from app.db import create_db_engine, init_db, make_session_factory
from app.extraction import extract
from app.llm import call_llm
from app.ui.errors import UiError
from app.ui.routes import router as ui_router
from app.ui.templating import create_templates

logger = logging.getLogger(__name__)


def create_app(
    *,
    config: Config | None = None,
    domain=None,
    database_url: str | None = None,
    upload_dir: str | Path | None = None,
    extractor=None,
) -> FastAPI:
    """Build the FastAPI application with explicit dependencies for tests."""
    cfg = config or Config.from_env()
    if database_url is not None:
        cfg.DATABASE_URL = database_url
    if upload_dir is not None:
        cfg.UPLOAD_DIR = str(upload_dir)
    app_domain = domain if domain is not None else load_domain_config()

    if cfg.DATABASE_URL.startswith("sqlite:///"):
        db_path = Path(cfg.DATABASE_URL.replace("sqlite:///", "", 1))
        if db_path.parent and str(db_path.parent) not in ("", "."):
            db_path.parent.mkdir(parents=True, exist_ok=True)
    upload_path = Path(cfg.UPLOAD_DIR)
    upload_path.mkdir(parents=True, exist_ok=True)

    engine = create_db_engine(cfg.DATABASE_URL)
    init_db(engine)
    session_factory = make_session_factory(engine)

    app = FastAPI(title="Safqatek", version="0.1.0")
    app.state.config = cfg
    app.state.domain = app_domain
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.upload_dir = upload_path.resolve()
    app.state.extractor = extractor if extractor is not None else extract
    app.state.outline_llm = call_llm
    app.state.csrf_secret = secrets.token_urlsafe(32)
    app.state.templates = create_templates()

    static_dir = Path(__file__).resolve().parent / "static"
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    app.include_router(profiles_router)
    app.include_router(tenders_router)
    app.include_router(checks_router)
    app.include_router(ui_router)

    @app.exception_handler(UiError)
    async def _ui_error(request: Request, exc: UiError):
        if request.url.path.startswith("/ui"):
            from app.ui.templating import render

            return render(
                request, "error.html", {"message": exc.message},
                status_code=exc.status_code,
            )
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": "ui_error", "message": exc.message},
        )

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = [str(part) for part in first.get("loc", ()) if part not in ("body", "query", "path")]
        field = ".".join(loc) if loc else "requête"
        message = f"Données invalides ({field})."
        detail = first.get("msg")
        if isinstance(detail, str) and detail and "Value error, " in detail:
            message = detail.split("Value error, ", 1)[1]
        if request.url.path.startswith("/ui"):
            from app.ui.templating import render

            return render(
                request, "error.html",
                {"message": f"Formulaire incomplet ou invalide ({field})."},
                status_code=422,
            )
        return JSONResponse(
            status_code=422,
            content={"code": "validation_error", "message": message},
        )

    @app.exception_handler(Exception)
    async def _unhandled_error(request: Request, exc: Exception):
        logger.error("Unhandled request error: %s", type(exc).__name__)
        if request.url.path.startswith("/ui"):
            from app.ui.templating import render

            return render(
                request, "error.html",
                {"message": "Erreur interne du serveur."},
                status_code=500,
            )
        return JSONResponse(
            status_code=500,
            content={"code": "internal_error", "message": "Erreur interne du serveur."},
        )

    return app

