---
id: F09
title: FastAPI services and persistence-backed routes
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Wires steering §12 routes to SQLite via thin service modules: company profiles
(create/list/get/delete), tender upload/status/requirements/checks/matrix/gaps/source pages,
human review PATCH, and delete purge. `create_app()` exposes explicit test dependencies
and a `/ui` French front end; `app/main.py` is the uvicorn entry point.
## Files changed
- `app/services/{storage,pipeline,analysis_service,profile_service,review_values,tender_service}.py` (new)
- `app/api/{errors,schemas,deps,routes_profiles,routes_tenders,routes_checks}.py` (new)
- `app/factory.py`, `app/main.py` (new)
- `app/config.py`, `.env.example`, `.gitignore` — DB/upload/page settings, `data/` ignored
- `app/ingestion/{models,__init__}.py`, `app/db/models.py` — `pdf_path`, tender `runs`/`outline`
- `tests/unit/test_api.py` (new, 26 tests)
## Decisions and why
- Errors use a consistent `{code, message}` envelope; unhandled errors log only the
  exception type (never document/profile text) and return a generic French message.
- Uploads are read in chunks under `MAX_UPLOAD_MB`; storage paths derive only from UUIDs.
- Source PDFs are copied into `UPLOAD_DIR/{tender_id}/files/{file_id}.pdf` and rendered
  per page with bounded pixel size; responses set `no-store` and `nosniff`.
- Zero-check runs are recorded in append-only `Tender.runs` so an empty matrix is
  distinguishable from "never checked" without adding a table.
- Review values are parsed by `prepare_review_value`: money accepts decimal strings or
  ints, rejects floats; UI forms reuse the same parser.
## Tests run and actual results
`python -m pytest tests/unit/test_api.py -q` → `26 passed`
`python -m pytest -q` → `634 passed, 3 warnings in 21.06s`
## Known limits and OPEN items
No migrations tool; tables come from metadata. Tender scalar fields
(`reference`, `maitre_ouvrage`, `objet`) still lack page provenance and are not displayed.
Delete purges DB rows and upload files; no auth (local single-user MVP).

## Links
[[index]]
