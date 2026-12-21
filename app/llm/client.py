"""LLM HTTP client.

Sends a prompt to the configured OpenAI-compatible chat completions endpoint
and returns the raw response string.

Security:
- ``LLM_API_KEY`` appears only in the ``Authorization`` header.
  It is never logged, never included in exception messages, never stored.
- Transport errors are wrapped in ``LLMTransportError``; the original
  exception message is sanitised before propagation.

Retry policy (transport errors only):
- Up to ``LLM_MAX_RETRIES_TRANSPORT`` retries with exponential backoff
  (1 s, 2 s, 4 s, …).
- Validation failures (bad JSON, schema mismatch) are NOT retried here;
  the orchestrator handles one schema-level retry.
"""

from __future__ import annotations

import logging
import time

import httpx

from app.ingestion.errors import ConfigurationError
from app.llm.errors import LLMTimeoutError, LLMTransportError

logger = logging.getLogger(__name__)

_BACKOFF_BASE_S = 1.0  # seconds; doubles each retry


def call_llm(prompt: str, config) -> str:  # type: ignore[type-arg]
    """Send *prompt* to the LLM and return the raw response content string.

    Args:
        prompt: Fully rendered prompt (window text already embedded).
        config: ``app.config.Config`` instance.

    Returns:
        Raw string content from the first choice of the chat completion.

    Raises:
        ConfigurationError:  ``LLM_API_KEY`` is empty.
        LLMTimeoutError:     Request exceeded ``LLM_TIMEOUT_S``.
        LLMTransportError:   Network error after all transport retries.
    """
    if not config.LLM_API_KEY:
        raise ConfigurationError(
            "LLM_API_KEY is not configured. Set it in .env or Config.LLM_API_KEY."
        )

    headers = {
        "Authorization": f"Bearer {config.LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": config.LLM_MODEL,
        "temperature": 0,
        "messages": [{"role": "user", "content": prompt}],
    }
    url = f"{config.LLM_PROVIDER.rstrip('/')}/chat/completions"

    last_error: Exception | None = None
    for attempt in range(config.LLM_MAX_RETRIES_TRANSPORT + 1):
        if attempt > 0:
            backoff = _BACKOFF_BASE_S * (2 ** (attempt - 1))
            logger.info("LLM transport retry %d/%d, backing off %.1fs",
                        attempt, config.LLM_MAX_RETRIES_TRANSPORT, backoff)
            time.sleep(backoff)

        try:
            response = httpx.post(
                url,
                headers=headers,
                json=payload,
                timeout=config.LLM_TIMEOUT_S,
            )
            response.raise_for_status()
            data = response.json()
            return data["choices"][0]["message"]["content"]

        except httpx.TimeoutException as exc:
            # Timeout is not retried — raise immediately.
            raise LLMTimeoutError(
                f"LLM request timed out after {config.LLM_TIMEOUT_S}s"
            ) from exc

        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            # Sanitise: never include the API key in the error message.
            safe_msg = _sanitise(str(exc), config.LLM_API_KEY)
            last_error = LLMTransportError(safe_msg)
            logger.warning("LLM transport error (attempt %d): %s", attempt + 1, safe_msg)

        except Exception as exc:
            safe_msg = _sanitise(str(exc), config.LLM_API_KEY)
            last_error = LLMTransportError(f"Unexpected LLM error: {safe_msg}")
            logger.warning("Unexpected LLM error (attempt %d): %s", attempt + 1, safe_msg)

    assert last_error is not None
    raise last_error


# ── Helpers ────────────────────────────────────────────────────────────────────

def _sanitise(text: str, api_key: str) -> str:
    """Remove *api_key* from *text* so it never leaks into error messages."""
    if api_key:
        text = text.replace(api_key, "***")
    return text

