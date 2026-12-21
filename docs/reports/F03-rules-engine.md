---
id: F03
title: Deterministic rules engine R1–R7
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Implements steering §10: pure rules R1–R7 over verified requirements and a profile.
`evaluate_requirement` runs the R7 guard first, then dispatches to R2/R3 (documents),
R5 (references), R6 (qualification) and combines multi-condition requirements.
R4 checks the provisional guarantee; R1 returns a `GlobalAlert` (never a `Check`).

## Files changed
- `app/rules/{__init__,models,helpers,guard,documents,caution,references,qualification,deadline,engine}.py` (new)
- `tests/unit/test_rules_core.py`, `tests/unit/test_rules_finance.py` (new, 98 tests)
- `README.md`, `.opencode/skills/safqatek/{SKILL.md,references/open-issues.md}`

## Decisions and why
- No I/O, LLM, DB or system clock. `today` is an explicit argument to R1; tests assert purity via AST import check.
- R7 rejects unknown category/doc type, non-usable verification states, low confidence and empty params.
- `ocr_only` comparisons involving numbers/dates/classes stay `À vérifier` until `ocr_confirmed=True`; R2 presence may still return `Manquant`.
- R3 uses strict `<` (same-day expiry is `Conforme`); R5 requires exact Decimal minimum and marks age-boundary years uncertain; `similarity_required` turns numeric sufficiency into `À vérifier`.
- Empty YAML domain data (doc types, qualification order, days needed) yields `À vérifier` / "délai non estimable", never a guess.
- R7 rule IDs combine as `R3+R6+R5` when several conditions apply; definite failure beats an unchecked condition.

## Tests run and actual results
`python -m pytest -q` → `429 passed, 1 warning in 14.46s`

## Known limits and OPEN items
Config YAML domain lists, tender-level date/caution verification wiring, DB/API/UI and
human review confirmation are not built yet. R4 gravity is `majeur` (no tender flag).

## Links
[[index]]
