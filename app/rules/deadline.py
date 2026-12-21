"""R1 — deadline global alert (steering §10).

Never a Check. Takes ``today`` explicitly (no system clock).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.verification.normalize import normalize_text

from app.rules.helpers import format_date, is_non_negative_int, resolve_deadline
from app.rules.models import GlobalAlert, RuleConfig


def _unique_missing(missing_documents: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for doc in missing_documents or []:
        if not isinstance(doc, str) or not doc.strip():
            continue
        key = normalize_text(doc)
        if key in seen:
            continue
        seen.add(key)
        result.append(doc)
    return result


def check_deadline_alert(
    today: date,
    date_limite: Any,
    missing_documents: list[str],
    rules_config: RuleConfig,
) -> GlobalAlert:
    """Global alert when days left < days needed for missing documents."""
    missing = _unique_missing(missing_documents)
    deadline, deadline_ok = resolve_deadline(date_limite)

    if isinstance(today, datetime):
        today = today.date()
    if not isinstance(today, date):
        return GlobalAlert(
            triggered=True,
            message="Alerte délai : date du jour invalide, délai non estimable.",
            days_left=None,
            days_needed=None,
            missing_documents=missing,
            unestimated_documents=list(missing),
        )

    days_left = (deadline - today).days if deadline_ok and deadline is not None else None

    estimates: dict[str, int] = {}
    for doc_type, days in (rules_config.days_needed or {}).items():
        if isinstance(doc_type, str) and is_non_negative_int(days):
            estimates[normalize_text(doc_type)] = days

    if not missing:
        if days_left is None:
            message = (
                "Aucune pièce manquante ; date limite non vérifiée "
                "(délai non estimable)."
            )
        else:
            message = (
                f"Aucune pièce manquante : aucune alerte de délai "
                f"(date limite le {format_date(deadline)})."
            )
        return GlobalAlert(
            triggered=False,
            message=message,
            days_left=days_left,
            days_needed=0,
            missing_documents=[],
            unestimated_documents=[],
        )

    unestimated = [doc for doc in missing if normalize_text(doc) not in estimates]

    if not deadline_ok or deadline is None:
        if unestimated:
            message = (
                f"Alerte délai : date limite non vérifiée et délai non estimable "
                f"pour {', '.join(unestimated)}."
            )
        else:
            needed_total = sum(estimates[normalize_text(doc)] for doc in missing)
            message = (
                f"Alerte délai : date limite non vérifiée ; {needed_total} jour(s) "
                f"estimé(s) nécessaires pour réunir les pièces manquantes "
                f"({', '.join(missing)}), délai non estimable."
            )
        return GlobalAlert(
            triggered=True,
            message=message,
            days_left=None,
            days_needed=(
                None
                if unestimated
                else sum(estimates[normalize_text(doc)] for doc in missing)
            ),
            missing_documents=missing,
            unestimated_documents=unestimated,
        )

    if unestimated:
        return GlobalAlert(
            triggered=True,
            message=(
                f"Alerte délai : délai non estimable pour {', '.join(unestimated)} "
                f"(estimation manquante) ; il reste {days_left} jour(s) avant la "
                f"date limite du {format_date(deadline)} pour réunir "
                f"{', '.join(missing)}."
            ),
            days_left=days_left,
            days_needed=None,
            missing_documents=missing,
            unestimated_documents=unestimated,
        )

    days_needed = sum(estimates[normalize_text(doc)] for doc in missing)
    triggered = days_left < days_needed
    if triggered:
        message = (
            f"Alerte délai : il reste {days_left} jour(s) avant la date limite du "
            f"{format_date(deadline)}, inférieur aux {days_needed} jour(s) estimés "
            f"pour réunir les pièces manquantes ({', '.join(missing)})."
        )
    else:
        message = (
            f"Délai suffisant : il reste {days_left} jour(s) avant la date limite du "
            f"{format_date(deadline)} pour {days_needed} jour(s) estimés nécessaires "
            f"aux pièces manquantes ({', '.join(missing)})."
        )
    return GlobalAlert(
        triggered=triggered,
        message=message,
        days_left=days_left,
        days_needed=days_needed,
        missing_documents=missing,
        unestimated_documents=[],
    )
