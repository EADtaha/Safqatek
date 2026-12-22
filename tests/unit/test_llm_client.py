"""Unit tests for app.llm.client.call_llm.

The underlying HTTP layer is now the openai SDK, so we patch
openai.OpenAI to avoid real network calls.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.config import Config
from app.ingestion.errors import ConfigurationError
from app.llm.client import call_llm
from app.llm.errors import LLMTimeoutError, LLMTransportError


# ── Helpers ────────────────────────────────────────────────────────────────────

def cfg(**overrides) -> Config:
    c = Config()
    c.LLM_API_KEY = "sk-test-secret"
    c.LLM_BASE_URL = "https://api.example.com/v1"
    c.LLM_MODEL = "gpt-test"
    for k, v in overrides.items():
        setattr(c, k, v)
    return c


def _make_openai_response(content: str = '{"ok": true}') -> MagicMock:
    """Return a mock that looks like an openai.types.chat.ChatCompletion."""
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    response = MagicMock()
    response.choices = [choice]
    return response


def _patch_openai(response=None, side_effect=None):
    """Return a context manager that patches openai.OpenAI.

    The patched client's ``chat.completions.create`` either returns
    *response* or raises the given *side_effect*.
    """
    mock_client = MagicMock()
    if side_effect is not None:
        mock_client.chat.completions.create.side_effect = side_effect
    else:
        mock_client.chat.completions.create.return_value = (
            response or _make_openai_response()
        )
    return patch("app.llm.client.openai.OpenAI", return_value=mock_client)


# ── Happy path ────────────────────────────────────────────────────────────────

def test_returns_llm_content():
    with _patch_openai(_make_openai_response('{"result": 1}')):
        result = call_llm("test prompt", cfg())
    assert result == '{"result": 1}'


def test_sends_correct_model():
    with _patch_openai() as mock_cls:
        call_llm("prompt", cfg())
    client = mock_cls.return_value
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-test"


def test_sends_temperature_zero():
    with _patch_openai() as mock_cls:
        call_llm("prompt", cfg())
    client = mock_cls.return_value
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["temperature"] == 0


def test_sends_json_response_format():
    with _patch_openai() as mock_cls:
        call_llm("prompt", cfg())
    client = mock_cls.return_value
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs.get("response_format") == {"type": "json_object"}


def test_sends_prompt_as_user_message():
    with _patch_openai() as mock_cls:
        call_llm("my prompt text", cfg())
    client = mock_cls.return_value
    kwargs = client.chat.completions.create.call_args.kwargs
    messages = kwargs["messages"]
    assert messages[0]["role"] == "user"
    assert messages[0]["content"] == "my prompt text"


def test_client_constructed_with_correct_params():
    with _patch_openai() as mock_cls:
        call_llm("prompt", cfg())
    mock_cls.assert_called_once_with(
        api_key="sk-test-secret",
        base_url="https://api.example.com/v1",
        max_retries=4,
        timeout=90.0,
    )


# ── API key security ──────────────────────────────────────────────────────────

def test_api_key_absent_from_exception_message():
    """The API key must never appear in exception messages."""
    import openai as _openai
    err = _openai.APIConnectionError(request=MagicMock())
    with _patch_openai(side_effect=err):
        with pytest.raises(LLMTransportError) as exc_info:
            call_llm("prompt", cfg())
    assert "sk-test-secret" not in str(exc_info.value)


# ── Missing API key ───────────────────────────────────────────────────────────

def test_missing_api_key_raises_configuration_error():
    with pytest.raises(ConfigurationError):
        call_llm("prompt", cfg(LLM_API_KEY=""))


def test_missing_api_key_does_not_call_openai():
    with patch("app.llm.client.openai.OpenAI") as mock_cls:
        with pytest.raises(ConfigurationError):
            call_llm("prompt", cfg(LLM_API_KEY=""))
    mock_cls.assert_not_called()


# ── Timeout ───────────────────────────────────────────────────────────────────

def test_timeout_raises_llm_timeout_error():
    import openai as _openai
    err = _openai.APITimeoutError(request=MagicMock())
    with _patch_openai(side_effect=err):
        with pytest.raises(LLMTimeoutError):
            call_llm("prompt", cfg())


# ── Transport / status errors ─────────────────────────────────────────────────

def test_connection_error_raises_llm_transport_error():
    import openai as _openai
    err = _openai.APIConnectionError(request=MagicMock())
    with _patch_openai(side_effect=err):
        with pytest.raises(LLMTransportError):
            call_llm("prompt", cfg())


def test_rate_limit_error_raises_llm_transport_error():
    import openai as _openai
    mock_resp = MagicMock()
    mock_resp.status_code = 429
    mock_resp.headers = {}
    err = _openai.RateLimitError(
        "rate limited",
        response=mock_resp,
        body=None,
    )
    with _patch_openai(side_effect=err):
        with pytest.raises(LLMTransportError):
            call_llm("prompt", cfg())


def test_api_status_error_includes_http_status():
    import openai as _openai
    mock_resp = MagicMock()
    mock_resp.status_code = 503
    mock_resp.headers = {}
    err = _openai.APIStatusError(
        "service unavailable",
        response=mock_resp,
        body=None,
    )
    with _patch_openai(side_effect=err):
        with pytest.raises(LLMTransportError) as exc_info:
            call_llm("prompt", cfg())
    assert "503" in str(exc_info.value)
