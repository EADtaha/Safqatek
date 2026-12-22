"""Extraction orchestrator.

Drives the per-window LLM extraction loop:
  build cache key → check cache → call LLM → validate → one retry → record failure.

This module imports from ``app.llm`` but never from ``app.db``, ``app.api``
or ``app.ui`` (purity requirement §7).

Logging policy: window page ranges and error codes are logged;
window text, extracted content, and anything resembling profile data are never logged.
"""

from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from app.extraction.models import (
    ExtractedRequirement,
    FailedWindow,
    TenderFields,
)
from app.extraction.windower import Window
from app.llm.cache import DiskCache
from app.llm.errors import LLMTimeoutError, LLMTransportError
from app.llm.schema import LLMResponse, LLMTender

logger = logging.getLogger(__name__)

FailureReason = Literal["llm_validation_error", "llm_timeout", "llm_transport_error"]

# Loaded once at import time so every call uses the same version.
_PROMPTS_DIR = Path(__file__).parent.parent.parent / "prompts"


def _load_prompt_template() -> str:
    return (_PROMPTS_DIR / "extract.txt").read_text(encoding="utf-8")


def _load_schema_version() -> str:
    return (_PROMPTS_DIR / "_version.txt").read_text(encoding="utf-8").strip()


_PROMPT_TEMPLATE: str = _load_prompt_template()
_SCHEMA_VERSION: str = _load_schema_version()


# ── Public function ────────────────────────────────────────────────────────────

def run_extraction(
    windows: list[Window],
    config,  # app.config.Config
) -> tuple[list[ExtractedRequirement], TenderFields, list[FailedWindow]]:
    """Extract requirements from all *windows*, sequentially with a fixed interval.

    Args:
        windows: Ordered list of windows from ``build_windows()``.
        config:  ``app.config.Config`` with LLM and cache settings.

    Returns:
        Tuple of (requirements, tender_fields, failed_windows).
        ``failed_windows`` is never empty-silently — every window that fails
        after all retries appears here (invariant I6).
    """
    cache = DiskCache(config.CACHE_DIR)
    requirements: list[ExtractedRequirement] = []
    tender_fields = TenderFields()
    failed_windows: list[FailedWindow] = []

    for idx, window in enumerate(windows):
        # Apply inter-window interval on all windows except the first,
        # but only when the window was not served from cache.
        reqs, failure, served_from_cache = _process_window(window, config, cache, tender_fields)
        if failure is not None:
            failed_windows.append(failure)
        else:
            requirements.extend(reqs)

        # Rate-limit: sleep between consecutive live LLM calls.
        interval = getattr(config, "LLM_WINDOW_INTERVAL_S", 7.0)
        if (
            idx < len(windows) - 1   # not the last window
            and not served_from_cache  # only after a real LLM call
            and interval > 0
        ):
            time.sleep(interval)

    return requirements, tender_fields, failed_windows


# ── Per-window logic ──────────────────────────────────────────────────────────

def _process_window(
    window: Window,
    config,
    cache: DiskCache,
    tender_fields: TenderFields,
) -> tuple[list[ExtractedRequirement], FailedWindow | None, bool]:
    """Process one window.

    Returns ``(requirements, None, served_from_cache)`` on success and
    ``([], FailedWindow, False)`` on failure.
    Only validated LLM output is written to the cache.
    """

    cache_key = _cache_key(window, config)
    prompt = _PROMPT_TEMPLATE.replace("{text}", window.text)

    # ── Cache lookup (only validated output is ever stored) ───────────────────
    response = None
    served_from_cache = False
    raw_json = cache.get(cache_key)
    if raw_json is not None:
        response, _ = _validate(raw_json)
        if response is None:
            logger.warning(
                "Window p%d–p%d: cached response failed validation, calling LLM",
                window.page_start, window.page_end,
            )
        else:
            served_from_cache = True

    # ── Call LLM (one validation retry) ───────────────────────────────────────
    if response is None:
        from app.llm.client import call_llm  # imported here to keep purity boundary

        try:
            raw_json = call_llm(prompt, config)
        except LLMTimeoutError as exc:
            logger.error(
                "Window p%d–p%d (file %s): LLM timeout — %s",
                window.page_start, window.page_end, window.file_id, exc,
            )
            return [], _failed_window(window, "llm_timeout", str(exc)), False
        except LLMTransportError as exc:
            logger.error(
                "Window p%d–p%d (file %s): transport error — %s",
                window.page_start, window.page_end, window.file_id, exc,
            )
            return [], _failed_window(window, "llm_transport_error", str(exc)), False

        # Validate JSON with Pydantic (one retry on failure).
        response, error = _validate(raw_json)
        if response is None:
            logger.info("Window p%d–p%d: validation failed, retrying once",
                        window.page_start, window.page_end)
            retry_prompt = (
                prompt
                + f"\n\nPrevious response was invalid: {error}\nReturn valid JSON only."
            )
            try:
                raw_json = call_llm(retry_prompt, config)
            except LLMTimeoutError as exc:
                logger.error(
                    "Window p%d–p%d (file %s): LLM timeout on retry — %s",
                    window.page_start, window.page_end, window.file_id, exc,
                )
                return [], _failed_window(window, "llm_timeout", str(exc)), False
            except LLMTransportError as exc:
                logger.error(
                    "Window p%d–p%d (file %s): transport error on retry — %s",
                    window.page_start, window.page_end, window.file_id, exc,
                )
                return [], _failed_window(window, "llm_transport_error", str(exc)), False

            response, error = _validate(raw_json)
            if response is None:
                logger.warning("Window p%d–p%d: validation failed after retry",
                               window.page_start, window.page_end)
                return [], _failed_window(window, "llm_validation_error", error or "unknown"), False

        # Cache only validated responses, under the main key.
        cache.put(cache_key, raw_json)

    # ── Map to internal models ────────────────────────────────────────────────
    reqs = _map_requirements(response, window)
    _merge_tender_fields_from_llm(tender_fields, response.tender, window)
    _merge_criteres(tender_fields, response, window)

    logger.info("Window p%d–p%d: extracted %d requirements",
                window.page_start, window.page_end, len(reqs))
    return reqs, None, served_from_cache


def _failed_window(window: Window, reason: FailureReason, detail: str) -> FailedWindow:
    return FailedWindow(
        page_start=window.page_start,
        page_end=window.page_end,
        file_id=window.file_id,
        reason=reason,
        detail=detail,
    )



# ── Helpers ────────────────────────────────────────────────────────────────────

def _cache_key(window: Window, config) -> str:
    key_input = (
        window.text
        + _PROMPT_TEMPLATE          # prompt version baked in via its content
        + _SCHEMA_VERSION
        + config.LLM_MODEL
    ).encode("utf-8")
    return hashlib.sha256(key_input).hexdigest()


def _validate(raw_json: str) -> tuple[LLMResponse | None, str | None]:
    try:
        return LLMResponse.model_validate_json(raw_json), None
    except (ValidationError, ValueError) as exc:
        return None, str(exc)


def _map_requirements(response: LLMResponse, window: Window) -> list[ExtractedRequirement]:
    result = []
    for llm_req in response.requirements:
        result.append(ExtractedRequirement(
            categorie=llm_req.categorie,
            texte=llm_req.texte,
            eliminatoire=llm_req.eliminatoire,
            file_id=window.file_id,
            page=llm_req.source.page,
            extrait_source=llm_req.source.extrait,
            confiance=llm_req.confiance,
            structured_params=llm_req.structured_params.model_dump(),
        ))
    return result


def _merge_tender_fields_from_llm(
    accumulated: TenderFields,
    new: LLMTender,
    window: Window,
) -> None:
    """Merge scalar tender fields; record conflicts instead of overwriting."""
    _merge_scalar(accumulated, "reference", new.reference, window)
    _merge_scalar(accumulated, "maitre_ouvrage", new.maitre_ouvrage, window)
    _merge_scalar(accumulated, "objet", new.objet, window)

    if new.date_limite is not None:
        new_val = new.date_limite.model_dump()
        new_val["file_id"] = window.file_id
        if accumulated.date_limite is None:
            accumulated.date_limite = new_val
        elif accumulated.date_limite != new_val:
            accumulated.conflicts.append({
                "field": "date_limite",
                "value_a": accumulated.date_limite,
                "value_b": new_val,
                "window_b": {"page_start": window.page_start, "page_end": window.page_end},
            })

    if new.caution_provisoire is not None:
        new_val = new.caution_provisoire.model_dump()
        new_val["file_id"] = window.file_id
        if accumulated.caution_provisoire is None:
            accumulated.caution_provisoire = new_val
        elif accumulated.caution_provisoire != new_val:
            accumulated.conflicts.append({
                "field": "caution_provisoire",
                "value_a": accumulated.caution_provisoire,
                "value_b": new_val,
                "window_b": {"page_start": window.page_start, "page_end": window.page_end},
            })


def _merge_scalar(
    accumulated: TenderFields,
    field: str,
    new_value: str | None,
    window: Window,
) -> None:
    if new_value is None:
        return
    current = getattr(accumulated, field)
    if current is None:
        setattr(accumulated, field, new_value)
    elif current != new_value:
        accumulated.conflicts.append({
            "field": field,
            "value_a": current,
            "value_b": new_value,
            "window_b": {"page_start": window.page_start, "page_end": window.page_end},
        })


def _merge_criteres(
    accumulated: TenderFields,
    response: LLMResponse,
    window: Window,
) -> None:
    for critere in response.criteres_attribution:
        entry = critere.model_dump()
        if entry not in accumulated.criteres_attribution:
            accumulated.criteres_attribution.append(entry)

