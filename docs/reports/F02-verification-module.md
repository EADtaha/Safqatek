---
id: F02
title: Deterministic verification module
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Implements steering §9: excerpt verification against cited pages (with next-page
fallback), exact number/date checks, deterministic parsing of `brut` values
(amounts, counts, French dates), OCR/image state flags, and the omission guard.

## Files changed
- `app/verification/{__init__,models,normalize,parsing,excerpt,params,omission}.py` (new)
- `tests/unit/test_verification_{normalize,excerpt,omission}.py` (new, 95 tests)
- `app/ingestion/models.py`, `app/extraction/models.py` — widen method/state literals
- `README.md`, `.opencode/skills/safqatek/{SKILL.md,references/open-issues.md}`

## Decisions and why
- Pure module: no imports from `llm/`, `db/`, `api/`, `ui/`, no I/O, no clock.
- LLM `valeur` is ignored; amounts/counts are recomputed from `brut` with `Decimal`.
- Ambiguous formats (`1.500`, multiple commas, foreign currency, multiple numbers)
  return `None`; the parameter is dropped and the requirement becomes `failed`.
- Image-only pages → `image_only`; matching OCR pages → `ocr_only`; never `verified`.
- Omission keywords are passed in by the caller; the §18 list is still OPEN.

## Tests run and actual results
`python -m pytest -q` → `331 passed, 1 warning in 14.27s`

## Known limits and OPEN items
OCR/image ingestion not implemented yet; elimination keyword YAML list and threshold
calibration remain OPEN (§18); tender-level field verification deferred to R3/R4 work.

## Links
[[index]]
