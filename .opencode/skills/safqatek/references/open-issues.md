# Safqatek — verified open issues

Last verified: 2026-12-21 after F06 (`docs/reports/F06-analysis-pipeline.md`).

## Fixed in F01

- ~~Failed extraction windows silently dropped~~ — `run_extraction` now branches on the
  returned `FailedWindow` and records every failure; `extract()` accounts for them.
- ~~Invalid LLM output cached before validation~~ — cache is written only after Pydantic
  validation, under the main key only; stale cache entries trigger a fresh call.
- ~~Retry timeouts mislabelled as transport errors~~ — now reported as `llm_timeout`.
- ~~No orchestrator tests~~ — `tests/unit/test_orchestrator.py` covers success, cache hit,
  timeout, transport error, retry success/failure, stale cache and mixed windows.

## Remaining

- Verification (F02, F04) and rules R1–R7 (F03) done; the pure analysis coordinator `analyze_dossier` (F06) wires them together; DB/API/UI/export modules still to build (see SKILL.md).
- `config/*.yaml` loader done (F05) with valid empty files; verified domain data (doc types, days needed, qualification order, eliminatory keywords) is still OPEN (§18).
- Tender scalar fields (reference, maître d'ouvrage, objet) are not verified yet; R4 takes `tender_reference` explicitly rather than from the unverified extraction.
- OCR/image page ingestion is not implemented yet, though verification handles those states.
- No Docker Compose and no `scripts/seed.py` (needs team decisions on document types,
  qualification classes, eliminatory keywords — §18 OPEN).
- `tesseract` is not installed in this environment; OCR tests cannot run until
  `tesseract-ocr-fra` (+ `-ara`) is installed.
- `prompts/_version.txt` doubles as schema version; a Pydantic schema change without a
  version bump will invalidate cached entries (handled by the stale-cache refresh). The
  prompt template itself is hashed in full, so prompt edits do change the key.
- Integration tests requiring a real LLM still need a configured `LLM_API_KEY`.
