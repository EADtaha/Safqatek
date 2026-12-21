# Design Document

## Overview

The `dossier-intake-module` is a pure Python library at `app/ingestion/`. It accepts one file (ZIP, PDF, or DOCX), validates it, decompresses ZIP archives entry by entry, converts DOCX to PDF via LibreOffice headless, and extracts native text from every PDF page using PyMuPDF. It returns structured Python objects — a list of `Page` records, a list of `SourceFile` records, and a list of `UnsupportedFile` records — to any caller. It performs no FastAPI routing and no database writes.

All numeric limits, timeouts, and thresholds come from the `Config` object (ultimately `app/config.py`). Nothing is hardcoded. Every failure at the file or page level is included in the return value (invariant I6).

---

## Architecture

```
app/
└── ingestion/
    ├── __init__.py          # Public entry point: intake(file: bytes | Path, config: Config) -> IntakeResult
    ├── detect.py            # Magic-byte format detection
    ├── zip_expander.py      # ZIP expansion (entry-by-entry, UUID filenames, safety checks)
    ├── docx_converter.py    # LibreOffice headless subprocess wrapper
    ├── pdf_processor.py     # PyMuPDF text extraction
    ├── models.py            # SourceFile, Page, UnsupportedFile, IntakeResult dataclasses
    └── errors.py            # Domain error types
```

Dependency direction (from steering §3): `ingestion/` imports only the Python standard library, `fitz` (PyMuPDF), `config.py`, and its own sub-modules. It never imports from `api/`, `db/`, `llm/`, or `ui/`.

---

## Components and Interfaces

### 1. `detect.py` — Format Detection

**Responsibility:** Identify the true format of a byte stream using magic bytes only.

```python
def detect_format(data: bytes, config: Config) -> Literal["pdf", "docx", "zip"] | None:
    """
    Returns 'pdf' if data starts with b'%PDF'.
    For bytes that start with the ZIP magic (PK\\x03\\x04):
      - Opens the bytes as a zipfile.ZipFile from a BytesIO in-memory buffer.
      - Applies ZIP limits (MAX_ZIP_ENTRIES, MAX_UNZIPPED_MB) during member
        list inspection; if either limit is exceeded, returns 'zip' rather
        than attempting further DOCX identification.
      - Returns 'docx' if any member name equals exactly 'word/document.xml',
        OR if a member named '[Content_Types].xml' exists and its content
        contains the string 'WordprocessingML'.
      - Returns 'zip' if the PK check passes but the DOCX condition above
        is not satisfied.
    Returns None for any other byte sequence.
    The filename and extension are ignored entirely.
    """
```

DOCX vs plain ZIP disambiguation: open the bytes as an in-memory `zipfile.ZipFile` (via `BytesIO`) and iterate the member list while applying the configured `MAX_ZIP_ENTRIES` and `MAX_UNZIPPED_MB` limits. A DOCX is confirmed if any member name equals exactly `word/document.xml`, or if a member named `[Content_Types].xml` is present and its content includes the string `WordprocessingML`. Any ZIP that passes the PK magic check but fails the DOCX condition above is treated as a plain ZIP. No 4 KB heuristic or string-scanning of raw bytes is used.

---

### 2. `models.py` — Data Records

Defines the Python dataclasses that form the public interface of the module. See **Data Models** section for full definitions.

---

### 3. `zip_expander.py` — ZIP Expansion

**Responsibility:** Expand a ZIP archive safely and return a list of `(generated_path, original_name, raw_bytes)` tuples for further processing.

**Algorithm:**

```
open ZipFile from bytes in memory
entry_count = 0
cumulative_uncompressed = 0

for info in zipfile.infolist():
    entry_count += 1
    if entry_count > config.MAX_ZIP_ENTRIES:
        → abort, return UnsupportedFile(reason='entry_count_limit')

    if info.is_symlink():
        → record UnsupportedFile(reason='symlink'), continue

    name = info.filename
    if '..' in PurePosixPath(name).parts or PurePosixPath(name).is_absolute() \
       or has_drive_specifier(name):
        → record UnsupportedFile(reason='path_traversal'), continue

    if info.flag_bits & 0x1:          # encrypted bit
        → record UnsupportedFile(reason='encrypted_entry'), continue

    # Accumulate size *before* reading
    cumulative_uncompressed += info.file_size
    if cumulative_uncompressed > config.MAX_UNZIPPED_MB * 1_048_576:
        → abort, return failure result (size_limit)

    raw = zipfile.read(info)          # actual read (counted already)
    ext = PurePosixPath(name).suffix.lower()

    if ext in ('.zip',) or detect_format(raw) == 'zip' and not is_docx(raw):
        # Nested ZIP
        → record UnsupportedFile(reason='nested_zip'), continue

    generated_path = tmp_dir / uuid4().hex
    generated_path.write_bytes(raw)
    yield (generated_path, name, raw)
```

The original `name` is stored in `SourceFile.original_name` for display but never used in a path.

---

### 4. `docx_converter.py` — DOCX → PDF via LibreOffice

**Responsibility:** Convert a DOCX file to PDF using LibreOffice headless in a sandboxed subprocess.

```python
def convert_docx_to_pdf(
    docx_path: Path,
    output_dir: Path,
    config: Config,
) -> Path:
    """
    Runs LibreOffice headless. Raises ConversionError on any failure.
    """
```

**Subprocess construction:**

```python
cmd = [
    "libreoffice",
    "--headless",
    "--norestore",
    "--nofirststartwizard",
    "--convert-to", "pdf",
    "--outdir", str(output_dir),
    f"--env:UserInstallation=file://{isolated_profile_dir}",
    str(docx_path),
]
env = {**os.environ, "HOME": str(isolated_profile_dir)}
# No DISPLAY set intentionally (headless)
```

Flags:
- `--headless`: no GUI
- `--norestore`: skip crash recovery (prevents hanging)
- `--nofirststartwizard`: skip setup dialog
- `--convert-to pdf`: output format
- `--env:UserInstallation=file://...`: isolated profile prevents system profile corruption
- Macros: LibreOffice respects `--norestore` + no macro path; additionally pass `--infilter="writer_pdf_Export"` to restrict input processing
- No network-enabling flags are passed to the subprocess. OS-level network isolation (Linux namespaces, Docker network policy) is a deployment responsibility; add a comment to that effect in the source.

**Timeout and error handling:**

```python
try:
    proc = subprocess.run(
        cmd, env=env,
        timeout=config.LIBREOFFICE_TIMEOUT_S,
        capture_output=True,
    )
except subprocess.TimeoutExpired:
    proc.kill()
    raise ConversionError("timeout")

if proc.returncode != 0:
    raise ConversionError(f"exit_code={proc.returncode}")

expected_pdf = output_dir / (docx_path.stem + ".pdf")
if not expected_pdf.exists() or expected_pdf.stat().st_size == 0:
    raise ConversionError("missing_or_empty_output")
```

All intermediate and output paths use generated UUIDs. The original DOCX filename never appears in any path.

---

### 5. `pdf_processor.py` — Native Text Extraction

**Responsibility:** Open a PDF with PyMuPDF, validate it, and extract native text from each page.

```python
def extract_pages(
    pdf_path: Path,
    file_id: str,
    config: Config,
    page_budget: int,       # MAX_PAGES minus pages already extracted
) -> tuple[list[Page], SourceFile]:
```

**Algorithm:**

```
try:
    doc = fitz.open(str(pdf_path))
except Exception as e:
    return [], SourceFile(status='failed', failure_reason='open_error', ...)

if doc.is_encrypted:
    return [], SourceFile(status='failed', failure_reason='encrypted_pdf', ...)

pages = []
failed_pages = []
limit = min(len(doc), page_budget)

for i in range(limit):
    try:
        text = doc[i].get_text()         # returns "" for image-only pages
        pages.append(Page(file_id=file_id, num=i+1, method='native', text=text))
    except Exception:
        failed_pages.append(i + 1)       # 1-based, surfaced in SourceFile

status = 'ok' if not failed_pages else 'partial'
truncated = len(doc) > page_budget

return pages, SourceFile(
    page_count=len(doc),
    status='failed' if not pages and failed_pages else status,
    failed_pages=failed_pages,
    ...
)
```

PyMuPDF is called with no JavaScript execution and no network access. No `open_with_repair` or any flag that executes embedded actions.

---

### 6. `__init__.py` — Public Entry Point

```python
def intake(
    data: bytes,
    filename: str,       # for display/UnsupportedFile only; never used in paths
    config: Config,
) -> IntakeResult:
```

**Flow:**

```
1. If len(data) > config.MAX_UPLOAD_MB * 1_048_576 and format is pdf|docx:
   → return IntakeResult with one UnsupportedFile(reason='size_limit'), work_dir=None

2. fmt = detect_format(data, config)
   if fmt is None:
   → return IntakeResult with one UnsupportedFile(reason='unsupported_type'), work_dir=None

3. Create a temporary working directory (not under static/)

4. try:
     Dispatch:
       - fmt == 'zip': call zip_expander, get list of (path, orig_name, raw)
       - fmt == 'pdf': [(write data under UUID path, filename, data)]
       - fmt == 'docx': [(write data under UUID path, filename, data)]

     For each extracted file (path, orig_name, raw):
       a. detect inner format
       b. DOCX → call docx_converter → on ConversionError, append failed SourceFile, continue
       c. PDF → call pdf_processor with remaining page_budget
       d. other → append UnsupportedFile(reason='unsupported_type')

     Collect all pages, source_files, unsupported into IntakeResult

   except Exception:
     Delete temporary directory
     raise

5. On success, do NOT delete the working directory.
   Return IntakeResult(..., work_dir=tmp_dir)
```

The page budget is decremented as pages are added. When it hits zero, remaining files are added as UnsupportedFile records with reason `size_limit` (page limit variant).

The caller is responsible for deleting `work_dir` when it no longer needs the intermediate files (for example, when the tender is purged via `DELETE /tenders/{id}`). `work_dir` is `None` only when no directory was created (e.g., the file was rejected before the directory was needed).

---

## Data Flow Diagram

```
caller
  │
  ▼
intake(data: bytes, filename: str, config: Config)
  │
  ├─ detect_format(data)
  │      │
  │      ├─ 'pdf'   ──────────────────────────────────────► pdf_processor
  │      │                                                        │
  │      ├─ 'docx'  ──► docx_converter ──► (pdf path) ──────► pdf_processor
  │      │                 (LibreOffice)
  │      ├─ 'zip'   ──► zip_expander
  │      │                 │
  │      │                 ├─ safe entries ──► detect inner format
  │      │                 │                      ├─ pdf ──────► pdf_processor
  │      │                 │                      └─ docx ─► docx_converter ─► pdf_processor
  │      │                 └─ unsafe entries ──► UnsupportedFile
  │      │
  │      └─ None    ──► UnsupportedFile(unsupported_type)
  │
  ▼
IntakeResult(pages, source_files, unsupported, truncated_at_page_limit)
```

---

## Error Handling

| Failure scenario | Handling |
|---|---|
| Unknown magic bytes | `UnsupportedFile(reason='unsupported_type')` |
| File exceeds `MAX_UPLOAD_MB` | `UnsupportedFile(reason='size_limit')` |
| ZIP entry count > `MAX_ZIP_ENTRIES` | Abort ZIP, single `UnsupportedFile(reason='entry_count_limit')` |
| ZIP uncompressed size > `MAX_UNZIPPED_MB` | Abort ZIP, single `UnsupportedFile(reason='size_limit')` |
| Path traversal in ZIP entry | `UnsupportedFile(reason='path_traversal')` per entry |
| Symlink in ZIP entry | `UnsupportedFile(reason='symlink')` per entry |
| Nested ZIP | `UnsupportedFile(reason='nested_zip')` per entry |
| Encrypted ZIP entry | `UnsupportedFile(reason='encrypted_entry')` per entry |
| LibreOffice timeout | `SourceFile(status='failed', failure_reason='conversion_timeout')` |
| LibreOffice non-zero exit | `SourceFile(status='failed', failure_reason='conversion_error')` |
| LibreOffice empty output | `SourceFile(status='failed', failure_reason='conversion_empty_output')` |
| PyMuPDF fails to open PDF | `SourceFile(status='failed', failure_reason='open_error')` |
| Encrypted PDF | `SourceFile(status='failed', failure_reason='encrypted_pdf')` |
| Per-page extraction error | Page added to `SourceFile.failed_pages`; extraction continues |
| Page budget exhausted | Remaining files → `UnsupportedFile(reason='size_limit')`, `truncated_at_page_limit=True` |
| All files failed, zero pages | `IntakeResult(pages=[], work_dir=tmp_dir)` with full failure records; no exception raised |

---

## Configuration Dependencies

| Config key | Used in |
|---|---|
| `MAX_UPLOAD_MB` | `intake()` direct-file size check |
| `MAX_ZIP_ENTRIES` | `zip_expander` entry counter |
| `MAX_UNZIPPED_MB` | `zip_expander` cumulative size counter |
| `MAX_PAGES` | `pdf_processor` page budget |
| `LIBREOFFICE_TIMEOUT_S` | `docx_converter` subprocess timeout |

No numeric literal representing any of these thresholds appears in module source code.

---

## Data Models

The module's public data layer is defined in `app/ingestion/models.py` using Python `dataclasses`.

```python
from dataclasses import dataclass, field
from typing import Literal

@dataclass
class SourceFile:
    id: str                        # UUID assigned by DossierIntake
    original_name: str             # Client-supplied name (display only, never in paths)
    sha256: str
    type: Literal["pdf", "docx", "zip"]
    page_count: int
    status: Literal["ok", "failed", "partial"]
    failure_reason: str | None = None
    failed_pages: list[int] = field(default_factory=list)  # 1-based page nums

@dataclass
class Page:
    file_id: str                   # References SourceFile.id
    num: int                       # 1-based
    method: Literal["native"]
    text: str                      # Empty string for image-only pages; never omitted

@dataclass
class UnsupportedFile:
    original_name: str
    detected_type: str | None      # MIME-like string or None if unknown
    reason: Literal[
        "unsupported_type",
        "path_traversal",
        "symlink",
        "nested_zip",
        "encrypted_entry",
        "encrypted_pdf",
        "size_limit",
        "entry_count_limit",
        "conversion_failed",
    ]

@dataclass
class IntakeResult:
    pages: list[Page]
    source_files: list[SourceFile]
    unsupported: list[UnsupportedFile]
    truncated_at_page_limit: bool = False  # True when MAX_PAGES was hit mid-dossier
    work_dir: Path | None = None           # Path to the working temp directory;
                                           # None if no directory was created (e.g., rejected before processing).
                                           # On success, the caller owns this directory and must delete it.
                                           # On failure (exception), the directory is deleted before the exception propagates.
```

**Invariants on `IntakeResult`:**

- `pages` contains only records for files represented in `source_files`.
- `source_files` and `unsupported` together account for every file attempted.
- `truncated_at_page_limit=True` implies at least one `UnsupportedFile` exists with `reason='size_limit'` (page-budget variant).
- `work_dir` is `None` only when no temporary directory was created (input rejected before any disk I/O). Otherwise it is a `Path` to the working directory, which the caller must delete when done.
- No field derived from document content ever appears in a log entry. Only `SourceFile.id`, `Page.num`, status values, and timings are logged.

**Domain error types (`errors.py`):**

```python
class IntakeError(Exception): ...          # Base class; never escapes public API
class ConversionError(IntakeError): ...    # Raised inside docx_converter only
class ConfigurationError(IntakeError): ... # Raised at module init for bad config
```

---

## Testing Strategy

### Unit Tests

Each sub-module is tested in isolation with no real filesystem writes (using `tmp_path` pytest fixture) and no real LibreOffice or PyMuPDF calls where avoidable.

**`detect.py`**: Test every magic-byte combination — valid PDF header, DOCX header (ZIP + `word/document.xml` member), plain ZIP header, and several random byte sequences that should return `None`. Test that the filename argument has no effect on the return value.

**`zip_expander.py`**: Construct in-memory ZIP archives (using `zipfile.ZipFile` in write mode against a `BytesIO`) for each safety case: path traversal with `..`, absolute path, Windows drive specifier, symlink flag, nested ZIP, encrypted entry, cumulative size breach, entry count breach. Assert the correct `UnsupportedFile.reason` appears and no file is written.

**`docx_converter.py`**: Mock `subprocess.run`. Cover: normal success, non-zero exit code, `TimeoutExpired`, missing output file, empty output file. Assert `ConversionError` is raised in each failure case with an informative message.

**`pdf_processor.py`**: Use real PyMuPDF with small synthetic PDFs (created programmatically with `fitz.open()`). Cover: valid N-page PDF → N Pages with nums 1..N; encrypted PDF → failed SourceFile; malformed bytes → failed SourceFile; page-budget exhaustion → truncation; single page exception → remaining pages still returned.

**`__init__.py` integration**: Wire all components with real tmp directories. Cover the full flow for each top-level format (PDF, DOCX with mocked LibreOffice, ZIP).

### Security Tests

Located in `tests/security/`:

- ZIP bomb: a ZIP whose entries claim large uncompressed sizes; assert abort before memory exhaustion.
- Path traversal variants: `../etc/passwd`, `/../etc/passwd`, `C:\Windows\System32\cmd.exe`.
- Macro DOCX: a DOCX with an embedded macro; assert subprocess call includes macro-disabling flag.
- Encrypted PDF: assert `UnsupportedFile(reason='encrypted_pdf')`.
- Non-PDF bytes renamed to `.pdf`: assert magic-byte detection returns the correct type, not `pdf`.
- Script-injection PDF: a PDF with JavaScript in the content stream; assert `get_text()` only, no execution.
- Canary strings: profile data must never appear in subprocess args, log output, or any written file.

---

## Security Constraints

1. **Magic bytes only**: `detect_format` reads the first 8 bytes; filename and extension are ignored everywhere except `SourceFile.original_name` (display-only).
2. **UUID paths**: every file written to disk uses `uuid4().hex` as the filename. The original name never appears in any `Path` operation.
3. **Path joining**: all path construction uses `pathlib.Path /` operator. No string concatenation with untrusted input.
4. **Static directory isolation**: the working temp directory is created under `tempfile.gettempdir()` or a configured `INTAKE_TMP_DIR`, never under `static/`.
5. **Temp cleanup**: the temp directory is deleted in a `finally` block after `IntakeResult` is fully constructed.
6. **LibreOffice sandbox**: isolated profile, `--norestore`, `--headless`, no network-enabling flags passed to the subprocess. OS-level network isolation (Linux namespaces, Docker network policy) is a deployment responsibility; this is documented in a source-code comment.
7. **PyMuPDF passive mode**: `fitz.open()` with no repair flags; `page.get_text()` only; no JavaScript, no link following.
8. **No logging of content**: logs contain `file_id`, `page_num`, `status`, and timing only. Extracted text and original filenames are not logged.

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Magic-Byte Dispatch

*For any* byte stream, the format returned by `detect_format` depends solely on the leading magic bytes; changing only the filename or file extension while keeping the byte content identical SHALL produce the same detected format (or `None`).

**Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5**

---

### Property 2: Oversized Direct Upload is Rejected Before Processing

*For any* byte stream whose length exceeds `config.MAX_UPLOAD_MB * 1_048_576`, the call to `intake` SHALL return an `IntakeResult` where `pages` is empty and `unsupported` contains exactly one record with `reason='size_limit'`; no file SHALL be written to disk and no subprocess SHALL be spawned.

**Validates: Requirements 2.3**

---

### Property 3: ZIP Cumulative Size Limit is Enforced Incrementally

*For any* ZIP archive whose cumulative uncompressed entry sizes exceed `config.MAX_UNZIPPED_MB * 1_048_576`, `zip_expander` SHALL abort before fully expanding the archive and SHALL return a failure result; it SHALL NOT read or write bytes beyond the threshold.

**Validates: Requirements 2.1**

---

### Property 4: ZIP Entry Count Limit is Enforced

*For any* ZIP archive with more than `config.MAX_ZIP_ENTRIES` entries, `zip_expander` SHALL abort once the limit is crossed and SHALL return a failure result; it SHALL NOT process entries beyond the limit.

**Validates: Requirements 2.2**

---

### Property 5: Page Budget is Never Exceeded

*For any* dossier input (regardless of number of files), the total number of `Page` records in the returned `IntakeResult` SHALL NOT exceed `config.MAX_PAGES`.

**Validates: Requirements 2.4**

---

### Property 6: Path Traversal Entries are Always Rejected

*For any* ZIP archive containing at least one entry whose `filename` field contains `..`, an absolute path component (`/` prefix), or a Windows drive specifier, that entry SHALL appear as an `UnsupportedFile(reason='path_traversal')` in the result and SHALL NOT cause any file to be written to disk at the traversal target.

**Validates: Requirements 3.2**

---

### Property 7: UUID Path Isolation

*For any* intake call with any input filename or ZIP entry name, every path passed to a filesystem write operation SHALL match the pattern `[0-9a-f]{32}` (a UUID hex string) and SHALL contain no substring derived from the original filename or ZIP entry name.

**Validates: Requirements 3.6, 9.1**

---

### Property 8: DOCX Conversion Failure Resilience

*For any* DOCX file whose LibreOffice conversion fails (timeout, non-zero exit code, or missing/empty output), `intake` SHALL return an `IntakeResult` where that file appears as a `SourceFile` with `status='failed'` and SHALL NOT raise an unhandled exception; all other successfully processed files in the same dossier SHALL still appear in the result.

**Validates: Requirements 5.3, 5.5, 5.6**

---

### Property 9: Page Extraction Invariant

*For any* valid, non-encrypted PDF with N pages where N ≤ `config.MAX_PAGES`, the returned `Page` records SHALL number exactly N, their `num` fields SHALL form the contiguous set {1, 2, …, N}, every record SHALL have `method='native'`, and every `text` field SHALL be a string (possibly empty).

**Validates: Requirements 7.1, 7.2, 7.3, 7.5**

---

### Property 10: Per-Page Failure Does Not Stop Extraction

*For any* PDF where exactly one page raises an exception during `get_text()`, the remaining N−1 pages SHALL still appear as `Page` records in the result, and the failing page number SHALL be listed in `SourceFile.failed_pages`.

**Validates: Requirements 7.4**

---

### Property 11: Failure Transparency (Invariant I6)

*For any* intake call, the union of `IntakeResult.pages` (by `file_id`), `IntakeResult.source_files`, and `IntakeResult.unsupported` SHALL account for every file and every page that was attempted; no file or page failure SHALL be silently omitted, and when all files fail the result SHALL still be a valid `IntakeResult` with an empty `pages` list rather than an unhandled exception.

**Validates: Requirements 8.1, 8.2, 8.3, 8.4, 8.5**

---

### Property 12: Temporary Directory Cleanup on Failure

*For any* intake call that creates a temporary working directory and then encounters a handled or unhandled error during processing, that directory SHALL no longer exist on the filesystem after `intake` returns. When processing succeeds, the directory SHALL be preserved and its path SHALL be returned in `IntakeResult.work_dir` for the caller to manage.

**Validates: Requirements 9.4**
