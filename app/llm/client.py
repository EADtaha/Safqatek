"""LLM HTTP client using the openai package.

Sends a prompt to the configured OpenAI-compatible endpoint and returns
the raw response string.

Configuration (all from .env / Config, nothing hardcoded):
  LLM_BASE_URL  — base URL of the OpenAI-compatible endpoint
  LLM_API_KEY   — API key; never logged, never in error messages
  LLM_MODEL     — model name

Security:
- ``LLM_API_KEY`` is passed only to the openai client constructor.
  It is never logged, never included in exception messages, never stored.
- Transport errors are wrapped in ``LLMTransportError``; the original
  exception message is sanitised before propagation.

Retry policy (single layer, via the openai SDK):
- max_retries=4 for connection errors and 5xx.
- 429 and Retry-After are handled by the SDK automatically.
- Timeouts are NOT retried — raised immediately as LLMTimeoutError.
- timeout=90 seconds.
- Validation failures (bad JSON, schema mismatch) are NOT retried here;
  the orchestrator handles one schema-level retry.
"""

from __future__ import annotations

import logging

import openai

from app.ingestion.errors import ConfigurationError
from app.llm.errors import LLMTimeoutError, LLMTransportError

logger = logging.getLogger(__name__)


def call_llm(prompt: str, config) -> str:  # type: ignore[type-arg]
    """Send *prompt* to the LLM and return the raw response content string.

    Args:
        prompt: Fully rendered prompt (window text already embedded).
        config: ``app.config.Config`` instance.

    Returns:
        Raw string content from the first choice of the chat completion.

    Raises:
        ConfigurationError:  ``LLM_API_KEY`` is empty.
        LLMTimeoutError:     Request exceeded the timeout.
        LLMTransportError:   Network/HTTP error after all SDK retries.
    """
    if not config.LLM_API_KEY:
        raise ConfigurationError(
            "LLM_API_KEY is not configured. Set it in .env or Config.LLM_API_KEY."
        )

    client = openai.OpenAI(
        api_key=config.LLM_API_KEY,
        base_url=config.LLM_BASE_URL,
        max_retries=4,
        timeout=90.0,
    )

    try:
        response = client.chat.completions.create(
            model=config.LLM_MODEL,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content

    except openai.APITimeoutError as exc:
        raise LLMTimeoutError("LLM request timed out") from exc

    except openai.APIConnectionError as exc:
        safe_msg = _sanitise(str(exc), config.LLM_API_KEY)
        logger.error("LLM connection error [%s]: %s", type(exc).__name__, safe_msg)
        raise LLMTransportError(f"LLM connection error: {safe_msg}") from exc

    except openai.RateLimitError as exc:
        safe_msg = _sanitise(str(exc), config.LLM_API_KEY)
        logger.error("LLM rate limit error [%s]: %s", type(exc).__name__, safe_msg)
        raise LLMTransportError(f"LLM rate limit: {safe_msg}") from exc

    except openai.APIStatusError as exc:
        safe_msg = _sanitise(str(exc), config.LLM_API_KEY)
        logger.error(
            "LLM API error [%s] status=%d: %s",
            type(exc).__name__, exc.status_code, safe_msg,
        )
        raise LLMTransportError(
            f"LLM API error (HTTP {exc.status_code}): {safe_msg}"
        ) from exc

    except Exception as exc:
        safe_msg = _sanitise(str(exc), config.LLM_API_KEY)
        logger.error("Unexpected LLM error [%s]: %s", type(exc).__name__, safe_msg)
        raise LLMTransportError(f"Unexpected LLM error: {safe_msg}") from exc


# ── Helpers ────────────────────────────────────────────────────────────────────

def _sanitise(text: str, api_key: str) -> str:
    """Remove *api_key* from *text* so it never leaks into error messages."""
    if api_key:
        text = text.replace(api_key, "***")
    return text

