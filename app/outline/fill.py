"""Local placeholder filling for memo outlines (steering §13, invariant I2).

Placeholders use ``{{name}}`` syntax. Only values traced to the company profile
are substituted; every unknown, empty or missing placeholder becomes
``[À compléter]``. No figure, date or reference is ever invented here.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any, Mapping

PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}\s]+)\s*\}\}")
COMPLETE = "[À compléter]"

ALLOWED_PLACEHOLDERS: tuple[str, ...] = (
    "raison_sociale",
    "ice",
    "forme_juridique",
    "effectif",
    "documents",
    "references",
    "qualifications",
    "garanties",
)


def format_mad(value: Decimal | None) -> str:
    """Format a MAD amount from a Decimal without float conversion."""
    if value is None:
        return ""
    quantized = value.quantize(Decimal("0.01"))
    sign = "-" if quantized < 0 else ""
    whole, _, cents = f"{abs(quantized):.2f}".partition(".")
    groups = []
    while whole:
        groups.append(whole[-3:])
        whole = whole[:-3]
    return f"{sign}{' '.join(reversed(groups))},{cents} MAD"


def format_date_fr(value: date | None) -> str:
    if value is None:
        return ""
    return value.strftime("%d/%m/%Y")


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def profile_placeholders(profile: Any) -> dict[str, str]:
    """Build placeholder values from a profile-like object or mapping."""
    if isinstance(profile, Mapping):
        get = lambda name, default=None: profile.get(name, default)  # noqa: E731
        documents = get("documents") or []
        references = get("references") or []
        qualifications = get("qualifications") or []
        guarantees = get("guarantees") or []
    else:
        documents = list(getattr(profile, "documents", []) or [])
        references = list(getattr(profile, "references", []) or [])
        qualifications = list(getattr(profile, "qualifications", []) or [])
        guarantees = list(getattr(profile, "guarantees", []) or [])
        get = lambda name, default=None: getattr(profile, name, default)  # noqa: E731

    effectif = get("effectif")
    doc_parts = []
    for doc in documents:
        if isinstance(doc, Mapping):
            kind = _text(doc.get("type"))
            expiry = doc.get("date_expiration")
        else:
            kind = _text(getattr(doc, "type", ""))
            expiry = getattr(doc, "date_expiration", None)
        if not kind:
            continue
        suffix = f" (expire le {format_date_fr(expiry)})" if expiry else " (sans date d'expiration)"
        doc_parts.append(kind + suffix)

    ref_parts = []
    for ref in references:
        if isinstance(ref, Mapping):
            objet = _text(ref.get("objet"))
            client = _text(ref.get("client"))
            annee = ref.get("annee")
            montant = ref.get("montant")
        else:
            objet = _text(getattr(ref, "objet", ""))
            client = _text(getattr(ref, "client", ""))
            annee = getattr(ref, "annee", None)
            montant = getattr(ref, "montant", None)
        details = [part for part in (objet, client, _text(annee), format_mad(montant)) if part]
        if details:
            ref_parts.append(" — ".join(details))

    qual_parts = []
    for qual in qualifications:
        if isinstance(qual, Mapping):
            secteur = _text(qual.get("secteur"))
            classe = _text(qual.get("classe"))
        else:
            secteur = _text(getattr(qual, "secteur", ""))
            classe = _text(getattr(qual, "classe", ""))
        if secteur or classe:
            qual_parts.append(f"{secteur} : {classe}".strip(" :"))

    guarantee_parts = []
    for item in guarantees:
        if isinstance(item, Mapping):
            ref_text = _text(item.get("tender_reference"))
            montant = item.get("montant")
            forme = _text(item.get("forme"))
        else:
            ref_text = _text(getattr(item, "tender_reference", ""))
            montant = getattr(item, "montant", None)
            forme = _text(getattr(item, "forme", ""))
        details = [part for part in (ref_text, format_mad(montant), forme) if part]
        if details:
            guarantee_parts.append(" — ".join(details))

    return {
        "raison_sociale": _text(get("raison_sociale")),
        "ice": _text(get("ice")),
        "forme_juridique": _text(get("forme_juridique")),
        "effectif": _text(effectif),
        "documents": "; ".join(doc_parts),
        "references": "; ".join(ref_parts),
        "qualifications": "; ".join(qual_parts),
        "garanties": "; ".join(guarantee_parts),
    }


def fill_placeholders(text: str, values: Mapping[str, str]) -> str:
    """Replace ``{{name}}`` with a known profile value, else ``[À compléter]``."""
    if not isinstance(text, str):
        return COMPLETE

    def _replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in ALLOWED_PLACEHOLDERS:
            return COMPLETE
        value = values.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
        return COMPLETE

    return PLACEHOLDER_RE.sub(_replace, text)
