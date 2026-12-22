# Safqatek — verified open issues

Last verified: 2026-12-21 after F12 (`docs/reports/F12-french-ui.md`).

## Fixed in F01

- ~~Failed extraction windows silently dropped~~ — `run_extraction` now branches on the
  returned `FailedWindow` and records every failure; `extract()` accounts for them.
- ~~Invalid LLM output cached before validation~~ — cache is written only after Pydantic
  validation, under the main key only; stale cache entries trigger a fresh call.
- ~~Retry timeouts mislabelled as transport errors~~ — now reported as `llm_timeout`.
- ~~No orchestrator tests~~ — `tests/unit/test_orchestrator.py` covers success, cache hit,
  timeout, transport error, retry success/failure, stale cache and mixed windows.

## Done in F09–F12

- API/services/routes for profiles, tenders, checks, matrix/gaps, review and delete;
  zero-check runs recorded in `Tender.runs` (F09).
- Memo outline from award criteria only, local `{{placeholder}}` filling (F10).
- WeasyPrint PDF export with restricted URL fetcher and source-page images (F11).
- French HTMX UI with CSRF, status polling, review forms, source pages, export and delete;
  tests cover XSS escaping, partial/failed states and the full flow (F12).

## Remaining

- No migrations tool yet; SQLite tables are created from metadata. Schema changes need a
  deliberate reset or a migration decision before real data exists.
- `config/*.yaml` loader done (F05) with valid empty files; verified domain data (doc types,
  days needed, qualification order, eliminatory keywords) is still OPEN (§18).
- Tender scalar fields (reference, maître d'ouvrage, objet) are not verified yet and are
  intentionally hidden in UI/export until they have page provenance. R4 takes
  `tender_reference` explicitly rather than from unverified extraction.
- OCR/image page ingestion is not implemented yet, though verification handles those states.
  `tesseract` is not installed in this environment (`fra`/`ara`), so OCR paths cannot run.
- `python-docx` is not installed; DOCX handling relies on LibreOffice conversion.
- No Docker Compose and no `scripts/seed.py` (needs team decisions on document types,
  qualification classes and eliminatory keywords — §18 OPEN).
- UI CSRF secret is per-process in memory (restart invalidates tokens); cookie is
  `secure=False` for local `127.0.0.1` HTTP. No authentication: local single-user MVP only.
- Delete purges DB rows and upload files, but no tender-specific LLM cache purge is
  implemented; the disk cache is prompt-keyed and contains no profile data.
- `prompts/_version.txt` doubles as schema version; a Pydantic schema change without a
  version bump will invalidate cached entries (handled by the stale-cache refresh). The
  prompt template itself is hashed in full, so prompt edits do change the key.
- Integration tests requiring a real LLM still need a configured `LLM_API_KEY`.
