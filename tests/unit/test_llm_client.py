"""Unit tests for app.llm.client.call_llm."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.config import Config
from app.ingestion.errors import ConfigurationError
from app.llm.client import call_llm
from app.llm.errors import LLMTimeoutError, LLMTransportError


# ── Helpers ────────────────────────────────────────────────────────────────────

def cfg(**overrides) -> Config:
    c = Config()
    c.LLM_API_KEY = "sk-test-secret"
    c.LLM_PROVIDER = "https://api.example.com/v1"
    c.LLM_MODEL = "gpt-test"
    c.LLM_TIMEOUT_S = 10.0
    c.LLM_MAX_RETRIES_TRANSPORT = 2
    for k, v in overrides.items():
        setattr(c, k, v)
    return c


def ok_response(content: str = '{"ok": true}') -> MagicMock:
    mock = MagicMock()
    mock.raise_for_status = MagicMock()
    mock.json.return_value = {
        "choices": [{"message": {"content": content}}]
    }
    return mock


# ── Happy path ────────────────────────────────────────────────────────────────

def test_returns_llm_content():
    with patch("app.llm.client.httpx.post", return_value=ok_response('{"result": 1}')):
        result = call_llm("test prompt", cfg())
    assert result == '{"result": 1}'


def test_sends_correct_model():
    with patch("app.llm.client.httpx.post", return_value=ok_response()) as mock_post:
        call_llm("prompt", cfg())
    payload = mock_post.call_args.kwargs["json"]
    assert payload["model"] == "gpt-test"


def test_sends_temperature_zero():
    with patch("app.llm.client.httpx.post", return_value=ok_response()) as mock_post:
        call_llm("prompt", cfg())
    payload = mock_post.call_args.kwargs["json"]
    assert payload["temperature"] == 0


def test_sends_prompt_as_user_message():
    with patch("app.llm.client.httpx.post", return_value=ok_response()) as mock_post:
        call_llm("my prompt text", cfg())
    messages = mock_post.call_args.kwargs["json"]["messages"]
    assert messages[0]["role"] == "user"
    assert messages[0]["content"] == "my prompt text"


# ── Auth header ───────────────────────────────────────────────────────────────

def test_api_key_in_authorization_header():
    with patch("app.llm.client.httpx.post", return_value=ok_response()) as mock_post:
        call_llm("prompt", cfg())
    headers = mock_post.call_args.kwargs["headers"]
    assert headers["Authorization"] == "Bearer sk-test-secret"


def test_api_key_absent_from_exception_message():
    """The API key must never appear in exception messages."""
    err = httpx.TransportError("connection refused")
    with patch("app.llm.client.httpx.post", side_effect=err):
        with patch("app.llm.client.time.sleep"):  # skip backoff
            with pytest.raises(LLMTransportError) as exc_info:
                call_llm("prompt", cfg(LLM_MAX_RETRIES_TRANSPORT=0))
    assert "sk-test-secret" not in str(exc_info.value)


# ── Missing API key ───────────────────────────────────────────────────────────

def test_missing_api_key_raises_configuration_error():
    with pytest.raises(ConfigurationError):
        call_llm("prompt", cfg(LLM_API_KEY=""))


def test_missing_api_key_does_not_call_http():
    with patch("app.llm.client.httpx.post") as mock_post:
        with pytest.raises(ConfigurationError):
            call_llm("prompt", cfg(LLM_API_KEY=""))
    mock_post.assert_not_called()


# ── Timeout ───────────────────────────────────────────────────────────────────

def test_timeout_raises_llm_timeout_error():
    with patch("app.llm.client.httpx.post",
               side_effect=httpx.TimeoutException("timed out")):
        with pytest.raises(LLMTimeoutError):
            call_llm("prompt", cfg())


def test_timeout_is_not_retried():
    """Timeout must raise immediately — no sleep, no second attempt."""
    with patch("app.llm.client.httpx.post",
               side_effect=httpx.TimeoutException("timed out")) as mock_post:
        with patch("app.llm.client.time.sleep") as mock_sleep:
            with pytest.raises(LLMTimeoutError):
                call_llm("prompt", cfg(LLM_MAX_RETRIES_TRANSPORT=2))
    assert mock_post.call_count == 1
    mock_sleep.assert_not_called()


# ── Transport retries ─────────────────────────────────────────────────────────

def test_transport_error_retried_up_to_max():
    err = httpx.TransportError("connection refused")
    with patch("app.llm.client.httpx.post", side_effect=err) as mock_post:
        with patch("app.llm.client.time.sleep"):
            with pytest.raises(LLMTransportError):
                call_llm("prompt", cfg(LLM_MAX_RETRIES_TRANSPORT=2))
    # initial attempt + 2 retries = 3 calls total
    assert mock_post.call_count == 3


def test_transport_error_zero_retries():
    err = httpx.TransportError("refused")
    with patch("app.llm.client.httpx.post", side_effect=err) as mock_post:
        with patch("app.llm.client.time.sleep"):
            with pytest.raises(LLMTransportError):
                call_llm("prompt", cfg(LLM_MAX_RETRIES_TRANSPORT=0))
    assert mock_post.call_count == 1


def test_succeeds_on_second_attempt():
    """First call fails with transport error; second succeeds."""
    responses = [httpx.TransportError("refused"), ok_response('{"ok": 1}')]
    with patch("app.llm.client.httpx.post", side_effect=responses):
        with patch("app.llm.client.time.sleep"):
            result = call_llm("prompt", cfg(LLM_MAX_RETRIES_TRANSPORT=2))
    assert result == '{"ok": 1}'
