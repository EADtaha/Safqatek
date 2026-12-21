---
id: F05
title: YAML domain configuration loader
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Implements steering §4 YAML loading: ``config/document_types.yaml``,
``config/eliminatory_keywords.yaml`` and ``config/qualifications.yaml`` are loaded
with ``yaml.safe_load``, validated at startup, and exposed as a frozen ``DomainData``
that works directly as the rules engine's ``RuleConfig`` (duck typing).

## Files changed
- `app/config.py` — `DomainData`, `DocumentTypeInfo`, `DomainConfigError`, `load_domain_config()`
- `config/{document_types,eliminatory_keywords,qualifications}.yaml` — valid empty files
- `requirements.txt` — pinned `PyYAML==6.0.3` (already installed)
- `tests/unit/test_domain_config.py` (new, 33 tests)
- `README.md`, `docs/reports/index.md`, `.opencode/skills/safqatek/...`

## Decisions and why
- Shipped files are empty: no invented document types, keywords or qualification ordering
  (§18 OPEN). Empty data leaves R7/R6/R1 at `À vérifier` / "délai non estimable".
- Missing files, malformed YAML, unsafe tags, unknown keys and wrong types raise
  `DomainConfigError` at startup; empty mappings/lists are valid.
- `days_needed` may be `null`: the doc type is known for R2/R3 but R1 shows
  "délai non estimable".
- Keywords are trimmed and deduplicated preserving order; qualification classes must be
  non-empty, unique (case-insensitive) and ordered lowest → highest.

## Tests run and actual results
`python -m pytest -q` → `513 passed, 1 warning in 14.53s`

## Known limits and OPEN items
The §4 "gravity mapping" YAML is not loaded yet (gravity currently follows steering §10:
`éliminatoire` if flagged else `majeur`). Domain lists remain OPEN (§18 items 2–4).

## Links
[[index]]
