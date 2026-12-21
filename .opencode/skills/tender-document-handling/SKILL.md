---
name: Tender Document Handling
description: Use when inspecting Moroccan tender dossiers (ZIP/PDF/DOCX), creating test fixtures, checking converted documents, or debugging ingestion/OCR output in Safqatek.
---

# Tender Document Handling

How to work with real tender files in this project without violating the zero-trust rules.

## Where the files are

- Real dossier (untracked, gitignored): `Notebook/05.CPA.2026 (1)/05.CPA.2026/`
  contains `REGLEMENT DE CONSULTATION.docx`, `CPS SIEGE BIR GANDOUZ.docx`,
  `Avis en arabe.docx`, `Avis en Français.docx`, `acte d'engagement.docx`,
  `declaration su l'honneur.docx`, `BDP.xlsx`, plus a `~$...docx` lock file.
- Archived ZIP: `Notebook/05.CPA.2026.zip` and the fixture `tests/fixtures/05.CPA.2026.zip`.
- Specs: `Notebook/Safqatek - Cahier des charges techniques v1.1.pdf` (steering file wins on conflict).

Paths contain spaces, accents and parentheses — always quote them.

## Inspecting safely

- List, never bulk-extract: `unzip -l "Notebook/05.CPA.2026.zip"`.
- For ad-hoc reading in Python use `zipfile.ZipFile` entry by entry; never
  `extractall()` (see `.kiro/steering/safqatek.md` §7.0).
- Read PDFs with PyMuPDF (`import fitz`), keeping original 1-based page numbers.
- Inspect DOCX only via read-only extraction of `word/document.xml` or by converting
  to PDF; do not run macros or follow external links.
- `.xlsx` (BDP) is unsupported by the pipeline and must be surfaced as `unsupported_type`,
  never silently ignored.

## DOCX → PDF

- LibreOffice headless is installed (`soffice --version` → 26.8.3.1).
- Conversion uses an isolated temporary profile, a timeout, and runs headless.
- Page numbers after conversion may differ from Word — the UI must say so.
- Tables can shift during conversion; compare converted tables against the original.

## OCR / scans

- Check languages with `tesseract --list-langs`. As of 2026-12-21 tesseract is **not
  installed** here, so OCR tests cannot run until `tesseract-ocr-fra` (and `-ara` for
  Arabic avis) is installed.
- OCR pipeline order (§7.1): native PyMuPDF text → if under `MIN_NATIVE_TEXT_CHARS` or
  garbled: grayscale → deskew → adaptive threshold → Tesseract → multimodal LLM fallback.
- Never treat OCR digits as exact for comparisons; numeric checks stay `À vérifier`
  until a human confirms (`ocr_only`).

## Adding fixtures

- Put fixtures under `tests/fixtures/` only; keep them small and free of personal data.
- Build synthetic PDFs/DOCX/ZIPs in tests where possible (`tmp_path`).
- Mark tests that need LibreOffice, Tesseract or a real LLM with `@pytest.mark.integration`.
- Never copy real profiles, real company documents or API keys into the repo.

## Quick checks

```sh
python -m pytest tests/unit/test_detect.py tests/unit/test_pdf_processor.py -q
python -m pytest tests/integration/test_intake_integration.py -q
python -m pytest tests/integration/test_real_tender_intake.py -m integration -q
```
