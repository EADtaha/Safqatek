"""Analysis, review persistence and matrix/gap assembly services.

Routes stay thin; all business logic lives here. Machine checks and corrections
are never overwritten: review actions append a Correction row and the effective
check is recomputed by replaying the log (steering §11, I7).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import (
    Check as DBCheck,
    CompanyProfile,
    Correction as DBCorrection,
    Page as DBPage,
    Requirement as DBRequirement,
    Tender,
)
from app.review import (
    Correction,
    CorrectionLog,
    EffectiveCheck,
    ReviewError,
    confirm_check,
    correct_check_field,
    correct_parameter,
    reject_check,
    replay_check,
)
from app.rules import (
    CautionProvisoire,
    Check as PureCheck,
    DateLimite,
    Document,
    Guarantee,
    Profile,
    Qualification,
    Reference,
    Requirement,
    check_caution,
    check_deadline_alert,
    evaluate_requirement,
)
from app.verification import find_omission_candidates

GRAVITY_ORDER = {"éliminatoire": 0, "majeur": 1, "mineur": 2}


@dataclass(frozen=True)
class RunInfo:
    run_id: str
    profile_id: str


# ── JSON-safe serialization (Decimal as exact string, never float) ─────────────

def json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


# ── DB <-> pure model adapters ─────────────────────────────────────────────────

def profile_to_pure(profile: CompanyProfile) -> Profile:
    return Profile(
        id=profile.id,
        documents=[
            Document(type=doc.type, date_expiration=doc.date_expiration)
            for doc in profile.documents
        ],
        references=[
            Reference(
                objet=ref.objet or "",
                montant=ref.montant,
                annee=ref.annee,
                client=ref.client or "",
            )
            for ref in profile.references
        ],
        qualifications=[
            Qualification(secteur=q.secteur, classe=q.classe)
            for q in profile.qualifications
        ],
        guarantees=[
            Guarantee(
                tender_reference=g.tender_reference or "",
                montant=g.montant,
                forme=g.forme or "",
            )
            for g in profile.guarantees
        ],
    )


def requirement_to_pure(req: DBRequirement) -> Requirement:
    return Requirement(
        id=req.id,
        categorie=req.categorie,
        texte=req.texte,
        eliminatoire=bool(req.eliminatoire),
        confiance=float(req.confiance),
        verification_state=req.verification_state,  # type: ignore[arg-type]
        structured_params=dict(req.structured_params or {}),
    )


def deadline_to_pure(tender: Tender) -> DateLimite | None:
    if tender.date_limite_state is None:
        return None
    return DateLimite(
        valeur=tender.date_limite,
        verification_state=tender.date_limite_state,  # type: ignore[arg-type]
        brut=tender.date_limite_brut,
    )


def caution_to_pure(tender: Tender) -> CautionProvisoire | None:
    if (
        tender.caution_state is None
        and tender.caution_montant is None
        and tender.caution_forme is None
        and tender.caution_brut is None
    ):
        return None
    state = tender.caution_state or "failed"
    return CautionProvisoire(
        montant=tender.caution_montant,
        forme=tender.caution_forme,
        verification_state=state,  # type: ignore[arg-type]
    )


def _utc_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _db_correction_to_pure(correction: DBCorrection) -> Correction:
    return Correction(
        id=correction.id,
        check_id=correction.check_id,
        field=correction.field,
        ancienne_valeur=correction.ancienne_valeur,
        nouvelle_valeur=correction.nouvelle_valeur,
        horodatage=_utc_aware(correction.horodatage),
    )


def load_correction_log(session: Session, check_id: str) -> CorrectionLog:
    rows = session.execute(
        select(DBCorrection)
        .where(DBCorrection.check_id == check_id)
        .order_by(DBCorrection.horodatage.asc(), DBCorrection.id.asc())
    ).scalars().all()
    log = CorrectionLog()
    for row in rows:
        log.append(_db_correction_to_pure(row))
    return log


def _check_to_pure(check: DBCheck) -> PureCheck:
    return PureCheck(
        id=check.id,
        requirement_id=check.requirement_id,
        profile_id=check.profile_id,
        rule_id=check.rule_id,
        statut=check.statut,  # type: ignore[arg-type]
        justification=check.justification,
        gravite=check.gravite,  # type: ignore[arg-type]
        review_state="unreviewed",
        warnings=list(check.warnings or []),
    )


def effective_check(
    session: Session,
    db_check: DBCheck,
    tender: Tender,
    profile_pure: Profile,
    config: Any,
    domain: Any,
) -> EffectiveCheck:
    requirement_pure = None
    if db_check.requirement_id is not None:
        req = session.get(DBRequirement, db_check.requirement_id)
        if req is not None:
            requirement_pure = requirement_to_pure(req)
    log = load_correction_log(session, db_check.id)
    return replay_check(
        log,
        _check_to_pure(db_check),
        requirement_pure,  # type: ignore[arg-type]
        profile_pure,
        deadline_to_pure(tender),
        config,
        domain,
    )


# ── Check runs ─────────────────────────────────────────────────────────────────

def run_checks(
    session: Session,
    tender: Tender,
    profile_db: CompanyProfile,
    config: Any,
    domain: Any,
) -> RunInfo:
    """Evaluate all stored verification results and append a new check run."""
    run_id = uuid4().hex
    profile_pure = profile_to_pure(profile_db)
    deadline = deadline_to_pure(tender)

    requirements = session.execute(
        select(DBRequirement)
        .where(DBRequirement.tender_id == tender.id)
        .order_by(DBRequirement.file_id.asc(), DBRequirement.page.asc(), DBRequirement.id.asc())
    ).scalars().all()

    for req_db in requirements:
        pure_check = evaluate_requirement(
            requirement_to_pure(req_db), profile_pure, deadline, config, domain
        )
        session.add(DBCheck(
            tender_id=tender.id,
            requirement_id=req_db.id,
            profile_id=profile_db.id,
            rule_id=pure_check.rule_id,
            statut=pure_check.statut,
            justification=pure_check.justification,
            gravite=pure_check.gravite,
            review_state="unreviewed",
            warnings=list(pure_check.warnings),
            run_id=run_id,
        ))

    caution = caution_to_pure(tender)
    if caution is not None:
        pure_check = check_caution(
            caution,
            profile_pure,
            config,
            domain,
            tender.reference or "",
        )
        session.add(DBCheck(
            tender_id=tender.id,
            requirement_id=None,
            profile_id=profile_db.id,
            rule_id=pure_check.rule_id,
            statut=pure_check.statut,
            justification=pure_check.justification,
            gravite=pure_check.gravite,
            review_state="unreviewed",
            warnings=list(pure_check.warnings),
            run_id=run_id,
        ))

    created_at = datetime.now(timezone.utc)
    runs = list(tender.runs or [])
    runs.append({
        "run_id": run_id,
        "profile_id": profile_db.id,
        "created_at": created_at,
    })
    tender.runs = runs
    if tender.state == "ready":
        tender.state = "done"
    session.commit()
    return RunInfo(run_id=run_id, profile_id=profile_db.id)


def latest_run(
    session: Session, tender: Tender, profile_id: str | None = None
) -> RunInfo | None:
    """Latest recorded check run for *tender* (optionally for one profile)."""
    for item in reversed(list(tender.runs or [])):
        if not isinstance(item, dict):
            continue
        if profile_id is not None and item.get("profile_id") != profile_id:
            continue
        run_id = item.get("run_id")
        owner = item.get("profile_id")
        if isinstance(run_id, str) and isinstance(owner, str):
            return RunInfo(run_id=run_id, profile_id=owner)
    return None


# ── Review persistence ─────────────────────────────────────────────────────────

def apply_review(
    session: Session,
    check_id: str,
    *,
    action: str,
    field: str | None = None,
    value: Any = None,
    config: Any,
    domain: Any,
) -> EffectiveCheck:
    db_check = session.get(DBCheck, check_id)
    if db_check is None:
        raise ReviewError("Contrôle introuvable.")
    tender = session.get(Tender, db_check.tender_id)
    profile_db = session.get(CompanyProfile, db_check.profile_id)
    if tender is None or profile_db is None:
        raise ReviewError("Contrôle incomplet.")
    requirement_pure = None
    if db_check.requirement_id is not None:
        req_db = session.get(DBRequirement, db_check.requirement_id)
        if req_db is not None:
            requirement_pure = requirement_to_pure(req_db)

    pure_check = _check_to_pure(db_check)
    log = load_correction_log(session, db_check.id)
    timestamp = datetime.now(timezone.utc)
    correction_id = uuid4().hex

    if action == "confirm":
        correction = confirm_check(
            log, pure_check, horodatage=timestamp, correction_id=correction_id
        )
    elif action == "reject":
        correction = reject_check(
            log, pure_check, horodatage=timestamp, correction_id=correction_id
        )
    elif action == "correct":
        if not isinstance(field, str) or not field:
            raise ReviewError("Champ de correction requis.")
        if field.startswith("structured_params."):
            if requirement_pure is None:
                raise ReviewError("Aucune exigence associée à ce contrôle.")
            name = field[len("structured_params."):]
            correction = correct_parameter(
                log, pure_check, requirement_pure, name, value,
                horodatage=timestamp, correction_id=correction_id,
            )
        else:
            correction = correct_check_field(
                log, pure_check, field, value,
                horodatage=timestamp, correction_id=correction_id,
            )
    else:
        raise ReviewError("Action de revue invalide.")

    session.add(DBCorrection(
        id=correction.id,
        check_id=db_check.id,
        field=correction.field,
        ancienne_valeur=correction.ancienne_valeur,
        nouvelle_valeur=correction.nouvelle_valeur,
        horodatage=correction.horodatage,
    ))
    session.commit()
    return effective_check(
        session, db_check, tender, profile_to_pure(profile_db), config, domain
    )


# ── Matrix / gaps ──────────────────────────────────────────────────────────────

def local_today(config: Any) -> date:
    return datetime.now(ZoneInfo(config.TIMEZONE)).date()


def _effective_doc_type(req: DBRequirement, corrections: tuple[Correction, ...]) -> str | None:
    params = dict(req.structured_params or {})
    value = params.get("required_doc_type")
    for correction in corrections:
        if correction.field == "structured_params.required_doc_type":
            value = correction.nouvelle_valeur
    return value if isinstance(value, str) and value.strip() else None


def _correction_json(correction: Correction) -> dict:
    return json_safe({
        "id": correction.id,
        "field": correction.field,
        "ancienne_valeur": correction.ancienne_valeur,
        "nouvelle_valeur": correction.nouvelle_valeur,
        "horodatage": correction.horodatage,
    })


def effective_check_json(effective: EffectiveCheck) -> dict:
    return json_safe({
        "id": effective.machine_check.id,
        "rule_id": effective.rule_id,
        "statut": effective.statut,
        "justification": effective.justification,
        "gravite": effective.gravite,
        "review_state": effective.review_state,
        "profile_id": effective.machine_check.profile_id,
        "requirement_id": effective.machine_check.requirement_id,
        "warnings": list(effective.warnings),
        "corrections": [_correction_json(c) for c in effective.corrections],
    })


def build_matrix(
    session: Session,
    tender: Tender,
    profile_db: CompanyProfile,
    run: RunInfo,
    config: Any,
    domain: Any,
    *,
    today: date | None = None,
) -> dict:
    """Compliance matrix for one check run, with corrections replayed."""
    profile_pure = profile_to_pure(profile_db)
    deadline = deadline_to_pure(tender)
    day = today if today is not None else local_today(config)

    checks = session.execute(
        select(DBCheck)
        .where(DBCheck.tender_id == tender.id, DBCheck.run_id == run.run_id)
        .order_by(DBCheck.created_at.asc(), DBCheck.id.asc())
    ).scalars().all()
    by_requirement = {
        check.requirement_id: check for check in checks if check.requirement_id is not None
    }
    caution_check = next(
        (check for check in checks if check.requirement_id is None), None
    )

    requirements = session.execute(
        select(DBRequirement)
        .where(DBRequirement.tender_id == tender.id)
        .order_by(
            DBRequirement.file_id.asc(), DBRequirement.page.asc(), DBRequirement.id.asc()
        )
    ).scalars().all()

    entries: list[dict] = []
    missing_docs: list[str] = []
    for req in requirements:
        db_check = by_requirement.get(req.id)
        if db_check is None:
            continue
        effective = effective_check(
            session, db_check, tender, profile_pure, config, domain
        )
        if (
            effective.statut == "Manquant"
            and "R2" in effective.rule_id.split("+")
        ):
            doc_type = _effective_doc_type(req, effective.corrections)
            if doc_type and doc_type not in missing_docs:
                missing_docs.append(doc_type)
        entries.append(json_safe({
            "requirement_id": req.id,
            "categorie": req.categorie,
            "texte": req.texte,
            "eliminatoire": bool(req.eliminatoire),
            "confiance": float(req.confiance),
            "verification_state": req.verification_state,
            "structured_params": req.structured_params or {},
            "source": {
                "file_id": req.file_id,
                "page": req.page,
                "extrait": req.extrait_source,
            },
            "check": effective_check_json(effective),
        }))

    if caution_check is not None:
        effective = effective_check(
            session, caution_check, tender, profile_pure, config, domain
        )
        entries.append(json_safe({
            "requirement_id": None,
            "categorie": "financier",
            "texte": "Caution provisoire",
            "eliminatoire": False,
            "confiance": None,
            "verification_state": tender.caution_state,
            "structured_params": {},
            "source": {
                "file_id": tender.caution_file_id,
                "page": tender.caution_page,
                "extrait": tender.caution_brut,
            },
            "check": effective_check_json(effective),
        }))

    alert = check_deadline_alert(day, deadline, missing_docs, domain)

    pages_rows = session.execute(
        select(DBPage).where(DBPage.tender_id == tender.id)
    ).scalars().all()
    omissions = find_omission_candidates(
        list(pages_rows),
        list(requirements),
        list(getattr(domain, "eliminatory_keywords", ()) or ()),
    )

    return json_safe({
        "tender_id": tender.id,
        "profile_id": profile_db.id,
        "run_id": run.run_id,
        "state": tender.state,
        "partial": tender.state == "partial",
        "tender": {
            "reference": tender.reference,
            "maitre_ouvrage": tender.maitre_ouvrage,
            "objet": tender.objet,
            "date_limite": tender.date_limite,
            "date_limite_state": tender.date_limite_state,
            "date_limite_brut": tender.date_limite_brut,
            "date_limite_page": tender.date_limite_page,
            "date_limite_file_id": tender.date_limite_file_id,
            "caution_montant": tender.caution_montant,
            "caution_forme": tender.caution_forme,
            "caution_state": tender.caution_state,
            "caution_brut": tender.caution_brut,
            "caution_page": tender.caution_page,
            "caution_file_id": tender.caution_file_id,
        },
        "entries": entries,
        "alerte_globale": {
            "triggered": alert.triggered,
            "message": alert.message,
            "days_left": alert.days_left,
            "days_needed": alert.days_needed,
            "missing_documents": alert.missing_documents,
            "unestimated_documents": alert.unestimated_documents,
        },
        "passages_a_controler": [
            {"file_id": item.file_id, "page": item.page, "keyword": item.keyword}
            for item in omissions
        ],
    })


def build_gaps(matrix: dict) -> dict:
    gaps = []
    for entry in matrix.get("entries", []):
        check = entry.get("check") or {}
        if check.get("statut") == "Conforme":
            continue
        gaps.append({
            "requirement_id": entry.get("requirement_id"),
            "texte": entry.get("texte"),
            "categorie": entry.get("categorie"),
            "eliminatoire": entry.get("eliminatoire"),
            "source": entry.get("source"),
            "check": check,
        })
    gravity = {"éliminatoire": 0, "majeur": 1, "mineur": 2}
    gaps.sort(key=lambda item: gravity.get(item["check"].get("gravite", ""), 99))
    return json_safe({
        "tender_id": matrix.get("tender_id"),
        "profile_id": matrix.get("profile_id"),
        "run_id": matrix.get("run_id"),
        "partial": matrix.get("partial"),
        "gaps": gaps,
        "alerte_globale": matrix.get("alerte_globale"),
        "passages_a_controler": matrix.get("passages_a_controler", []),
    })
