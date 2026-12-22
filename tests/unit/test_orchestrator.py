"""Unit tests for app.extraction.orchestrator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import Config
from app.extraction import extract
from app.extraction.orchestrator import run_extraction
from app.extraction.windower import build_windows
from app.ingestion.models import Page
from app.llm.errors import LLMTimeoutError, LLMTransportError


# ── Helpers ────────────────────────────────────────────────────────────────────

def cfg(tmp_path: Path) -> Config:
    c = Config()
    c.CACHE_DIR = str(tmp_path / "cache")
    c.LLM_WINDOW_INTERVAL_S = 0.0  # no sleep in tests
    return c


def make_windows(pages: list[tuple[str, int, str]], config: Config):
    page_objs = [
        Page(file_id=file_id, num=num, method="native", text=text)
        for file_id, num, text in pages
    ]
    return build_windows(page_objs, config)


def valid_payload(
    page: int = 1,
    extrait: str = "Fournir le registre du commerce.",
    texte: str = "Fournir le registre du commerce.",
    reference: str | None = None,
) -> str:
    return json.dumps({
        "tender": {
            "reference": reference,
            "maitre_ouvrage": None,
            "objet": None,
            "date_limite": None,
            "caution_provisoire": None,
        },
        "requirements": [
            {
                "categorie": "administratif",
                "texte": texte,
                "eliminatoire": False,
                "source": {"page": page, "extrait": extrait},
                "confiance": 0.9,
                "structured_params": {},
            }
        ],
        "criteres_attribution": [],
    })


def install_fake_llm(monkeypatch, responses):
    """Patch app.llm.client.call_llm with a scripted sequence of responses/exceptions."""
    calls: list[str] = []
    queue = list(responses)

    def fake_call_llm(prompt: str, config) -> str:
        calls.append(prompt)
        if not queue:
            raise AssertionError("call_llm called more times than expected")
        outcome = queue.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr("app.llm.client.call_llm", fake_call_llm)
    return calls


# ── Success path ──────────────────────────────────────────────────────────────

def test_success_returns_requirements_and_no_failed_windows(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "Fournir le registre du commerce.")], c)
    install_fake_llm(monkeypatch, [valid_payload()])

    reqs, tender, failed = run_extraction(windows, c)

    assert len(reqs) == 1
    assert reqs[0].page == 1
    assert reqs[0].file_id == "file-a"
    assert failed == []


def test_success_maps_tender_fields(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "Appel d'offres n° 05/2026")], c)
    install_fake_llm(monkeypatch, [valid_payload(reference="05/2026")])

    _, tender, _ = run_extraction(windows, c)

    assert tender.reference == "05/2026"


def test_cache_hit_skips_llm(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "Fournir le registre du commerce.")], c)
    install_fake_llm(monkeypatch, [valid_payload()])

    reqs_first, _, failed_first = run_extraction(windows, c)
    assert len(reqs_first) == 1
    assert failed_first == []

    # Second run must hit the cache and never call the LLM.
    install_fake_llm(monkeypatch, [AssertionError("LLM should not be called on cache hit")])
    reqs_second, _, failed_second = run_extraction(windows, c)

    assert len(reqs_second) == 1
    assert failed_second == []


# ── Failure paths (invariant I6) ──────────────────────────────────────────────

def test_llm_timeout_recorded_as_failed_window(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "text")], c)
    install_fake_llm(monkeypatch, [LLMTimeoutError("timed out after 60s")])

    reqs, _, failed = run_extraction(windows, c)

    assert reqs == []
    assert len(failed) == 1
    assert failed[0].reason == "llm_timeout"
    assert failed[0].page_start == 1
    assert failed[0].page_end == 1
    assert failed[0].file_id == "file-a"


def test_llm_transport_error_recorded_as_failed_window(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "text")], c)
    install_fake_llm(monkeypatch, [LLMTransportError("connection refused")])

    reqs, _, failed = run_extraction(windows, c)

    assert reqs == []
    assert len(failed) == 1
    assert failed[0].reason == "llm_transport_error"


def test_validation_failure_retries_once_and_caches_valid_result(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "Fournir le registre du commerce.")], c)
    calls = install_fake_llm(monkeypatch, ["not json at all", valid_payload()])

    reqs, _, failed = run_extraction(windows, c)

    assert len(reqs) == 1
    assert failed == []
    assert len(calls) == 2
    assert "Previous response was invalid" in calls[1]

    # The validated retry response is cached under the main key: no LLM call next time.
    install_fake_llm(monkeypatch, [AssertionError("cache miss after validated retry")])
    reqs_again, _, failed_again = run_extraction(windows, c)
    assert len(reqs_again) == 1
    assert failed_again == []


def test_validation_failure_twice_records_failed_window_and_caches_nothing(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "text")], c)
    calls = install_fake_llm(monkeypatch, ["{}", "{}"])

    reqs, _, failed = run_extraction(windows, c)

    assert reqs == []
    assert len(calls) == 2
    assert len(failed) == 1
    assert failed[0].reason == "llm_validation_error"
    assert failed[0].detail

    cache_dir = Path(c.CACHE_DIR)
    cached_files = list(cache_dir.glob("*.json")) if cache_dir.exists() else []
    assert cached_files == []


def test_retry_timeout_recorded_with_timeout_reason(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "text")], c)
    install_fake_llm(monkeypatch, ["{}", LLMTimeoutError("timed out")])

    _, _, failed = run_extraction(windows, c)

    assert len(failed) == 1
    assert failed[0].reason == "llm_timeout"


def test_retry_transport_error_recorded_as_transport_error(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "text")], c)
    install_fake_llm(monkeypatch, ["{}", LLMTransportError("network down")])

    _, _, failed = run_extraction(windows, c)

    assert len(failed) == 1
    assert failed[0].reason == "llm_transport_error"


def test_invalid_cached_response_is_replaced_by_fresh_valid_call(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    windows = make_windows([("file-a", 1, "Fournir le registre du commerce.")], c)

    # Simulate a legacy cache entry written before validation was enforced.
    from app.extraction.orchestrator import _cache_key
    from app.llm.cache import DiskCache

    DiskCache(c.CACHE_DIR).put(_cache_key(windows[0], c), "{}")

    calls = install_fake_llm(monkeypatch, [valid_payload()])
    reqs, _, failed = run_extraction(windows, c)

    assert len(calls) == 1
    assert len(reqs) == 1
    assert failed == []

    # The valid response replaced the stale entry.
    install_fake_llm(monkeypatch, [AssertionError("stale entry not replaced")])
    reqs_again, _, failed_again = run_extraction(windows, c)
    assert len(reqs_again) == 1
    assert failed_again == []


def test_multiple_windows_mix_success_and_failure(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    c.WINDOW_PAGES = 4
    c.WINDOW_OVERLAP = 1
    pages = [("file-a", i, f"Page {i}") for i in range(1, 6)]  # 5 pages → 2 windows: [1-4], [4-5]
    windows = make_windows(pages, c)
    assert len(windows) == 2

    install_fake_llm(monkeypatch, [valid_payload(page=1), LLMTimeoutError("timed out")])

    reqs, _, failed = run_extraction(windows, c)

    assert len(reqs) == 1
    assert len(failed) == 1
    assert failed[0].reason == "llm_timeout"
    assert failed[0].page_start == 4
    assert failed[0].page_end == 5


def test_extract_reports_failed_windows_in_result(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    pages = [Page(file_id="file-a", num=1, method="native", text="text")]
    install_fake_llm(monkeypatch, [LLMTimeoutError("timed out")])

    result = extract(pages, c)

    assert result.requirements == []
    assert len(result.failed_windows) == 1
    assert result.windows_total == 1
    assert result.windows_succeeded == 0
