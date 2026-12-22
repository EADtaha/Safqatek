"""Memo outline generation from award criteria only (steering §13, I5).

The LLM receives only award-criteria labels and weights (never tender text,
never the company profile). Local code validates the response shape and fills
named placeholders from the profile.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.ingestion.errors import ConfigurationError
from app.llm import call_llm as default_call_llm
from app.llm.errors import LLMTimeoutError, LLMTransportError
from app.outline.fill import fill_placeholders, profile_placeholders

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent.parent.parent / "prompts"
_PROMPT_TEMPLATE = (PROMPTS_DIR / "outline.txt").read_text(encoding="utf-8")

NOTICE = (
    "Plan généré à partir des critères d'attribution ; il doit être validé "
    "par un humain avant usage."
)


class OutlineError(RuntimeError):
    """Outline generation failed safely (message never contains profile data)."""


class OutlineSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    titre: str = Field(min_length=1, max_length=200)
    points: list[str] = Field(default_factory=list, max_length=15)

    @field_validator("titre")
    @classmethod
    def _strip_titre(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Titre vide.")
        return cleaned

    @field_validator("points")
    @classmethod
    def _clean_points(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for point in value:
            if not isinstance(point, str) or not point.strip() or len(point) > 500:
                raise ValueError("Point de plan invalide.")
            cleaned.append(point.strip())
        return cleaned


class OutlineResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sections: list[OutlineSection] = Field(min_length=1, max_length=8)


def _criteria_payload(criteres_attribution: Any) -> str:
    """Serialize ONLY award criteria labels/weights (never profile or page text)."""
    items: list[dict[str, Any]] = []
    for item in criteres_attribution or ():
        if not isinstance(item, dict):
            continue
        libelle = item.get("libelle")
        if not isinstance(libelle, str) or not libelle.strip():
            continue
        ponderation = item.get("ponderation")
        if isinstance(ponderation, bool) or not isinstance(ponderation, (int, float)):
            ponderation = None
        items.append({"libelle": libelle.strip()[:300], "ponderation": ponderation})
    return json.dumps(items, ensure_ascii=False)


def _parse(raw: str) -> tuple[OutlineResponse | None, str | None]:
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None, "JSON invalide."
    try:
        return OutlineResponse.model_validate(payload), None
    except ValidationError as exc:
        return None, f"Schéma invalide ({exc.error_count()} erreur(s))."


def generate_outline(
    criteres_attribution: Any,
    profile: Any,
    config: Any,
    *,
    llm_call: Callable[[str, Any], str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Call the LLM with award criteria only and fill placeholders locally."""
    call = llm_call or default_call_llm
    prompt = _PROMPT_TEMPLATE.replace("{criteres}", _criteria_payload(criteres_attribution))
    raw = None
    for attempt in range(2):
        try:
            raw = call(prompt, config)
        except ConfigurationError as exc:
            raise OutlineError("Clé API LLM non configurée.") from exc
        except (LLMTimeoutError, LLMTransportError) as exc:
            logger.warning("Outline generation transport failure (attempt %d)", attempt + 1)
            raise OutlineError("Le service LLM n'a pas répondu.") from exc
        except Exception as exc:
            logger.warning("Outline generation failure: %s", type(exc).__name__)
            raise OutlineError("Échec de la génération du plan.") from exc
        response, error = _parse(raw)
        if response is not None:
            break
        if attempt == 0:
            logger.info("Outline validation failed, retrying once: %s", error)
            prompt = prompt + f"\n\nPrevious response was invalid: {error}\nReturn valid JSON only."
    else:
        raise OutlineError("Le plan généré n'est pas conforme au schéma attendu.")

    values = profile_placeholders(profile)
    sections = [
        {
            "titre": fill_placeholders(section.titre, values),
            "points": [fill_placeholders(point, values) for point in section.points],
        }
        for section in response.sections
    ]
    stamp = now or datetime.now(timezone.utc)
    return {
        "sections": sections,
        "generated_at": stamp.isoformat(),
        "avertissement": NOTICE,
    }
