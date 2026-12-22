"""French presentation helpers for UI templates (no business logic here)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.outline.fill import format_mad
from app.services.tender_service import is_active_state

STATE_LABELS = {
    "queued": "En file d'attente",
    "reading": "Lecture des fichiers",
    "ocr": "OCR",
    "extracting": "Extraction des exigences",
    "verifying": "Vérification des citations",
    "ready": "Prêt pour la vérification",
    "done": "Vérification enregistrée",
    "partial": "Analyse partielle",
    "failed": "Échec de l'analyse",
}
STATE_ICONS = {
    "queued": "…",
    "reading": "📄",
    "ocr": "🔍",
    "extracting": "⚙",
    "verifying": "✓",
    "ready": "✔",
    "done": "✔",
    "partial": "⚠",
    "failed": "✖",
}
STATUT_ICONS = {
    "Conforme": "✓",
    "Non conforme": "✗",
    "Manquant": "○",
    "Expiré": "⌛",
    "À vérifier": "?",
}
REVIEW_LABELS = {
    "unreviewed": "Non revu",
    "confirmed": "Confirmé",
    "corrected": "Corrigé",
    "rejected": "Rejeté (conservé)",
}
VERIFICATION_LABELS = {
    "verified": "Vérifié",
    "ocr_only": "OCR (chiffres à confirmer)",
    "image_only": "Image seule (À vérifier)",
    "failed": "Échec de vérification (À vérifier)",
    "pending": "En attente",
}
PAGE_METHOD_LABELS = {
    "native": "Texte natif",
    "ocr": "OCR",
    "image": "Image seule",
}
PAGE_STATUS_LABELS = {
    "ok": "OK",
    "image_only": "Image seule — aucun texte exploitable",
}
FILE_STATUS_LABELS = {
    "ok": "Analysé",
    "partial": "Partiellement analysé",
    "failed": "Non analysé",
}
ERROR_LABELS = {
    "upload_missing": "Fichier téléversé introuvable.",
    "no_usable_content": "Aucun contenu exploitable dans le dossier.",
    "no_extractable_text": "Aucun texte exploitable n'a pu être extrait.",
    "llm_configuration_error": "Clé API LLM non configurée.",
    "extraction_error": "Erreur pendant l'extraction des exigences.",
    "verification_error": "Erreur pendant la vérification.",
    "pipeline_error": "Erreur interne pendant l'analyse.",
}
UNSUPPORTED_REASONS = {
    "unsupported_type": "type non pris en charge",
    "encrypted": "archive chiffrée",
    "zip_entry_rejected": "entrée d'archive refusée",
    "docx_conversion_failed": "conversion DOCX en échec",
}
FAILED_WINDOW_REASONS = {
    "llm_validation_error": "réponse LLM invalide",
    "llm_timeout": "délai LLM dépassé",
    "llm_transport_error": "erreur réseau LLM",
}


def format_mad_filter(value: Any) -> str:
    if value is None or value == "":
        return "—"
    try:
        return format_mad(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return str(value)


def format_date_filter(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value)


def format_datetime_filter(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y à %H:%M")
    return str(value)


def state_info(state: str | None) -> dict:
    state = state or "queued"
    return {
        "state": state,
        "label": STATE_LABELS.get(state, state),
        "icon": STATE_ICONS.get(state, "?"),
        "active": is_active_state(state),
        "is_partial": state == "partial",
        "is_failed": state == "failed",
    }


def build_status(tender, files: list, image_only_pages: int) -> dict:
    info = state_info(tender.state)
    failed_windows = []
    for item in tender.failed_windows or []:
        if isinstance(item, dict):
            failed_windows.append({
                "page_start": item.get("page_start"),
                "page_end": item.get("page_end"),
                "reason": item.get("reason"),
                "reason_label": FAILED_WINDOW_REASONS.get(
                    item.get("reason"), item.get("reason") or "erreur"
                ),
                "file_id": item.get("file_id"),
            })
    unsupported = []
    for item in tender.unsupported_files or []:
        if isinstance(item, dict):
            unsupported.append({
                "original_name": item.get("original_name") or "?",
                "reason": item.get("reason") or "unsupported_type",
                "reason_label": UNSUPPORTED_REASONS.get(
                    item.get("reason"), item.get("reason") or "non analysé"
                ),
            })
    file_rows = []
    for sf in files:
        failed_pages = list(sf.failed_pages or [])
        file_rows.append({
            "id": sf.id,
            "original_name": sf.original_name,
            "type": sf.type,
            "page_count": sf.page_count,
            "status": sf.status,
            "status_label": FILE_STATUS_LABELS.get(sf.status, sf.status),
            "failure_reason": sf.failure_reason,
            "failed_pages": failed_pages,
        })
    error_message = tender.error_message
    return {
        **info,
        "tender_id": tender.id,
        "percent": int(tender.progress or 0),
        "partial": tender.state == "partial",
        "error_message": error_message,
        "error_label": ERROR_LABELS.get(error_message, error_message)
        if error_message else None,
        "truncated_at_page_limit": bool(tender.truncated_at_page_limit),
        "image_only_pages": image_only_pages,
        "failed_windows": failed_windows,
        "unsupported_files": unsupported,
        "files": file_rows,
    }


def decorate_check(check: dict) -> dict:
    decorated = dict(check)
    decorated["statut_icon"] = STATUT_ICONS.get(check.get("statut"), "?")
    decorated["review_label"] = REVIEW_LABELS.get(
        check.get("review_state"), "Non revu"
    )
    corrections = []
    for item in check.get("corrections") or []:
        corrections.append({
            "id": item.get("id"),
            "field": item.get("field"),
            "ancienne_valeur": _display_value(item.get("ancienne_valeur")),
            "nouvelle_valeur": _display_value(item.get("nouvelle_valeur")),
            "horodatage": format_datetime_filter(item.get("horodatage")),
        })
    decorated["corrections_display"] = corrections
    decorated["can_review"] = check.get("review_state") == "unreviewed"
    return decorated


def _display_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, dict):
        return ", ".join(f"{key}: {_display_value(val)}" for key, val in value.items())
    if isinstance(value, list):
        return ", ".join(_display_value(item) for item in value)
    return str(value)


def decorate_matrix(
    matrix: dict,
    gaps: dict,
    files: list,
    tender,
    selected_profile_id: str | None,
) -> dict:
    files_by_id = {sf.id: sf for sf in files}
    entries = []
    for entry in matrix.get("entries", []):
        source = entry.get("source") or {}
        file_id = source.get("file_id")
        entries.append({
            **entry,
            "check": decorate_check(entry.get("check") or {}),
            "verification_label": VERIFICATION_LABELS.get(
                entry.get("verification_state"), entry.get("verification_state") or "—"
            ),
            "source_file_name": files_by_id[file_id].original_name
            if file_id in files_by_id else None,
            "source_page": source.get("page"),
            "source_excerpt": source.get("extrait"),
            "source_file_id": file_id,
            "params_display": _pretty_params(entry.get("structured_params") or {}),
        })
    gap_rows = []
    for gap in gaps.get("gaps", []):
        source = gap.get("source") or {}
        file_id = source.get("file_id")
        gap_rows.append({
            **gap,
            "check": decorate_check(gap.get("check") or {}),
            "source_file_name": files_by_id[file_id].original_name
            if file_id in files_by_id else None,
            "source_page": source.get("page"),
            "source_file_id": file_id,
            "source_excerpt": source.get("extrait"),
        })
    passage_rows = []
    for passage in matrix.get("passages_a_controler", []):
        file_id = passage.get("file_id")
        passage_rows.append({
            **passage,
            "file_name": files_by_id[file_id].original_name
            if file_id in files_by_id else file_id,
        })
    tender_fields = matrix.get("tender", {})
    return {
        "entries": entries,
        "gaps": gap_rows,
        "passages": passage_rows,
        "alert": matrix.get("alerte_globale") or {},
        "partial": bool(matrix.get("partial")),
        "profile_id": matrix.get("profile_id"),
        "run_id": matrix.get("run_id"),
        "tender_fields": tender_fields,
        "date_limite": format_date_filter(tender_fields.get("date_limite")),
        "date_limite_state_label": VERIFICATION_LABELS.get(
            tender_fields.get("date_limite_state"), "Non vérifié"
        ),
        "caution_montant": format_mad_filter(tender_fields.get("caution_montant")),
        "caution_state_label": VERIFICATION_LABELS.get(
            tender_fields.get("caution_state"), "Non vérifié"
        ),
        "conflicts": [
            item.get("field")
            for item in (tender.conflicts or [])
            if isinstance(item, dict) and item.get("field")
        ],
        "selected_profile_id": selected_profile_id,
        "tender_id": tender.id,
    }


def _pretty_params(params: dict) -> str:
    if not params:
        return "{}"
    def render(value: Any) -> str:
        if isinstance(value, dict):
            if "valeur" in value or "brut" in value:
                parts = []
                if value.get("valeur") is not None:
                    parts.append(str(value.get("valeur")))
                if value.get("brut"):
                    parts.append(f"« {value.get('brut')} »")
                return " ".join(parts) or "—"
            return ", ".join(f"{k}: {render(v)}" for k, v in value.items())
        if value is None:
            return "null"
        if isinstance(value, bool):
            return "oui" if value else "non"
        return str(value)
    return "; ".join(f"{key} = {render(value)}" for key, value in params.items())
