---
id: F10
title: Memo outline generation with local placeholder filling
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Implements steering §13 outline generation: sends ONLY award-criteria labels and weights
to the LLM, validates the JSON shape with Pydantic, retries once, then fills `{{placeholders}}`
locally from the profile or `[À compléter]`. Persists the outline on `Tender.outline`.
## Files changed
- `app/outline/{fill,generator,__init__}.py` (new)
- `app/services/outline_service.py` (new)
- `prompts/outline.txt` (new) — JSON-only prompt, data block, allowed placeholders
- `app/api/routes_tenders.py` — `POST /tenders/{id}/outline`
- `tests/unit/test_outline.py` (new, 14 tests)
## Decisions and why
- Profile data and tender text never enter the prompt or error strings (I5); canary test
  asserts profile values and requirement text are absent from the LLM payload.
- Award-criteria page numbers are stripped before serialization; the prompt receives only
  `libelle` and `ponderation`.
- `OutlineResponse` uses `extra="forbid"`, 1–8 sections, bounded title/point lengths and
  rejects blank entries; one validation retry then `OutlineError`.
- Unknown, empty or malformed placeholders become `[À compléter]` (I2, I3) and amounts are
  formatted from `Decimal` without float conversion.
- Outline carries a French `avertissement` requiring human validation.

## Tests run and actual results
`python -m pytest tests/unit/test_outline.py -q` → `14 passed, 2 warnings in 1.54s`
`python -m pytest -q` → `634 passed, 3 warnings in 21.06s`

## Known limits and OPEN items
Requires a configured LLM for real generation; tests inject a fake LLM. Without verified
award-criteria data in `config/*.yaml`, the prompt receives the criteria already extracted
and verified from the tender; no guess is made.

## Links
[[index]]
