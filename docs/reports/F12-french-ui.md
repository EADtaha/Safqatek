---
id: F12
title: French HTMX/Jinja2 UI with CSRF-protected review flow
status: done
date: 2026-12-21
tags: [safqatek, feature]
---
## What it does
Adds the `/ui` French interface: home lists profiles/tenders, profile creation/view, tender
upload with HTMX status polling, parse status limits, verified matrix/gaps/omission passages,
source-page fragment with page PNG/text, human review forms (confirm/reject/correct),
outline generation, PDF export link, and tender delete.
## Files changed
- `app/ui/{routes,csrf,forms,presenters,templating,errors,__init__}.py` (new)
- `app/templates/{base,index,profiles_new,profile_view,tenders_new,tender_detail,error}.html`
- `app/templates/partials/{status,matrix_section,source_panel,outline_section}.html`
- `app/static/vendor/{pico.min.css,htmx.min.js}` (vendored: Pico 2.1.1, htmx 2.0.7)
- `app/factory.py` — static mount, UI router, French error pages for `/ui/*`
- `tests/unit/test_ui.py` (new, 9 tests)
## Decisions and why
- CSRF uses a double-submit HMAC token: HttpOnly `safqatek_csrf` cookie + hidden
  `csrf_token`; every state-changing `/ui` POST verifies it and fails 403 with a French page.
- Jinja2 autoescape stays on; no `|safe`; a test scans all templates and feeds XSS payloads
  through profile and extracted requirement text. Errors render French messages only.
- IDs and page numbers are validated before DB/storage access; source page routes check
  the file belongs to the tender and page is within `page_count`.
- Review forms are offered only while `review_state == "unreviewed"`; rejected lines remain
  visible; corrections replay through the existing review service (I7).
- Tender scalars without provenance are not shown; verified date/caution link to source
  pages. Partial/failed/image-only/truncated/unsupported states are surfaced (I6).
## Tests run and actual results
`python -m pytest tests/unit/test_ui.py -q` → `9 passed, 3 warnings in 3.15s`
`python -m pytest -q` → `634 passed, 3 warnings in 21.06s`
## Known limits and OPEN items
CSRF secret is per-process in memory (restart invalidates tokens); cookie `secure=False`
for local 127.0.0.1 HTTP. No authentication (single-user local MVP). No UI for profile
editing/deleting (out of scope).
## Links
[[index]]
