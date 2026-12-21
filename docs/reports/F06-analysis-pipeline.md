---
id: F06
title: End-to-end pure analysis pipeline
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Adds `app/analysis.py` (`analyze_dossier`) coordinating the verified stages for one
dossier/profile: tender-field verification, per-requirement verification, rules R2–R7,
R4 guarantee check, R1 deadline alert and the omission guard.

## Files changed
- `app/analysis.py` — `analyze_dossier`, `AnalysisResult`, `AnalyzedRequirement`
- `tests/unit/test_analysis.py` (new, 13 tests)
- `docs/reports/index.md`, `README.md`, `.opencode/skills/safqatek/...`

## Decisions and why
- Machine output is never mutated (I7): each requirement is copied with `dataclasses.replace`
  carrying the verification state and the code-recomputed `structured_params`; the original
  extraction object stays untouched.
- `today` is a required explicit argument (no system clock); `tender_reference` is explicit
  so the R4 comparison never relies on an unverified scalar field.
- Missing docs for R1 are collected from `Manquant` checks whose rule ID includes `R2`.
- The omission guard receives the domain's configured keywords, present requirements and
  all ingested pages; results stay as candidates only.
- Failed extraction windows are passed through untouched (I6).

## Tests run and actual results
`python -m pytest -q` → `526 passed, 1 warning in 14.54s`

## Known limits and OPEN items
This is not wired to an API/DB yet. Tender scalar fields remain unverified. Domain data
(`config/*.yaml`) is still empty pending §18. R1 keeps `triggered=False` when no missing
document is established, but its message still states the deadline is unverified.

## Links
[[index]]
