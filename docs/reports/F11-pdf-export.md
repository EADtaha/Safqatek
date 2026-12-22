---
id: F11
title: PDF export with WeasyPrint and restricted URL fetcher
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Builds the French compliance report from the verified matrix, gaps, omission passages,
limitations, outline and source pages, renders it with WeasyPrint, and serves it via
`GET /tenders/{id}/export?format=pdf`. Missing outline and partial analyses are explicit.

## Files changed
- `app/export/{pdf,service,__init__}.py` (new)
- `app/templates/export.html` (new, inline CSS)
- `app/api/routes_tenders.py` — export route (415→422 envelope for non-pdf, 409 if unchecked)
- `requirements.txt` — `weasyprint==70.0`
- `tests/unit/test_export.py` (new, 5 tests)

## Decisions and why
- WeasyPrint 70 `url_fetcher` is passed to `HTML(...)` (not `write_pdf`); fetcher only
  serves in-memory `safqatek-page:///{file_id}/{page}` PNGs and local files resolved under
  `app/templates`/`app/static`; network and arbitrary paths raise and are tested.
- Template uses strict Jinja `StrictUndefined` and autoescape; report explicitly labels
  every unreviewed line « Non revu » and requires human validation in the notice.
- Report lists limitations: page-limit truncation, unsupported files, failed windows,
  non-ok source files and image-only pages (I6); source pages cited are embedded as images.
- Export response: `application/pdf`, `Content-Disposition: attachment`, `Cache-Control:
  no-store`, `X-Content-Type-Options: nosniff`.

## Tests run and actual results
`python -m pytest tests/unit/test_export.py -q` → `5 passed, 2 warnings in 2.91s`
`python -m pytest -q` → `634 passed, 3 warnings in 21.06s`

## Known limits and OPEN items
PDF layout is A4 print-oriented; source prompt/tender title scalars remain hidden until
they have page provenance. `format=docx` is intentionally unsupported.

## Links
[[index]]
