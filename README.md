# Safqatek

Moroccan public-tender copilot — Forward AI Challenge × EF Hult Prize EMSI Casablanca,
Operator Track (48h hackathon MVP).

Safqatek reads a tender dossier (ZIP of PDF/DOCX files), extracts structured requirements
with page-level provenance, and is designed to compare them against an SME profile to
produce a compliance matrix, gap report and technical-memo outline.

## Project sources of truth

- `.kiro/steering/safqatek.md` — project bible (invariants, architecture, rules). Wins over the spec.
- `.kiro/specs/` — per-module requirements, design and tasks.
- `Notebook/Safqatek - Cahier des charges techniques v1.1.pdf` — original technical spec.

## Status

| Stage | Status |
|---|---|
| Ingestion (`app/ingestion/`) — magic bytes, safe ZIP, DOCX→PDF, PyMuPDF text | done |
| Extraction (`app/extraction/`) — windowing, LLM orchestration, merge/dedup | done |
| LLM layer (`app/llm/`) — OpenAI-compatible client, disk cache, Pydantic schema | done |
| Verification (`app/verification/`) — excerpts, params, tender fields, omission guard | done |
| Rules (`app/rules/`) — deterministic R1–R7 with `À vérifier` guard | done |
| Analysis coordinator (`app/analysis.py`) — verification → rules → omission | done |
| Human review (`app/review.py`) — confirm/reject/correct + append-only correction log | done (F07, persisted via F09/F12) |
| DB (`app/db/`) — SQLAlchemy models, money centimes, typed JSON | done |
| FastAPI API (`app/api/`, `app/services/`) — profiles, tenders, checks, review, delete | done |
| French HTMX UI (`app/ui/`, `app/templates/`) — upload, matrix, review, outline, export | done |
| Memo outline (`app/outline/`) + PDF export (`app/export/`) — WeasyPrint | done |

## Setup

Requires Python 3.12+ (developed on 3.15), LibreOffice headless for DOCX conversion,
and Tesseract with `fra`/`ara` language data for OCR (not yet installed in this environment).

```sh
python -m pip install -r requirements.txt
cp .env.example .env   # then set LLM_API_KEY (never commit .env)
uvicorn app.main:app --host 127.0.0.1 --port 8000
# French UI: http://127.0.0.1:8000/ui/  — JSON API docs: http://127.0.0.1:8000/docs
```

## Configuration

All thresholds and limits live in `app/config.py`, overridden by environment variables or
`.env`. See `.env.example` for the full list. No secrets belong in git.

Domain data lives in `config/*.yaml` (`document_types.yaml`, `eliminatory_keywords.yaml`,
`qualifications.yaml`) and is loaded/validated by `load_domain_config()`. The committed
files are intentionally empty until the team fills the verified §18 data; empty data
produces `À vérifier`, never guesses.

## Tests

```sh
python -m pytest -q                    # full suite
python -m pytest -m integration -q     # needs LibreOffice / real LLM
```

## Layout

```
app/ingestion/   ZIP/PDF/DOCX intake, zero-trust validation, native text extraction
app/extraction/  windowing, LLM orchestration, deduplication, tender-field merge
app/llm/         HTTP client, disk cache, output schema, error types
app/verification/ deterministic excerpt/date/number/param verification, omission guard
app/rules/       pure deterministic rules R1–R7 (documents, caution, references, qualification, deadline)
app/analysis.py  pure verification → rules → omission coordinator
app/review.py    pure human review and append-only correction replay
app/db/          SQLAlchemy models, money centimes, typed JSON, SQLite engine
app/services/    shared persistence, pipeline, matrix/gaps, outline and storage services
app/api/         FastAPI JSON routes, schemas, dependencies and error envelope
app/ui/          French Jinja2/HTMX routes, CSRF, forms and presenters
app/templates/   French pages and fragments (autoescaped, no CDN)
app/static/      vendored PicoCSS and htmx only
app/outline/     memo outline prompt handling and local placeholder filling
app/export/      WeasyPrint PDF report builder with restricted URL fetcher
prompts/         versioned extraction and outline prompts
config/          YAML domain data (empty until §18 OPEN data is verified)
tests/           unit, security, integration and fixture tests
.kiro/           steering file and module specs
```
