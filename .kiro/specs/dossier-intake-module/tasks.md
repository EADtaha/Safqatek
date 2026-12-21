# Implementation Plan: dossier-intake-module

## Overview

Build the `app/ingestion/` Python library in eight incremental steps: package skeleton → format detection → ZIP expansion (with ZIP security tests) → DOCX conversion (with DOCX security tests) → PDF extraction → public entry point → integration and remaining security tests → final checkpoint. Each step produces runnable code that is immediately wired into the previous step, so there is no orphaned code.

## Tasks

- [x] 1. Create package skeleton — `app/ingestion/` structure, data models, and error types
  - Create `app/ingestion/__init__.py` (empty stub exporting `intake`), `errors.py`, and `models.py`
  - In `models.py`, define the four public dataclasses exactly as specified in design §Data Models: `SourceFile`, `Page`, `UnsupportedFile`, `IntakeResult`
  - `IntakeResult` MUST include `work_dir: Path | None = None`
  - In `errors.py`, define `IntakeError`, `ConversionError`, and `ConfigurationError`
  - Verify that `from app.ingestion.models import IntakeResult` works and that all field types match the design (Literals, `list[int]`, `str | None`, etc.)
  - _Requirements: 8.1, 11.1, 11.3_

- [x] 2. Implement `detect.py` — magic-byte format detection
  - [x] 2.1 Write `detect_format(data: bytes, config: Config) -> Literal["pdf", "docx", "zip"] | None`
    - Return `"pdf"` when `data` starts with `b'%PDF'`
    - For bytes starting with PK magic bytes (`b'PK\x03\x04'`): open `data` as a `zipfile.ZipFile` via `BytesIO` and iterate the member list while applying `config.MAX_ZIP_ENTRIES` and `config.MAX_UNZIPPED_MB` limits during inspection; if either limit is exceeded, return `"zip"` without attempting DOCX identification
    - Return `"docx"` when PK magic is present AND any member name equals exactly `"word/document.xml"`, OR a member named `"[Content_Types].xml"` exists and its content contains the string `"WordprocessingML"`
    - Return `"zip"` when PK magic is present but the DOCX condition above is not satisfied
    - Return `None` for any other byte sequence
    - The function MUST NOT inspect the filename or extension; it receives only `bytes` and `Config`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_

- [x] 3. Implement `zip_expander.py` — safe entry-by-entry ZIP expansion
  - [x] 3.1 Write `expand_zip(data: bytes, config: Config) -> tuple[list[tuple[Path, str, bytes]], list[UnsupportedFile]]`
    - Use `zipfile.ZipFile` on a `BytesIO`; iterate `infolist()` — never call `extractall()`
    - Accumulate `info.file_size` before reading each entry; abort and return `UnsupportedFile(reason='size_limit')` when cumulative total exceeds `config.MAX_UNZIPPED_MB * 1_048_576`
    - Abort and return `UnsupportedFile(reason='entry_count_limit')` when `entry_count > config.MAX_ZIP_ENTRIES`
    - Reject entries with `info.is_symlink()` → `UnsupportedFile(reason='symlink')`
    - Reject entries whose `PurePosixPath(name).parts` contains `..`, or whose path is absolute, or that contain a Windows drive specifier → `UnsupportedFile(reason='path_traversal')`
    - Reject entries with `info.flag_bits & 0x1` set → `UnsupportedFile(reason='encrypted_entry')`
    - Detect nested ZIPs via `detect_format(raw, config)` returning `'zip'` → `UnsupportedFile(reason='nested_zip')`
    - Write safe entries to a caller-supplied `tmp_dir` using `uuid4().hex` filenames only
    - _Requirements: 2.1, 2.2, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.1, 4.2, 4.3, 4.4_

  - [x] 3.2 Write ZIP security tests in `tests/unit/test_zip_expander_security.py`
    - ZIP bomb: construct a ZIP with entries claiming large `file_size`; assert abort before memory exhaustion and correct `UnsupportedFile(reason='size_limit')` returned
    - Path traversal variants: `../etc/passwd`, `/../etc/passwd`, `C:\Windows\System32\cmd.exe`; assert `UnsupportedFile(reason='path_traversal')` for each and no file written at the traversal target
    - Symlink entry: assert `UnsupportedFile(reason='symlink')` and no file written
    - Nested ZIP entry: assert `UnsupportedFile(reason='nested_zip')` and the inner ZIP is not opened
    - Encrypted entry: assert `UnsupportedFile(reason='encrypted_entry')` and no file written
    - UUID path isolation: for arbitrary original entry names, assert every written path matches `[0-9a-f]{32}` and contains no substring from the original entry name
    - _Requirements: 2.1, 2.2, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 9.1_

- [x] 4. Implement `docx_converter.py` — LibreOffice headless DOCX → PDF
  - [x] 4.1 Write `convert_docx_to_pdf(docx_path: Path, output_dir: Path, config: Config) -> Path`
    - Build the subprocess command with: `--headless`, `--norestore`, `--nofirststartwizard`, `--convert-to pdf`, `--outdir`, `--env:UserInstallation=file://{isolated_profile_dir}`, `--infilter="writer_pdf_Export"`
    - Set `HOME` to the isolated profile dir in `env`; do not set `DISPLAY`
    - Use `subprocess.run(..., timeout=config.LIBREOFFICE_TIMEOUT_S, capture_output=True)`
    - On `TimeoutExpired`: kill process, raise `ConversionError("timeout")`
    - On non-zero `returncode`: raise `ConversionError(f"exit_code={proc.returncode}")`
    - Verify output PDF exists and is non-empty; raise `ConversionError("missing_or_empty_output")` otherwise
    - All intermediate paths use `uuid4().hex`; original DOCX filename never appears in any path
    - Add a source-code comment stating that OS-level network isolation (Linux namespaces, Docker network policy) is a deployment responsibility and is not enforced by this module
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7_

  - [x] 4.2 Write DOCX security tests in `tests/unit/test_docx_converter_security.py`
    - Macro DOCX: assert the subprocess call includes `--infilter="writer_pdf_Export"` and/or `--norestore` (macro-disabling flags); use a mock for `subprocess.run`
    - Timeout test: mock `subprocess.run` to raise `subprocess.TimeoutExpired`; assert `ConversionError("timeout")` is raised and the process is killed
    - Non-zero exit code: mock `subprocess.run` returning `returncode=1`; assert `ConversionError` is raised with the exit code
    - Missing output file: mock `subprocess.run` returning `returncode=0` but no output file created; assert `ConversionError("missing_or_empty_output")`
    - Empty output file: same as above but with a zero-byte output file
    - _Requirements: 5.1, 5.3, 5.5, 5.6_

- [x] 5. Implement `pdf_processor.py` — PyMuPDF native text extraction
  - [x] 5.1 Write `extract_pages(pdf_path: Path, file_id: str, config: Config, page_budget: int) -> tuple[list[Page], SourceFile]`
    - Open with `fitz.open(str(pdf_path))`; on exception return `([], SourceFile(status='failed', failure_reason='open_error', ...))`
    - If `doc.is_encrypted`: return `([], SourceFile(status='failed', failure_reason='encrypted_pdf', ...))`
    - Iterate pages up to `min(len(doc), page_budget)`; call `page.get_text()` only — no JS, no link following, no repair flags
    - On per-page exception: append page number to `failed_pages` and continue
    - Set `SourceFile.status = 'partial'` if any pages failed; `'ok'` otherwise
    - Return empty-text `Page` records for image-only pages (never omit a page)
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 7.1, 7.2, 7.3, 7.4, 7.5_

- [x] 6. Implement `__init__.py` — `intake()` public entry point and dispatcher
  - [x] 6.1 Write `intake(data: bytes, filename: str, config: Config) -> IntakeResult`
    - Enforce direct-file size limit (`len(data) > config.MAX_UPLOAD_MB * 1_048_576`) before any processing; return `IntakeResult(unsupported=[UnsupportedFile(reason='size_limit')], work_dir=None)`
    - Call `detect_format(data, config)`; if `None`, return `IntakeResult(unsupported=[UnsupportedFile(reason='unsupported_type')], work_dir=None)`
    - Create a `tempfile.mkdtemp()` working directory (never under `static/`)
    - Wrap all processing in a `try/except`: on any exception, delete the temp directory and re-raise; on success, leave the temp directory in place
    - Dispatch to `zip_expander` for ZIP, write bytes to UUID path for PDF/DOCX
    - For each extracted entry: detect inner format with `detect_format(raw, config)` → route DOCX through `docx_converter` (on `ConversionError`, append failed `SourceFile`) → route PDF through `pdf_processor` with decrementing `page_budget` → unsupported type → `UnsupportedFile`
    - When `page_budget` reaches zero, record remaining files as `UnsupportedFile(reason='size_limit')` and set `truncated_at_page_limit=True`
    - On success, return `IntakeResult(..., work_dir=tmp_dir)` so the caller can manage the directory lifecycle
    - Collect all `Page`, `SourceFile`, `UnsupportedFile` records into `IntakeResult` and return
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.3, 2.4, 4.1, 4.2, 4.3, 8.1, 8.2, 8.3, 8.4, 8.5, 9.2, 9.4, 11.1, 11.2, 11.3_

- [x] 7. Write integration and remaining security tests
  - [x] 7.1 Write end-to-end `intake()` integration tests in `tests/integration/test_intake_integration.py`
    - Full PDF flow: a real 3-page synthetic PDF → assert 3 `Page` records with nums 1–3, `method='native'`, and `work_dir` is a valid path that exists on disk
    - Full DOCX flow: a minimal DOCX → mock LibreOffice subprocess → assert pages extracted from resulting PDF and `work_dir` is preserved on success
    - Full ZIP flow: a ZIP containing one PDF and one unsupported file → assert pages extracted, unsupported file recorded
    - Mixed ZIP with DOCX: ZIP containing a DOCX and a PDF; mock LibreOffice; assert both are processed and results combined
    - All-unsupported ZIP: ZIP containing only `.doc` and `.rar` entries → assert zero pages, all files in `unsupported`, no exception, `work_dir` still returned
    - Temp dir cleanup on failure: assert working directory no longer exists after `intake` raises an exception during processing
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 9.4_

  - [x] 7.2 Write remaining security tests in `tests/unit/test_intake_security.py`
    - Encrypted PDF: bytes from an AES-encrypted PDF; assert `SourceFile(status='failed', failure_reason='encrypted_pdf')` returned and no exception raised
    - Non-PDF bytes renamed to `.pdf`: feed bytes with DOCX magic but `.pdf` extension; assert `detect_format` returns `'docx'`, not `'pdf'`
    - Script-injection PDF: a PDF with a JavaScript action in the content stream; assert only `get_text()` is called and no JS execution occurs (verify no `page.run_js` or equivalent call in `pdf_processor.py`)
    - Canary string test: inject a canary value into a mock profile; assert it does not appear in any subprocess args, log output, or file written to disk
    - _Requirements: 1.5, 6.2, 6.3, 9.1, 11.4_

- [x] 8. Final checkpoint — Run all tests, verify core correctness
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Each task references specific requirements for traceability
- The checkpoint runs `pytest tests/` from the project root
- Tasks 3.2 and 4.2 are required (not optional); security correctness is not deferrable
- `detect_format` takes `config: Config` as its second parameter throughout; callers in `zip_expander` and `__init__.py` must pass `config`
- `IntakeResult.work_dir` is `None` only when processing was rejected before any disk I/O; on success it holds the temp directory path for the caller to manage

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["3.1"] },
    { "id": 3, "tasks": ["3.2", "4.1"] },
    { "id": 4, "tasks": ["4.2", "5.1"] },
    { "id": 5, "tasks": ["6.1"] },
    { "id": 6, "tasks": ["7.1", "7.2"] },
    { "id": 7, "tasks": ["8"] }
  ]
}
```
