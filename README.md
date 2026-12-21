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
| Human review (`app/review.py`) — confirm/reject/correct + append-only correction log | done (pure; persistence pending) |
| DB (`app/db/`) — SQLAlchemy models, money centimes, typed JSON | done |
| FastAPI API + HTMX UI, outline, PDF export | not started |

## Setup

Requires Python 3.12+ (developed on 3.15), LibreOffice headless for DOCX conversion,
and Tesseract with `fra`/`ara` language data for OCR (not yet installed in this environment).

```sh
python -m pip install -r requirements.txt
cp .env.example .env   # then set LLM_API_KEY (never commit .env)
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
prompts/         versioned extraction prompt (v1)
config/          YAML domain data (empty until §18 OPEN data is verified)
tests/           unit, security, integration and fixture tests
.kiro/           steering file and module specs
```
