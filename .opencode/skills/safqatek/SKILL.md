---
name: Safqatek
description: Use for any work in the Safqatek Moroccan tender-analysis project — invariants, pipeline stages, module map, testing rules, and where to start. Load before editing app/, tests/, prompts/, or .kiro/specs/.
---

# Safqatek

48h hackathon MVP (Forward AI Challenge × EF Hult Prize EMSI Casablanca, Operator Track).
Reads a Moroccan public tender dossier, compares it to an SME profile, and produces a
compliance matrix, gap report and technical-memo outline.

## Read first, in this order

1. `.kiro/steering/safqatek.md` — the project bible. It wins over the PDF spec.
2. `.kiro/specs/<module>/{requirements,design,tasks}.md` — per-module contracts.
3. The code under `app/` and its tests.

If a request conflicts with the steering file, stop and ask. Do not guess.

## Invariants (never break)

- **I1** LLM extracts, code verifies, a human validates. The LLM never decides a compliance status.
- **I2** Every displayed value traces to a source page, the profile, or a human correction.
- **I3** Never `Conforme` by default. Missing / ambiguous / unverified / low-confidence → `À vérifier`.
- **I4** No number, date or amount is compared before exact verification against its source.
- **I5** The company profile never enters an LLM prompt, a log or an error message.
- **I6** Nothing is silently dropped. Failed pages and windows are shown to the user.
- **I7** Machine output is never overwritten. Human changes are stored as corrections.

## Pipeline and current status (as of 2026-12-21, after F12)

| Stage | Module | Status |
|---|---|---|
| Ingestion (ZIP/PDF/DOCX, magic bytes, safe expand, native text) | `app/ingestion/` | done, security-tested |
| Windowing + LLM extraction + dedup/merge | `app/extraction/` | done, unit-tested (F01) |
| LLM client + disk cache + Pydantic schema | `app/llm/` | done |
| Verification (exact numbers/dates, fuzzy excerpt match, OCR flags, omission guard) | `app/verification/` | done, unit-tested (F02, F04) |
| Deterministic rules R1–R7 | `app/rules/` | done, unit-tested (F03) |
| Pure analysis coordinator (verification → rules → omission) | `app/analysis.py` | done, unit-tested (F06) |
| DB / SQLAlchemy models | `app/db/` | done (F08), SQLite/typed JSON/money centimes |
| FastAPI routes + HTMX/Jinja2/PicoCSS UI (French) | `app/api/`, `app/services/`, `app/ui/` | done (F09, F12), CSRF on state changes |
| Human review + correction log | `app/review.py` + DB/API/UI | done (F07); persisted and replayed (F09, F12) |
| Memo outline + PDF export (WeasyPrint) | `app/outline/`, `app/export/` | done (F10, F11), source pages embedded |
| Config YAML loader + empty `config/*.yaml` | `app/config.py`, `config/` | done (F05); domain data OPEN |
| Docker, seed, `docs/reports/` | `scripts/`, `docs/` | reports done; Docker/seed **not started** |

See `references/open-issues.md` for verified defects and gaps.

## Stack rules

- Python, FastAPI, Pydantic, SQLAlchemy + SQLite, HTMX + Jinja2 + PicoCSS (no CDN, no build step).
- PyMuPDF, Pillow, pytesseract, rapidfuzz, WeasyPrint, pytest.
- `rules/` and `verification/` are pure: no imports from `llm/`, `db/`, `api/`, `ui/`.
- Only `app/llm/` touches a provider SDK. Routes contain no business logic.
- Money is `Decimal`, stored as integer centimes. Never float.
- Every threshold/limit lives in `app/config.py` (env) or `config/*.yaml`. No magic numbers.
- UI text is French. Status = icon + text, never colour alone.

## Working rules

- Do not add a dependency, route, table or feature without approval.
- Do not invent requirements, legal rules, thresholds, model names or test results.
- Missing information → write `OPEN:` and implement safe `À vérifier` behaviour.
- No stubs or mock data presented as working. Mocks live only in `tests/`.
- Never print or commit `.env` or an API key. `.env` is gitignored; commit `.env.example` only.
- One feature at a time, small commits, type hints, no dead code.
- Never weaken, skip or delete a test to get green.

## Verify

```sh
python -m pytest -q                     # full suite, ~21s
python -m pytest -m integration -q      # needs LibreOffice / real LLM
python -m pytest tests/unit/test_zip_expander_security.py -q
```

Paste the real summary line. Do not claim a pass without running it.

## Out of scope (refuse politely)

Portal submission, financial-offer pricing, tender monitoring, multi-user accounts,
billing, full memo writing, full document/reference CRUD. Scope freezes at H12.

## OPEN items the team must decide (§18)

1. LLM provider/model (cloud or local) and vision fallback.
2. Document types + days to obtain each.
3. Qualification sectors and class ordering, from an official source.
4. Eliminatory keyword list, from real tenders.
5. Calibration of thresholds on real tenders.
