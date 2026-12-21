"""Verification of tender-level fields (deadline and provisional guarantee).

Pure and deterministic (steering §9):

- ``brut`` must appear exactly (after normalization) on the cited page, or on
  the cited page plus the next page for a sentence cut by a page break.
- The code parses ``brut`` itself (French dates, MAD amounts via ``Decimal``)
  and ignores the LLM ``valeur``/``montant``.
- Conflicts recorded by extraction are never resolved by code: the field is
  returned as ``failed`` (rules turn it into ``À vérifier``).
- Image-only pages → ``image_only``; OCR pages → ``ocr_only`` (numeric/date
  comparisons stay ``À vérifier`` until a human confirms).
"""

from __future__ import annotations

from typing import Any

from app.verification.models import (
    VerifiedCaution,
    VerifiedDateLimite,
    VerifiedTenderFields,
    VerificationState,
)
from app.verification.normalize import (
    contains_exact_phrase,
    extract_numbers,
    normalize_exact,
    normalize_text,
)
from app.verification.parsing import parse_amount_mad, parse_french_date


def _conflict_present(conflicts: list | None, field_name: str) -> bool:
    for conflict in conflicts or ():
        if isinstance(conflict, dict) and conflict.get("field") == field_name:
            return True
    return False


def _resolve_page(pages: list, file_id: str | None, page_num: Any):
    """Return ``(page, reason)``; reason is set when the page cannot be resolved."""
    if isinstance(page_num, bool) or not isinstance(page_num, int) or page_num < 1:
        return None, "page_invalid"
    if file_id is not None:
        for page in pages:
            if page.file_id == file_id and page.num == page_num:
                return page, None
        return None, "page_not_found"
    matches = [page for page in pages if page.num == page_num]
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, "page_ambiguous"
    return None, "page_not_found"


def _next_page(pages: list, page: Any):
    for candidate in pages:
        if (
            candidate.file_id == page.file_id
            and candidate.num == page.num + 1
            and candidate.method != "image"
            and (candidate.text or "").strip()
        ):
            return candidate
    return None


def _find_brut(brut: str, page: Any, pages: list):
    """Return ``(used_pages, used_next_page)`` when *brut* is found, else ``None``."""
    needle = normalize_exact(brut)
    if not needle:
        return None
    page_text = page.text or ""
    if contains_exact_phrase(normalize_exact(page_text), needle):
        return [page], False
    next_page = _next_page(pages, page)
    if next_page is not None:
        combined = page_text + " " + (next_page.text or "")
        if contains_exact_phrase(normalize_exact(combined), needle):
            return [page, next_page], True
    return None


def _state_for(used_pages: list) -> VerificationState:
    if any(page.method == "ocr" for page in used_pages):
        return "ocr_only"
    return "verified"


def verify_date_limite(
    entry: Any,
    pages: list,
    *,
    file_id: str | None = None,
    conflicts: list | None = None,
) -> VerifiedDateLimite | None:
    """Verify a tender deadline entry ``{brut, valeur, page, file_id?}``."""
    conflict = _conflict_present(conflicts, "date_limite")
    if entry is None and not conflict:
        return None
    if not isinstance(entry, dict) and not conflict:
        return VerifiedDateLimite(
            valeur=None, verification_state="failed", reasons=["invalid_entry"]
        )
    raw = entry if isinstance(entry, dict) else {}
    brut = raw.get("brut") if isinstance(raw.get("brut"), str) else None
    page_raw = raw.get("page")
    entry_file_id = raw.get("file_id") or file_id
    if conflict:
        return VerifiedDateLimite(
            valeur=None,
            verification_state="failed",
            brut=brut,
            page=page_raw if isinstance(page_raw, int) else None,
            file_id=entry_file_id if isinstance(entry_file_id, str) else None,
            reasons=["conflict"],
        )
    if brut is None or not brut.strip():
        return VerifiedDateLimite(
            valeur=None,
            verification_state="failed",
            page=page_raw if isinstance(page_raw, int) else None,
            file_id=entry_file_id if isinstance(entry_file_id, str) else None,
            reasons=["brut_missing"],
        )

    page, error = _resolve_page(pages, entry_file_id, page_raw)
    if page is None:
        return VerifiedDateLimite(
            valeur=None,
            verification_state="failed",
            brut=brut,
            page=page_raw if isinstance(page_raw, int) else None,
            file_id=entry_file_id if isinstance(entry_file_id, str) else None,
            reasons=[error or "page_not_found"],
        )
    if page.method == "image":
        return VerifiedDateLimite(
            valeur=None,
            verification_state="image_only",
            brut=brut,
            page=page.num,
            file_id=page.file_id,
            reasons=["page_image_only"],
        )
    if not (page.text or "").strip():
        return VerifiedDateLimite(
            valeur=None,
            verification_state="failed",
            brut=brut,
            page=page.num,
            file_id=page.file_id,
            reasons=["page_empty"],
        )

    match = _find_brut(brut, page, pages)
    if match is None:
        return VerifiedDateLimite(
            valeur=None,
            verification_state="failed",
            brut=brut,
            page=page.num,
            file_id=page.file_id,
            reasons=["brut_not_in_source"],
        )
    used_pages, used_next_page = match
    parsed = parse_french_date(brut)
    if parsed is None:
        return VerifiedDateLimite(
            valeur=None,
            verification_state="failed",
            brut=brut,
            page=page.num,
            file_id=page.file_id,
            reasons=["date_unparseable_or_ambiguous"],
            used_next_page=used_next_page,
        )
    return VerifiedDateLimite(
        valeur=parsed,
        verification_state=_state_for(used_pages),
        brut=brut,
        page=page.num,
        file_id=page.file_id,
        reasons=[],
        used_next_page=used_next_page,
    )


def verify_caution_provisoire(
    entry: Any,
    pages: list,
    *,
    file_id: str | None = None,
    conflicts: list | None = None,
) -> VerifiedCaution | None:
    """Verify a provisional guarantee entry ``{brut, montant, forme, page, file_id?}``."""
    conflict = _conflict_present(conflicts, "caution_provisoire")
    if entry is None and not conflict:
        return None
    if not isinstance(entry, dict) and not conflict:
        return VerifiedCaution(
            montant=None,
            forme=None,
            verification_state="failed",
            reasons=["invalid_entry"],
        )
    raw = entry if isinstance(entry, dict) else {}
    brut = raw.get("brut") if isinstance(raw.get("brut"), str) else None
    page_raw = raw.get("page")
    entry_file_id = raw.get("file_id") or file_id
    if conflict:
        return VerifiedCaution(
            montant=None,
            forme=None,
            verification_state="failed",
            brut=brut,
            page=page_raw if isinstance(page_raw, int) else None,
            file_id=entry_file_id if isinstance(entry_file_id, str) else None,
            reasons=["conflict"],
        )
    if brut is None or not brut.strip():
        return VerifiedCaution(
            montant=None,
            forme=None,
            verification_state="failed",
            page=page_raw if isinstance(page_raw, int) else None,
            file_id=entry_file_id if isinstance(entry_file_id, str) else None,
            reasons=["brut_missing"],
        )

    page, error = _resolve_page(pages, entry_file_id, page_raw)
    if page is None:
        return VerifiedCaution(
            montant=None,
            forme=None,
            verification_state="failed",
            brut=brut,
            page=page_raw if isinstance(page_raw, int) else None,
            file_id=entry_file_id if isinstance(entry_file_id, str) else None,
            reasons=[error or "page_not_found"],
        )
    if page.method == "image":
        return VerifiedCaution(
            montant=None,
            forme=None,
            verification_state="image_only",
            brut=brut,
            page=page.num,
            file_id=page.file_id,
            reasons=["page_image_only"],
        )
    if not (page.text or "").strip():
        return VerifiedCaution(
            montant=None,
            forme=None,
            verification_state="failed",
            brut=brut,
            page=page.num,
            file_id=page.file_id,
            reasons=["page_empty"],
        )

    match = _find_brut(brut, page, pages)
    if match is None:
        return VerifiedCaution(
            montant=None,
            forme=None,
            verification_state="failed",
            brut=brut,
            page=page.num,
            file_id=page.file_id,
            reasons=["brut_not_in_source"],
        )
    used_pages, used_next_page = match

    numbers = extract_numbers(brut)
    montant = None
    if numbers:
        montant = parse_amount_mad(brut)
        if montant is None:
            return VerifiedCaution(
                montant=None,
                forme=None,
                verification_state="failed",
                brut=brut,
                page=page.num,
                file_id=page.file_id,
                reasons=["amount_unparseable_or_ambiguous"],
                used_next_page=used_next_page,
            )
    elif raw.get("montant") is not None:
        return VerifiedCaution(
            montant=None,
            forme=None,
            verification_state="failed",
            brut=brut,
            page=page.num,
            file_id=page.file_id,
            reasons=["amount_not_in_brut"],
            used_next_page=used_next_page,
        )

    forme = None
    raw_form = raw.get("forme")
    if raw_form is not None:
        if not isinstance(raw_form, str):
            return VerifiedCaution(
                montant=None,
                forme=None,
                verification_state="failed",
                brut=brut,
                page=page.num,
                file_id=page.file_id,
                reasons=["form_invalid"],
                used_next_page=used_next_page,
            )
        if raw_form.strip():
            normalized_form = normalize_text(raw_form)
            if not normalized_form:
                return VerifiedCaution(
                    montant=None,
                    forme=None,
                    verification_state="failed",
                    brut=brut,
                    page=page.num,
                    file_id=page.file_id,
                    reasons=["form_invalid"],
                    used_next_page=used_next_page,
                )
            if not contains_exact_phrase(normalize_text(brut), normalized_form):
                return VerifiedCaution(
                    montant=None,
                    forme=None,
                    verification_state="failed",
                    brut=brut,
                    page=page.num,
                    file_id=page.file_id,
                    reasons=["form_not_in_brut"],
                    used_next_page=used_next_page,
                )
            forme = raw_form.strip()

    return VerifiedCaution(
        montant=montant,
        forme=forme,
        verification_state=_state_for(used_pages),
        brut=brut,
        page=page.num,
        file_id=page.file_id,
        reasons=[],
        used_next_page=used_next_page,
    )


def verify_tender_fields(tender_fields: Any, pages: list) -> VerifiedTenderFields:
    """Verify date and guarantee from a ``TenderFields`` object (or dict)."""
    if isinstance(tender_fields, dict):
        date_entry = tender_fields.get("date_limite")
        caution_entry = tender_fields.get("caution_provisoire")
        conflicts = tender_fields.get("conflicts") or []
    else:
        date_entry = getattr(tender_fields, "date_limite", None)
        caution_entry = getattr(tender_fields, "caution_provisoire", None)
        conflicts = getattr(tender_fields, "conflicts", None) or []
    return VerifiedTenderFields(
        date_limite=verify_date_limite(
            date_entry, pages, conflicts=conflicts
        ),
        caution_provisoire=verify_caution_provisoire(
            caution_entry, pages, conflicts=conflicts
        ),
    )
