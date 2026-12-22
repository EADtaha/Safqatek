"""Build the compliance report context and PDF bytes (steering §13)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Page as DBPage, SourceFile, Tender
from app.export.pdf import ExportError, render_pdf
from app.outline.fill import format_mad
from app.services.analysis_service import (
    build_gaps,
    build_matrix,
    local_today,
)
from app.services.storage import StorageError, render_page_png

REVIEW_LABELS = {
    "unreviewed": "Non revu",
    "confirmed": "Confirmé",
    "corrected": "Corrigé",
    "rejected": "Rejeté (conservé)",
}
VERIFICATION_LABELS = {
    "verified": "Vérifié",
    "ocr_only": "OCR (à confirmer)",
    "image_only": "Image seule (à vérifier)",
    "failed": "Échec de vérification (à vérifier)",
    "pending": "En attente",
}
STATUT_ICONS = {
    "Conforme": "✓",
    "Non conforme": "✗",
    "Manquant": "○",
    "Expiré": "⌛",
    "À vérifier": "?",
}
EXPORT_NOTICE = (
    "Résultats générés automatiquement : ils nécessitent une validation humaine. "
    "Les lignes non revues sont explicitement marquées « Non revu »."
)


def format_date_fr(value) -> str:
    if value is None or value == "":
        return "Non extrait"
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value)


def format_datetime_fr(value) -> str:
    if not value:
        return "Non généré"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.strftime("%d/%m/%Y à %H:%M")
        return value.astimezone(ZoneInfo("UTC")).strftime("%d/%m/%Y à %H:%M UTC")
    return str(value)


def format_amount(value) -> str:
    if value is None or value == "":
        return "Non extrait"
    try:
        return format_mad(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return str(value)


def _fmt_raw(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, (dict, list)):
        return str(value)
    return str(value)


def _decorate_check(check: dict) -> dict:
    decorated = dict(check)
    decorated["statut_icon"] = STATUT_ICONS.get(check.get("statut"), "?")
    decorated["review_label"] = REVIEW_LABELS.get(
        check.get("review_state"), "Non revu"
    )
    corrections = []
    for item in check.get("corrections") or []:
        corrections.append({
            "field": item.get("field"),
            "ancienne_valeur": _fmt_raw(item.get("ancienne_valeur")),
            "nouvelle_valeur": _fmt_raw(item.get("nouvelle_valeur")),
            "horodatage": format_datetime_fr(item.get("horodatage")),
        })
    decorated["corrections_display"] = corrections
    return decorated


def _add_page_ref(refs: list, seen: set, file_id, page) -> None:
    if (
        isinstance(file_id, str)
        and isinstance(page, int)
        and not isinstance(page, bool)
        and page >= 1
    ):
        key = (file_id, page)
        if key not in seen:
            seen.add(key)
            refs.append(key)


def build_export_report(
    session: Session,
    tender: Tender,
    profile,
    run: RunInfo,
    config,
    domain,
    upload_dir,
    *,
    today: date | None = None,
    now: datetime | None = None,
) -> bytes:
    matrix = build_matrix(
        session, tender, profile, run, config, domain,
        today=today if today is not None else local_today(config),
    )
    gaps = build_gaps(matrix)
    entries = []
    refs: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    for entry in matrix.get("entries", []):
        source = entry.get("source") or {}
        _add_page_ref(refs, seen, source.get("file_id"), source.get("page"))
        entries.append({**entry, "check": _decorate_check(entry.get("check") or {})})
    gap_items = []
    for gap in gaps.get("gaps", []):
        source = gap.get("source") or {}
        _add_page_ref(refs, seen, source.get("file_id"), source.get("page"))
        gap_items.append({**gap, "check": _decorate_check(gap.get("check") or {})})

    tender_data = matrix.get("tender", {})
    _add_page_ref(
        refs, seen, tender_data.get("date_limite_file_id"), tender_data.get("date_limite_page")
    )
    _add_page_ref(
        refs, seen, tender_data.get("caution_file_id"), tender_data.get("caution_page")
    )
    for passage in matrix.get("passages_a_controler", []):
        _add_page_ref(refs, seen, passage.get("file_id"), passage.get("page"))

    files = {
        sf.id: sf
        for sf in session.execute(
            select(SourceFile).where(SourceFile.tender_id == tender.id)
        ).scalars().all()
    }
    refs.sort(key=lambda item: (
        files[item[0]].original_name if item[0] in files else item[0], item[1]
    ))
    page_images: dict[str, bytes] = {}
    source_pages: list[dict] = []
    for file_id, page_num in refs:
        uri = f"safqatek-page:///{file_id}/{page_num}"
        entry = {
            "file_name": files[file_id].original_name if file_id in files else file_id,
            "page": page_num,
            "uri": uri,
            "error": None,
        }
        try:
            page_images[uri] = render_page_png(
                upload_dir, tender.id, file_id, page_num, config
            )
        except StorageError as exc:
            entry["error"] = str(exc)
        source_pages.append(entry)

    limitations: list[str] = []
    if tender.truncated_at_page_limit:
        limitations.append("Le dossier dépasse la limite de pages configurée : pages ignorées.")
    for item in tender.unsupported_files or []:
        if isinstance(item, dict):
            limitations.append(
                f"Fichier non analysé : {item.get('original_name', '?')} "
                f"({item.get('reason', 'type non pris en charge')})."
            )
    for item in tender.failed_windows or []:
        if isinstance(item, dict):
            limitations.append(
                f"Fenêtre d'extraction en échec : pages {item.get('page_start')}–"
                f"{item.get('page_end')} ({item.get('reason', 'erreur')})."
            )
    for sf in files.values():
        if sf.status != "ok":
            pages = ", ".join(str(p) for p in (sf.failed_pages or []))
            detail = f" (pages {pages})" if pages else ""
            limitations.append(
                f"Fichier partiellement ou non analysé : {sf.original_name}{detail}."
            )
    image_pages = session.execute(
        select(DBPage).where(DBPage.tender_id == tender.id, DBPage.status == "image_only")
    ).scalars().all()
    if image_pages:
        limitations.append(
            f"{len(image_pages)} page(s) sans texte exploitable (image seule) : "
            "extraction non réalisée sur ces pages."
        )

    outline = tender.outline if isinstance(tender.outline, dict) else None
    outline_sections = []
    if outline:
        outline_sections = [
            {
                "titre": section.get("titre", ""),
                "points": list(section.get("points") or []),
            }
            for section in outline.get("sections", [])
            if isinstance(section, dict)
        ]

    stamp = now or datetime.now(ZoneInfo(config.TIMEZONE))
    generated_at = stamp.strftime("%d/%m/%Y à %H:%M")
    context = {
        "generated_at": generated_at,
        "notice": EXPORT_NOTICE,
        "partial": bool(matrix.get("partial")),
        "tender_code": tender.id[:8],
        "tender": {
            "date_limite": format_date_fr(tender_data.get("date_limite")),
            "date_limite_state": VERIFICATION_LABELS.get(
                tender_data.get("date_limite_state"), "Non vérifié"
            ),
            "date_limite_brut": tender_data.get("date_limite_brut") or "—",
            "caution_montant": format_amount(tender_data.get("caution_montant")),
            "caution_forme": tender_data.get("caution_forme") or "—",
            "caution_state": VERIFICATION_LABELS.get(
                tender_data.get("caution_state"), "Non vérifié"
            ),
            "caution_brut": tender_data.get("caution_brut") or "—",
        },
        "profile_name": profile.raison_sociale,
        "profile_test": bool(profile.profil_test),
        "entries": entries,
        "gaps": gap_items,
        "alerte_globale": matrix.get("alerte_globale") or {},
        "passages": matrix.get("passages_a_controler") or [],
        "limitations": limitations,
        "outline_sections": outline_sections,
        "outline_generated_at": format_datetime_fr(outline.get("generated_at"))
        if outline else "Non généré",
        "outline_notice": (outline or {}).get("avertissement") or "",
        "source_pages": source_pages,
        "files": {
            sf.id: {"name": sf.original_name, "type": sf.type} for sf in files.values()
        },
    }
    try:
        return render_pdf(context, page_images)
    except ExportError:
        raise
    except Exception as exc:
        raise ExportError("La génération du PDF a échoué.") from exc
