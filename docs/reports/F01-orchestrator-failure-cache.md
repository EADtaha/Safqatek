---
id: F01
title: Orchestrator failure recording and validated-only cache
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Records every failed extraction window in `ExtractionResult.failed_windows` (invariant I6)
and caches only LLM output that passed Pydantic validation.

## Files changed
- `app/extraction/orchestrator.py`
- `tests/unit/test_orchestrator.py` (new)
- `.gitignore`, `README.md`, `requirements.txt` (project scaffolding)
- `docs/reports/F01-orchestrator-failure-cache.md`, `docs/reports/index.md`

## Decisions and why
- `_process_window` now returns `(reqs, FailedWindow | None)`; `run_extraction` branches
  on `isinstance(failure, FailedWindow)` so a truthy dataclass is never mistaken for success.
- Retry timeouts are labelled `llm_timeout` (previously mislabelled `llm_transport_error`).
- `cache.put` moved after validation and writes only the main key (no unused `_retry` key).
- A stale/invalid cached response triggers one fresh LLM call and is replaced on success.

## Tests run and actual results
`python -m pytest -q` → `236 passed, 1 warning in 14.23s`
(new tests cover success, cache hit, timeout, transport error, retry success/failure,
stale cache replacement, mixed windows and `extract()` accounting).

## Known limits and OPEN items
Docker Compose, `config/*.yaml`, `scripts/seed.py` and Tesseract (`fra`/`ara`) still missing;
LLM provider/model and vision fallback remain OPEN (§18).

## Links
[[index]]
