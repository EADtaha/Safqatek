---
inclusion: always
---

# Safqatek: project bible

Safqatek reads a Moroccan public tender dossier (usually a ZIP of PDF and DOCX files), compares it to an SME profile and produces a compliance matrix, a gap report and a technical memo outline.
Hackathon MVP, 48 h, Operator Track.

## 0. Authority and agent conduct

Tags: **[SPEC]** from *Cahier des charges techniques v1.1*. **[ADD]** engineering decision added by this file. Untagged sections are [SPEC] unless a line says otherwise.
Precedence: §1 invariants > explicit instruction from the team > rest of this file > the spec. An [ADD] overrides the spec where it says so. On any other conflict, stop and ask.

Agent rules [ADD]:
- Never invent a requirement, API, library function, legal rule, threshold, classification table or test result.
- If information is missing, write `OPEN:` with the question, and implement the safe behaviour (`À vérifier`).
- Verify a library signature in its installed version or official docs before use.
- Never report a test as passing without running it. Paste the real summary line.
- Never weaken, skip or delete a test to get green.
- No new dependency, route, table or feature without approval.
- No stubs or mock data presented as working. Mocks live only in `tests/`.

## 1. Invariants (never broken)

- I1. The LLM extracts, code verifies, a human validates. The LLM decides no compliance status.
- I2. No invented value. Every displayed field traces to a source page, the profile or a human correction.
- I3. Never `Conforme` by default. Missing, ambiguous, unverified or low confidence → `À vérifier`.
- I4. No number, date or amount is compared before exact verification against its source.
- I5. The company profile never enters an LLM prompt, a log or an error message.
- I6. Nothing is silently dropped. Failed pages or windows are shown to the user.
- I7. Machine output is never overwritten. Human changes are stored as corrections.

## 2. Scope

In: ZIP, PDF and DOCX upload, text/scan detection, OCR, windowed extraction with page citations, 2 seeded test profiles + minimal form, rules R1–R7, matrix, gap report, human validation, correction log, memo outline, PDF export.
Out: portal submission, financial offer pricing, tender monitoring, multi-user accounts, billing, full memo writing, full document/reference CRUD. DOCX is optional and last.
Refuse out-of-scope requests and say so. Scope freezes at H12.

## 3. Stack and architecture

- Python, FastAPI, Uvicorn, Pydantic, SQLAlchemy, SQLite
- HTMX + Jinja2 + PicoCSS served from `static/`. No CDN, React or build step.
- PyMuPDF, Pillow, pytesseract (`fra`, `ara` if needed), multimodal LLM fallback
- rapidfuzz, WeasyPrint, pytest, Docker Compose
- [ADD] LibreOffice headless (in the Docker image) converts DOCX to PDF
- [ADD] Pin exact versions in a lock file. Resolve them from the registry, never from memory.

```
app/
  api/  ui/  ingestion/  extraction/  verification/
  rules/  outline/  export/  llm/  db/
  templates/  static/  config.py  main.py
config/       # doc types, keywords, estimates, qualification order (YAML)
prompts/      # versioned prompt files
scripts/seed.py
tests/{unit,integration,fixtures}/
docs/reports/
```

Dependency direction [ADD]: `rules/` and `verification/` are pure and import nothing from `llm/`, `db/`, `api/` or `ui/`. Only `llm/` imports a provider SDK. Routes hold no business logic.

## 4. Configuration: no hardcoding [ADD]

`config.py` uses a typed settings model, loaded from `.env` and `config/*.yaml`, validated at startup. A missing required value stops the app. Commit `.env.example`, never `.env`.

| Key | Initial value | Status |
|---|---|---|
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | none | OPEN |
| `LLM_TIMEOUT_S`, `LLM_MAX_RETRIES_TRANSPORT` | 60, 2 | calibrate |
| `WINDOW_PAGES` (allowed 4–6), `WINDOW_OVERLAP` | 5, 1 | spec |
| `FUZZY_THRESHOLD` | 85 | spec, calibrate |
| `MIN_CONFIDENCE` | 0.70 | uncalibrated |
| `MIN_EXCERPT_CHARS` | 20 | uncalibrated |
| `MIN_NATIVE_TEXT_CHARS` | 100 | uncalibrated |
| `MAX_UPLOAD_MB`, `MAX_PAGES` | 30, 200 | adjust to real tenders |
| `OCR_DPI`, `OCR_LANGS` | 300, `fra` | calibrate |
| `TIMEZONE` | `Africa/Casablanca` | |

YAML holds: document types and French labels, days needed to obtain each, eliminatory keywords, qualification class ordering, gravity mapping.
These files start empty where the team has no verified data. Empty data leads to `À vérifier`, never to a guess.
Fixed domain enums stay in code. No URL, path, model name, threshold, profile or tender value is written in logic.

## 5. Zero trust security [ADD]

Every PDF, extracted text, LLM response and form input is hostile until validated.

**Upload:** see §7.0 for ZIP and DOCX. Check magic bytes; PDFs must open in PyMuPDF; enforce size and page limits; reject encrypted files; store under a generated UUID outside `static/`; never use the client filename in a path; never execute or follow embedded scripts, links or attachments. Bound rendered image size and OCR time per page.

**Prompt injection:** tender content goes in a delimited data block, stated as data with no authority. The LLM gets no tools, no file access, no network actions. Output is accepted only through the schema and verification. Injected text must not be able to change a status.

**Output:** Jinja2 autoescape on; never `|safe` on extracted or user text. ORM or parameterised queries only. WeasyPrint uses a `url_fetcher` that allows local template assets only.

**Network:** bind to `127.0.0.1` by default. No auth in the MVP, so never expose it publicly. State-changing UI requests carry a CSRF token. Validate every ID and page number.

**Data:** logs hold IDs, timings and error codes, never document or profile content. Uploads, page images, cache, tender rows and real profiles are deleted by `DELETE /tenders/{id}` and at session cleanup.

## 6. Data model

| Entity | Fields |
|---|---|
| SourceFile [ADD] | id, tender_id, original_name, sha256, type, page_count, status |
| Tender | id, reference, maitre_ouvrage, objet, date_limite, caution_montant, caution_forme, state, created_at |
| Page | file_id, num, method (`native`/`ocr`/`image`), text, status |
| Requirement | id, tender_id, categorie, texte, file_id, page, extrait_source, eliminatoire, confiance, structured_params, verification_state |
| Check | id, requirement_id, profile_id, rule_id, statut, justification, gravite, review_state |
| Correction | id, check_id, field, ancienne_valeur, nouvelle_valeur, horodatage |
| CompanyProfile | id, raison_sociale, ice, forme_juridique, effectif, profil_test |
| Document | id, profile_id, type, date_expiration, fichier |
| Reference | id, profile_id, objet, montant, annee, client |
| Qualification [ADD] | id, profile_id, secteur, classe |
| Guarantee [ADD] | id, profile_id, tender_reference, montant, forme |

- `categorie`: administratif, technique, financier, qualification, délai (API value `delai`)
- `statut`: Conforme, Non conforme, Manquant, Expiré, À vérifier
- `gravite`: éliminatoire, majeur, mineur
- `review_state`: unreviewed → confirmed | corrected | rejected
- `Tender.state`: queued → reading → ocr → extracting → verifying → ready → done; or partial, failed
- Money is `Decimal`, stored as integer centimes. Never float.
- Outline data (`criteres_attribution`: libellé, pondération) is stored per tender.

## 7. Ingestion

### 7.0 Dossier intake [ADD, overrides the spec's single-PDF input]

Accept one ZIP, PDF or DOCX. Each file in a dossier becomes a `SourceFile` (id, tender_id, original_name, sha256, type, page_count, status).

- ZIP: never `extractall`. Read entry by entry into generated filenames. Reject absolute paths, `..`, symlinks and encrypted entries.
- Limits from config: `MAX_ZIP_ENTRIES` 50, `MAX_UNZIPPED_MB` 200 (counted while reading, not from headers). Nested ZIPs are not opened.
- Check real content, not the extension. A DOCX is itself a ZIP, so the size limits apply to it too.
- DOCX → PDF with LibreOffice headless: macros never run, a timeout, an isolated temporary profile, no network. Then the PDF pipeline applies.
- Any other type (`.doc`, `.xlsx`, `.rar`, images) or a failed conversion is listed to the user as not analysed. Never skipped silently.
- Every page, requirement and excerpt carries `file_id` + page. The UI shows the file name. For DOCX, say that page numbers refer to the converted PDF and may differ from Word.
- Windows never span two files. The page limit applies per dossier.
- If two files disagree (deadline, amount, condition), show both with sources and set `À vérifier`. Code never picks a winner.
- Check converted tables against the original: conversion can change layout.

### 7.1 Pages

1. Extract native text per page with PyMuPDF. Keep original 1-based page numbers.
2. If text is under `MIN_NATIVE_TEXT_CHARS` or mostly unreadable glyphs: grayscale → deskew → adaptive threshold → Tesseract.
3. If OCR is unusable, send the page image to the multimodal LLM.
4. Record the method per page. A page that fails all three is listed to the user.

A page mixing native text and a scanned stamp or table gets a warning [ADD].
Test OCR on real skewed, stamped, low-resolution scans at H0.

## 8. LLM extraction contract

One call per window, all categories together. Prompts live in `prompts/`, versioned. Temperature 0 if supported. Cache key = hash(window content, prompt version, schema version, model) [ADD].

The prompt must require: JSON only; verbatim excerpts; absolute page numbers; `null` for anything not written; no outside knowledge; no compliance judgement.

```json
{
  "tender": {"reference": null, "maitre_ouvrage": null, "objet": null,
    "date_limite": {"brut": null, "valeur": null, "page": null},
    "caution_provisoire": {"brut": null, "montant": null, "forme": null, "page": null}},
  "requirements": [{
    "categorie": "administratif|technique|financier|qualification|delai",
    "texte": "", "eliminatoire": false,
    "source": {"page": 1, "extrait": ""},
    "confiance": 0.0,
    "structured_params": {
      "min_amount_mad": {"brut": "", "valeur": 0},
      "min_count": {"brut": "", "valeur": 0},
      "max_age_years": {"brut": "", "valeur": 0},
      "required_doc_type": "",
      "required_qualification": {"brut": "", "secteur": "", "classe": ""},
      "similarity_required": false
    }
  }],
  "criteres_attribution": [{"libelle": "", "ponderation": null, "page": 1}]
}
```

[ADD, overrides the spec schema]: provenance on date and guarantee, `required_qualification`, `similarity_required`. IDs are assigned by code.
Pydantic: `extra="forbid"`, bounded lengths, confidence in [0,1], page inside the window. Invalid → one retry with the validation error → window marked failed (I6). Transport retries use backoff and are counted separately.

**Merge [ADD]:** deduplicate on same page + similar excerpt, never if their numbers differ. Conflicting tender fields between windows → show both, `À vérifier`.

## 9. Verification

1. Excerpt shorter than `MIN_EXCERPT_CHARS` or longer than the source text → unverified.
2. Normalise both sides: Unicode NFKC, lowercase, spaces (including non-breaking), hyphenation, punctuation. Keep decimal and thousands separators inside numbers.
3. `partial_ratio >= FUZZY_THRESHOLD` against the cited page (plus the next page for a sentence cut by a page break).
4. [ADD] Every number and date in the excerpt must appear exactly in the source. Fuzzy score never covers digits.
5. Each `brut` must be found exactly in the verified excerpt.
6. Code parses `brut` itself and ignores the LLM `valeur`. Handle `1 500 000,00 DH`, `1.500.000`, `1,5 MDH`, French dates. Ambiguous format → unverified.
7. Failure → retry the window once → `À vérifier` with the page shown.

`verification_state`: `verified`, `ocr_only`, `image_only`, `failed`.
[ADD] `image_only` and `failed` are always `À vérifier`. `ocr_only` shows a warning that OCR digits can be wrong, and any numeric comparison on it stays `À vérifier` until a human confirms the value against the page.

**Omission guard [ADD]:** scan all page text for configured eliminatory keywords. Any hit with no matching requirement is listed as "Passage à contrôler". The UI never claims extraction is complete.

## 10. Rules engine

Pure, deterministic functions: `(requirement, profile, date_limite) -> Check`. No I/O, no LLM, no system clock. R7 runs first as a guard.

| ID | Logic | Result |
|---|---|---|
| R7 | Unrecognised category or doc type, unverified, confidence below minimum, no usable params | `À vérifier` |
| R2 | Required document type absent | `Manquant` |
| R3 | `date_expiration < date_limite` date | `Expiré` |
| R3 | No expiry on file, or deadline unverified | `À vérifier` |
| R4 | Guarantee absent / amount or form differs | `Manquant` / `Non conforme` |
| R5 | Count of references passing amount and age filters below `min_count` | `Non conforme` |
| R6 | Qualification absent or class below required | `Non conforme` |
| R6 | Class ordering for that sector not configured | `À vérifier` |
| R1 | Days to deadline < days needed for missing documents | Global alert, not a Check |

[ADD] details:
- R5: if `similarity_required`, passing numbers give `À vérifier`, since code cannot judge similarity. A reference exactly on the age boundary year is `À vérifier`, since only the year is stored.
- R1 takes `today` as an argument. Missing estimates are shown as "délai non estimable".
- A requirement with several conditions is `Conforme` only if every one is checked and passes. An unchecked condition gives `À vérifier`.
- Gravity: `éliminatoire` if flagged, otherwise `majeur`; `mineur` only by human choice. The flag comes from the LLM, so it is shown with its excerpt for review.

Every Check carries `rule_id` and a French justification naming the compared values.

## 11. Human review

Confirm, correct or reject each line. Each action writes an append-only Correction. Correcting a parameter reruns its rule. Rejected lines stay visible. No bulk "confirm all" [ADD].

## 12. API and UI

| Route | Purpose |
|---|---|
| `POST /profiles`, `GET|PUT /profiles/{id}` | profile |
| `POST /tenders` | upload ZIP/PDF/DOCX, 202 + `tender_id` |
| `GET /tenders/{id}/status` | step, percent, failed pages |
| `GET /tenders/{id}/requirements` | with sources |
| `POST /tenders/{id}/check?profile_id=` | run rules |
| `GET /tenders/{id}/matrix`, `/gaps` | results; gaps sorted by gravity |
| `GET /tenders/{id}/files/{file_id}/page/{n}` | source page image |
| `PATCH /checks/{id}` | review |
| `POST /tenders/{id}/outline` | memo outline |
| `GET /tenders/{id}/export?format=pdf` | export |
| `DELETE /tenders/{id}` [ADD] | purge |

`/ui/*` returns HTML fragments. Errors use `{code, message}`, no stack traces.
UI in French. Status = icon + text, never colour alone. Always show page link, review state and partial-analysis banner. `partial` is never displayed as success.

## 13. Memo outline and export

Outline [ADD, overrides spec §7]: the LLM receives award criteria only and returns headings and named placeholders. Local code fills placeholders from the profile. Unknown placeholder → `[À compléter]`. No invented reference or figure.

PDF via WeasyPrint: matrix, gaps, outline, source pages, review states, generation date, and a notice that results need human validation and unreviewed lines are marked.

## 14. Testing

- Unit: each rule for each status it can return, boundaries included (same-day expiry, exact minimum amount); number and date parsing; `1,5` vs `1,6`; schema rejection; dedup.
- Security: zip bomb, path traversal, macro DOCX, oversized, non-PDF, encrypted and injection-bearing PDFs; script tags in extracted text; profile canary strings absent from every LLM payload and log.
- Integration: 2–3 real archived public tenders including a scan, upload to export. LLM mocked in CI, real in manual runs.
- Ground truth: hand-made checklists; report precision and recall, including numeric params, with sample size.
- Acceptance: every eliminatory requirement detected or flagged; none displayed without source; demo passes 10 times in a row; 3–5 real users tested; before/after timing published as measured.
- Demo fallback: precomputed analyses, clearly labelled as precomputed.

## 15. Definition of done

Acceptance criteria written first → tests pass → `docker compose up` works → no hardcoded value → invariants checked → report written.
One feature at a time, small commits, type hints, no dead code.

## 16. Feature reports (Obsidian)

`docs/reports/F<NN>-<slug>.md`, 40 lines maximum:

```markdown
---
id: F01
title:
status: done | partial | blocked
date: YYYY-MM-DD
tags: [safqatek, feature]
---
## What it does
## Files changed
## Decisions and why
## Tests run and actual results
## Known limits and OPEN items
## Links
[[index]]
```

Add one line per report to `docs/reports/index.md`.

## 17. Milestones

| Window | Deliverable |
|---|---|
| H0–H3 | OCR test, tenders chosen, schema frozen, skeleton + Docker |
| H3–H12 | Ingestion, extraction, verification on 1 real tender, seed profiles |
| H12–H20 | R1–R7 tested, scope frozen |
| H20–H28 | Matrix, gaps, review, correction log |
| H28–H40 | PDF export, outline, measurements, user fixes |
| H40–H48 | Rehearsals, fallback set, code freeze |

If late, cut in order: DOCX, outline, profile form. Never cut verification or review.

## 18. OPEN (team must decide, agent must not guess)

1. LLM provider and model, cloud or local.
2. Document type list and days to obtain each.
3. Qualification sectors and class ordering, from an official source.
4. Eliminatory keyword list, from real tenders.
5. Thresholds in §4, calibrated on real tenders.
