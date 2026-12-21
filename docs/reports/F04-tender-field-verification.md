---
id: F04
title: Tender-field verification (date limite, caution provisoire)
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Verifies tender-level `date_limite` and `caution_provisoire` extracted by the LLM:
exact `brut` presence on the cited page (+ next page), code-side parsing of French
dates and MAD amounts, conflict/OCR/image handling, and wiring into rules R3/R4/R5.

## Files changed
- `app/verification/tender.py` (new), `models.py`, `parsing.py`, `__init__.py`
- `app/rules/{helpers,caution}.py` — accept verified tender objects (duck typing)
- `app/extraction/orchestrator.py`, `models.py` — store `file_id` on tender fields
- `tests/unit/test_verification_tender.py` (new), `test_verification_normalize.py`
- `docs/reports/index.md`, `README.md`, `.opencode/skills/safqatek/...`

## Decisions and why
- LLM `valeur`/`montant` is ignored; dates come from `parse_french_date(brut)` and amounts
  from `parse_amount_mad(brut)` (Decimal, MDH×1e6). Percentages now rejected as ambiguous.
- `brut` must match the source exactly after normalization; missing source match → `failed`.
- Conflicts recorded during extraction are never resolved by code → `failed` with `reasons=["conflict"]`.
- Image page → `image_only`; OCR page → `ocr_only` and rules keep date/amount comparisons
  `À vérifier` until `ocr_confirmed=True`.
- Caution `forme` must appear in the verified `brut`; otherwise the field is unverified.
- Tender dicts now include `file_id` so page lookup is unambiguous across dossier files.

## Tests run and actual results
`python -m pytest -q` → `480 passed, 1 warning in 14.49s`

## Known limits and OPEN items
Tender scalar fields (reference, maître d'ouvrage, objet) are not verified yet; conflicts
are surfaced as `failed` but not yet rendered with both candidates (UI work).

## Links
[[index]]
