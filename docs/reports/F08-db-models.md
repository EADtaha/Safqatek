---
id: F08
title: SQLAlchemy persistence models
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Implements steering §6 persistence with SQLAlchemy 2.1 on SQLite: all specified entities
(Tender, SourceFile, Page, Requirement, Check, Correction, CompanyProfile, Document,
Reference, Qualification, Guarantee), money stored as integer centimes and typed JSON that
round-trips `Decimal`/`date`/`datetime` values for verified parameters and corrections.

## Files changed
- `app/db/{__init__,models,types}.py` (new)
- `tests/unit/test_db_models.py` (new, 12 tests)
- `app/config.py`, `.env.example` — `DATABASE_URL`, `UPLOAD_DIR`
- `requirements.txt` — pinned FastAPI/Uvicorn/SQLAlchemy/Jinja2/python-multipart
- `docs/reports/index.md`, `README.md`, `.opencode/skills/safqatek/...`

## Decisions and why
- Money columns use a `TypeDecorator`: `Decimal` → integer centimes, rejects floats,
  bools, non-finite values and sub-centime values; loads back as `Decimal`.
- Tender carries verification provenance (`*_brut`, `*_page`, `*_file_id`, `*_state`),
  conflicts, failed windows, unsupported files, attribution criteria and progress so
  nothing is silently dropped (I2, I6).
- Check adds `tender_id`, `run_id`, `created_at`, `warnings` so caution checks and
  reruns are queryable without overwriting older machine output (I7).
- SQLite foreign keys are enabled per connection; ORM cascades purge tender files,
  pages, requirements, checks and corrections on delete.
- IDs are generated UUID hex strings; original filenames are display-only.

## Tests run and actual results
`python -m pytest -q` → `580 passed, 1 warning in 15.04s`

## Known limits and OPEN items
No migrations tool (tables come from metadata) yet. API/UI wiring comes next.

## Links
[[index]]
