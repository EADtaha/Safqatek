---
name: Tender Security Review
description: Use when reviewing or changing upload, archive, DOCX, prompt, HTML, SQL, logging or export code in Safqatek — enforces the zero-trust checklist from steering §5 and §14.
---

# Tender Security Review

Every PDF, ZIP entry, extracted text, LLM response and form input is hostile until
validated. Run this checklist after any change to ingestion, prompts, LLM handling,
rendering or logging.

## Checklist

### Upload and archives (§7.0)

- Format detected from **magic bytes**, never extension or client filename.
- Direct uploads checked against `MAX_UPLOAD_MB`; ZIP entry count against
  `MAX_ZIP_ENTRIES`; cumulative uncompressed size counted while reading against
  `MAX_UNZIPPED_MB`.
- No `extractall()`. Entries read one at a time under UUID-generated filenames.
- Reject absolute paths, `..`, drive specifiers, symlinks, encrypted entries and nested ZIPs.
- PDFs must open in PyMuPDF; encrypted PDFs rejected; page count bounded by `MAX_PAGES`.
- DOCX converted via LibreOffice headless with timeout, isolated profile, macros never run.
- Unsupported files (`.doc`, `.xlsx`, `.rar`, images) surfaced as `UnsupportedFile`,
  never dropped.

### Prompt and LLM (§5, §8)

- Tender text wrapped in a `<data>` block, explicitly labelled as data with no authority.
- System instructions precede the data block and forbid compliance judgement.
- LLM has no tools, no file access, no network actions.
- Output accepted only through Pydantic (`extra="forbid"`, bounded lengths, confidence
  in [0,1], page inside window).
- A prompt-injection payload must not be able to change a compliance status (it is
  extracted as evidence only; code decides status).
- `LLM_API_KEY` only in the Authorization header; never logged, never in exceptions/prompts.
- Canary test: profile strings must not appear in any LLM payload or log line.

### Rendering and storage

- Jinja2 autoescape on; **no `|safe`** on extracted or user text.
- ORM or parameterised queries only; no f-string SQL.
- WeasyPrint `url_fetcher` restricted to local template assets.
- Output bound to `127.0.0.1` by default; state-changing requests carry CSRF tokens.
- IDs and page numbers validated before use.

### Logs and data lifecycle

- Logs contain IDs, timings and error codes only — never document text, profile data or keys.
- `DELETE /tenders/{id}` purges uploads, page images, cache and DB rows.
- No real profile or `.env` content committed; `.env` stays gitignored.

## Commands

```sh
rg -n "extractall|shell=True|os\.system|eval\(|exec\(" app/
rg -n "\|safe|Markup\(|autoescape" app/ 2>/dev/null
rg -n "SELECT .*\{|execute\(f" app/
rg -n "LLM_API_KEY" app/
python -m pytest tests/unit/test_zip_expander_security.py \
  tests/unit/test_docx_converter_security.py \
  tests/unit/test_intake_security.py \
  tests/unit/test_prompt_injection.py -q
```

Report findings with file:line and the concrete attack, not vague warnings. Never weaken
a security test to make it pass; fix the code or raise the finding.
