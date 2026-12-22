"""SQLAlchemy ORM models for Safqatek (steering §6).

IDs are generated UUID hex strings. Client-supplied filenames are stored for
display only and never used in filesystem paths.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.db.types import Money, TypedJSON


def _new_id() -> str:
    return uuid4().hex


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Tender(Base):
    __tablename__ = "tenders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    maitre_ouvrage: Mapped[str | None] = mapped_column(String(500), nullable=True)
    objet: Mapped[str | None] = mapped_column(Text, nullable=True)
    date_limite: Mapped[date | None] = mapped_column(Date, nullable=True)
    caution_montant: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    caution_forme: Mapped[str | None] = mapped_column(String(200), nullable=True)
    state: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    # Verification provenance for tender-level fields (steering §9, I2).
    date_limite_brut: Mapped[str | None] = mapped_column(Text, nullable=True)
    date_limite_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    date_limite_file_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    date_limite_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    caution_brut: Mapped[str | None] = mapped_column(Text, nullable=True)
    caution_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    caution_file_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    caution_state: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # Non-compliant/surfaced extraction metadata.
    criteres_attribution: Mapped[list] = mapped_column(TypedJSON, default=list)
    conflicts: Mapped[list] = mapped_column(TypedJSON, default=list)
    failed_windows: Mapped[list] = mapped_column(TypedJSON, default=list)
    unsupported_files: Mapped[list] = mapped_column(TypedJSON, default=list)
    truncated_at_page_limit: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    runs: Mapped[list] = mapped_column(TypedJSON, default=list)
    outline: Mapped[dict | None] = mapped_column(TypedJSON, nullable=True)

    source_files: Mapped[list["SourceFile"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )
    pages: Mapped[list["Page"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )
    requirements: Mapped[list["Requirement"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )
    checks: Mapped[list["Check"]] = relationship(
        back_populates="tender", cascade="all, delete-orphan"
    )


class SourceFile(Base):
    __tablename__ = "source_files"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    tender_id: Mapped[str] = mapped_column(
        ForeignKey("tenders.id"), nullable=False, index=True
    )
    original_name: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    type: Mapped[str] = mapped_column(String(10), nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    failed_pages: Mapped[list] = mapped_column(TypedJSON, default=list)

    tender: Mapped[Tender] = relationship(back_populates="source_files")
    pages: Mapped[list["Page"]] = relationship(
        back_populates="source_file", cascade="all, delete-orphan"
    )


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    tender_id: Mapped[str] = mapped_column(
        ForeignKey("tenders.id"), nullable=False, index=True
    )
    file_id: Mapped[str] = mapped_column(
        ForeignKey("source_files.id"), nullable=False, index=True
    )
    num: Mapped[int] = mapped_column(Integer, nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ok", nullable=False)

    tender: Mapped[Tender] = relationship(back_populates="pages")
    source_file: Mapped[SourceFile] = relationship(back_populates="pages")


class Requirement(Base):
    __tablename__ = "requirements"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    tender_id: Mapped[str] = mapped_column(
        ForeignKey("tenders.id"), nullable=False, index=True
    )
    categorie: Mapped[str] = mapped_column(String(20), nullable=False)
    texte: Mapped[str] = mapped_column(Text, nullable=False)
    file_id: Mapped[str] = mapped_column(String(32), nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False)
    extrait_source: Mapped[str] = mapped_column(Text, nullable=False)
    eliminatoire: Mapped[bool] = mapped_column(Boolean, nullable=False)
    confiance: Mapped[float] = mapped_column(Float, nullable=False)
    structured_params: Mapped[dict] = mapped_column(TypedJSON, default=dict)
    verification_state: Mapped[str] = mapped_column(
        String(20), default="pending", nullable=False
    )

    tender: Mapped[Tender] = relationship(back_populates="requirements")
    checks: Mapped[list["Check"]] = relationship(back_populates="requirement")


class Check(Base):
    __tablename__ = "checks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    tender_id: Mapped[str] = mapped_column(
        ForeignKey("tenders.id"), nullable=False, index=True
    )
    requirement_id: Mapped[str | None] = mapped_column(
        ForeignKey("requirements.id"), nullable=True, index=True
    )
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("company_profiles.id"), nullable=False, index=True
    )
    rule_id: Mapped[str] = mapped_column(String(20), nullable=False)
    statut: Mapped[str] = mapped_column(String(20), nullable=False)
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    gravite: Mapped[str] = mapped_column(String(20), nullable=False)
    review_state: Mapped[str] = mapped_column(
        String(20), default="unreviewed", nullable=False
    )
    warnings: Mapped[list] = mapped_column(TypedJSON, default=list)
    run_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    tender: Mapped[Tender] = relationship(back_populates="checks")
    requirement: Mapped[Requirement | None] = relationship(back_populates="checks")
    corrections: Mapped[list["Correction"]] = relationship(
        back_populates="check", cascade="all, delete-orphan"
    )


class Correction(Base):
    __tablename__ = "corrections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    check_id: Mapped[str] = mapped_column(
        ForeignKey("checks.id"), nullable=False, index=True
    )
    field: Mapped[str] = mapped_column(String(60), nullable=False)
    ancienne_valeur: Mapped[object] = mapped_column(TypedJSON, nullable=True)
    nouvelle_valeur: Mapped[object] = mapped_column(TypedJSON, nullable=True)
    horodatage: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    check: Mapped[Check] = relationship(back_populates="corrections")


class CompanyProfile(Base):
    __tablename__ = "company_profiles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    raison_sociale: Mapped[str] = mapped_column(Text, nullable=False)
    ice: Mapped[str | None] = mapped_column(String(50), nullable=True)
    forme_juridique: Mapped[str | None] = mapped_column(String(100), nullable=True)
    effectif: Mapped[int | None] = mapped_column(Integer, nullable=True)
    profil_test: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    documents: Mapped[list["Document"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )
    references: Mapped[list["Reference"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )
    qualifications: Mapped[list["Qualification"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )
    guarantees: Mapped[list["Guarantee"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("company_profiles.id"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(100), nullable=False)
    date_expiration: Mapped[date | None] = mapped_column(Date, nullable=True)
    fichier: Mapped[str | None] = mapped_column(Text, nullable=True)

    profile: Mapped[CompanyProfile] = relationship(back_populates="documents")


class Reference(Base):
    __tablename__ = "references"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("company_profiles.id"), nullable=False, index=True
    )
    objet: Mapped[str | None] = mapped_column(Text, nullable=True)
    montant: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    annee: Mapped[int | None] = mapped_column(Integer, nullable=True)
    client: Mapped[str | None] = mapped_column(Text, nullable=True)

    profile: Mapped[CompanyProfile] = relationship(back_populates="references")


class Qualification(Base):
    __tablename__ = "qualifications"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("company_profiles.id"), nullable=False, index=True
    )
    secteur: Mapped[str] = mapped_column(String(200), nullable=False)
    classe: Mapped[str] = mapped_column(String(100), nullable=False)

    profile: Mapped[CompanyProfile] = relationship(back_populates="qualifications")


class Guarantee(Base):
    __tablename__ = "guarantees"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_new_id)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("company_profiles.id"), nullable=False, index=True
    )
    tender_reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    montant: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    forme: Mapped[str | None] = mapped_column(String(200), nullable=True)

    profile: Mapped[CompanyProfile] = relationship(back_populates="guarantees")
