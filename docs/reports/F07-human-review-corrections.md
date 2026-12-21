---
id: F07
title: Human review and append-only correction log
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Pure module `app/review.py`: confirm, reject, correct a check field or a structured
parameter. Every action appends an immutable `Correction`; replaying the log yields the
effective check, and correcting a parameter reruns the deterministic rule.

## Files changed
- `app/review.py` — `Correction`, `CorrectionLog`, `EffectiveCheck`, `ReviewError`, actions, `replay_check`
- `tests/unit/test_review.py` (new, 42 tests incl. purity check)
- `docs/reports/index.md`, `README.md`, `.opencode/skills/safqatek/...`

## Decisions and why
- Machine checks are never mutated (I7): `replay_check` returns an `EffectiveCheck`
  overlay and keeps `machine_check` unchanged.
- Log is append-only and defensive-copied; duplicate correction IDs are refused.
- One decision per check: actions require `unreviewed`; rejected lines stay visible and
  can never be modified afterwards.
- Parameter corrections keep the `{brut, valeur}` numeric shape; the requirement copy
  keeps its `verification_state`, so failed extraction still hits R7 (`À vérifier`).
- Validation: `Decimal`/int money only (no float/bool/negative/NaN), non-negative
  integer counts, non-empty doc types/sectors/classes; timestamps are explicit
  timezone-aware `datetime`; no bulk confirm function exists.

## Tests run and actual results
`python -m pytest -q` → `568 passed, 1 warning in 14.55s`

## Known limits and OPEN items
In-memory only until the DB/API layer persists corrections. Tender-level field edits and
the review UI/CSRF are still to build.

## Links
[[index]]
