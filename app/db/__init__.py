"""Database engine/session helpers (SQLite + SQLAlchemy, steering §6)."""

from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    Base,
    Check,
    CompanyProfile,
    Correction,
    Document,
    Guarantee,
    Page,
    Qualification,
    Reference,
    Requirement,
    SourceFile,
    Tender,
)

__all__ = [
    "Base",
    "Check",
    "CompanyProfile",
    "Correction",
    "Document",
    "Guarantee",
    "Page",
    "Qualification",
    "Reference",
    "Requirement",
    "SourceFile",
    "Tender",
    "create_db_engine",
    "init_db",
    "make_session_factory",
]


def create_db_engine(database_url: str) -> Engine:
    connect_args = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(database_url, connect_args=connect_args, future=True)

    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
