"""Pydantic request schemas for the JSON API."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _money_value(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("Montant invalide : décimal ou entier attendu (jamais de float).")
    if isinstance(value, int):
        amount = Decimal(value)
    elif isinstance(value, Decimal):
        amount = value
    elif isinstance(value, str):
        try:
            amount = Decimal(value.strip().replace(" ", "").replace(",", "."))
        except Exception as exc:
            raise ValueError("Montant invalide.") from exc
    else:
        raise ValueError("Montant invalide.")
    if not amount.is_finite() or amount < 0:
        raise ValueError("Montant invalide : valeur positive requise.")
    scaled = amount * Decimal(100)
    if scaled != scaled.to_integral_value():
        raise ValueError("Montant invalide : deux décimales maximum.")
    return amount


class ProfileDocumentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1, max_length=100)
    date_expiration: date | None = None
    fichier: str | None = Field(default=None, max_length=500)

    @field_validator("type")
    @classmethod
    def _strip_type(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Type de pièce requis.")
        return cleaned


class ProfileReferenceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objet: str | None = Field(default=None, max_length=1000)
    montant: Decimal | None = None
    annee: int | None = Field(default=None, ge=1900, le=2200)
    client: str | None = Field(default=None, max_length=500)

    _money = field_validator("montant", mode="before")(_money_value)


class ProfileQualificationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    secteur: str = Field(min_length=1, max_length=200)
    classe: str = Field(min_length=1, max_length=100)

    @field_validator("secteur", "classe")
    @classmethod
    def _strip_nonempty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Valeur requise.")
        return cleaned


class ProfileGuaranteeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tender_reference: str | None = Field(default=None, max_length=200)
    montant: Decimal | None = None
    forme: str | None = Field(default=None, max_length=200)

    _money = field_validator("montant", mode="before")(_money_value)


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raison_sociale: str = Field(min_length=1, max_length=500)
    ice: str | None = Field(default=None, max_length=50)
    forme_juridique: str | None = Field(default=None, max_length=100)
    effectif: int | None = Field(default=None, ge=0, le=1_000_000)
    profil_test: bool = False
    documents: list[ProfileDocumentIn] = Field(default_factory=list)
    references: list[ProfileReferenceIn] = Field(default_factory=list)
    qualifications: list[ProfileQualificationIn] = Field(default_factory=list)
    guarantees: list[ProfileGuaranteeIn] = Field(default_factory=list)

    @field_validator("raison_sociale")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Raison sociale requise.")
        return cleaned


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["confirm", "reject", "correct"]
    field: str | None = Field(default=None, max_length=100)
    value: Any = None

    @model_validator(mode="after")
    def _check_correct_has_field(self):
        if self.action == "correct" and (self.field is None or not self.field.strip()):
            raise ValueError("Champ de correction requis.")
        return self
