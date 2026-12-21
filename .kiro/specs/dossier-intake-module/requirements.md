# Requirements Document

## Introduction

The dossier-intake-module is a pure Python library (`app/ingestion/`) that accepts a Moroccan public tender dossier uploaded as a single ZIP, PDF, or DOCX file, validates it, decompresses it where necessary, converts DOCX files to PDF using LibreOffice headless, and extracts native page text using PyMuPDF. It produces a list of `SourceFile` records and a list of `Page` records for downstream processing. The module has no FastAPI routes and performs no database writes. All configuration values come from `config.py`; nothing is hardcoded. Per invariant I6, every failure at the file or page level is surfaced to the caller — nothing is silently dropped.

## Glossary

- **DossierIntake**: The module (`app/ingestion/`) that implements all intake logic described in this document.
- **SourceFile**: An in-memory record holding `original_name`, `sha256`, `type` (`pdf`/`docx`/`zip`), `page_count`, and `status` (`ok`/`failed`/`skipped`) for one file extracted from the dossier.
- **Page**: An in-memory record holding `file_id` (reference to a SourceFile), `num` (1-based integer), `method` (`native`), and `text` (extracted string) for one PDF page.
- **UnsupportedFile**: A record surfaced to the caller describing a file that could not be processed, including its `original_name`, detected content type, and the reason it was not analysed.
- **Config**: The typed settings object from `config.py`, which supplies all threshold and limit values at runtime.
- **Magic Bytes**: The leading bytes of a file's binary content used to identify its true format, independent of the file extension or client-supplied filename.
- **Generated Filename**: A UUID-based filename assigned by DossierIntake; the client-supplied filename is never used in any filesystem path.
- **LibreOffice**: The LibreOffice headless process used exclusively for DOCX-to-PDF conversion, run with macros disabled, a timeout, an isolated temporary profile, and no network access.
- **PyMuPDF**: The Python library (`fitz`) used for native text extraction from PDF pages.

## Requirements

### Requirement 1: Accepted Input Formats

**User Story:** As a downstream processing pipeline, I want DossierIntake to accept exactly one ZIP, PDF, or DOCX file per call, so that the pipeline has a single, well-defined entry point for all dossier types.

#### Acceptance Criteria

1. WHEN a caller passes a single PDF file, THEN THE DossierIntake SHALL identify it as a PDF using Magic Bytes and proceed with text extraction.
2. WHEN a caller passes a single file whose content begins with PK Magic Bytes and whose internal member list (read with the ZIP size limits `MAX_ZIP_ENTRIES` and `MAX_UNZIPPED_MB` applied) contains a member named `word/document.xml` or a `[Content_Types].xml` whose content includes an Office Open XML namespace, THEN THE DossierIntake SHALL identify it as a DOCX and route it through the DOCX conversion pipeline.
3. WHEN a caller passes a single file whose content begins with PK Magic Bytes and that file does NOT satisfy the DOCX identification condition in criterion 2 above, THEN THE DossierIntake SHALL identify it as a plain ZIP and route it through the ZIP expansion pipeline.
4. WHEN a caller passes a file whose Magic Bytes do not match PDF, DOCX, or ZIP, THEN THE DossierIntake SHALL return an UnsupportedFile record for that file and SHALL NOT attempt to process its contents.
5. THE DossierIntake SHALL identify file format using Magic Bytes and internal archive inspection where required (see criteria 2 and 3) and SHALL NOT rely on the client-supplied file extension or filename.

---

### Requirement 2: Input Size and Count Limits

**User Story:** As a system operator, I want DossierIntake to enforce configurable size and count limits, so that resource exhaustion from oversized or overpopulated archives is prevented.

#### Acceptance Criteria

1. WHEN a ZIP file is provided, THE DossierIntake SHALL read ZIP entries one at a time and SHALL track the cumulative uncompressed size in bytes; WHEN that total exceeds the value of `MAX_UNZIPPED_MB` multiplied by 1 048 576, THE DossierIntake SHALL abort expansion and SHALL return a failure result describing the limit exceeded.
2. WHEN a ZIP file is provided, THE DossierIntake SHALL count entries as they are read; WHEN the entry count exceeds `MAX_ZIP_ENTRIES`, THE DossierIntake SHALL abort expansion and SHALL return a failure result describing the limit exceeded.
3. WHEN a single PDF or DOCX is provided directly (not via ZIP), THE DossierIntake SHALL verify that its byte size does not exceed the value of `MAX_UPLOAD_MB` multiplied by 1 048 576; IF the file exceeds this limit, THEN THE DossierIntake SHALL return a failure result and SHALL NOT process the file.
4. WHEN page extraction is performed across a dossier, THE DossierIntake SHALL stop adding pages once the total page count reaches `MAX_PAGES` and SHALL surface any files whose pages were not extracted due to this limit as UnsupportedFile records.
5. THE DossierIntake SHALL read all size limits exclusively from Config and SHALL NOT contain hardcoded numeric byte or page thresholds.

---

### Requirement 3: ZIP Expansion Safety

**User Story:** As a security reviewer, I want DossierIntake to expand ZIP archives safely, so that path traversal, symlink attacks, zip bombs, and nested ZIP execution are impossible.

#### Acceptance Criteria

1. WHEN expanding a ZIP file, THE DossierIntake SHALL read entries individually using an entry-by-entry iterator and SHALL NOT call `ZipFile.extractall()` or any equivalent bulk extraction method.
2. WHEN a ZIP entry path contains `..`, an absolute path component, or a drive specifier, THEN THE DossierIntake SHALL reject that entry and SHALL record it as an UnsupportedFile with reason `path_traversal`.
3. WHEN a ZIP entry is a symbolic link, THEN THE DossierIntake SHALL reject that entry and SHALL record it as an UnsupportedFile with reason `symlink`.
4. WHEN a ZIP entry is itself a ZIP file (nested ZIP), THEN THE DossierIntake SHALL record it as an UnsupportedFile with reason `nested_zip` and SHALL NOT open or expand it.
5. WHEN a ZIP entry is encrypted, THEN THE DossierIntake SHALL reject that entry and SHALL record it as an UnsupportedFile with reason `encrypted_entry`.
6. WHEN writing a ZIP entry to a temporary location, THE DossierIntake SHALL write it under a Generated Filename derived from a UUID and SHALL NOT use the entry's original name in any filesystem path.

---

### Requirement 4: Content Type Filtering Inside ZIP

**User Story:** As a downstream pipeline, I want DossierIntake to identify and isolate unsupported files inside a ZIP, so that only processable content enters the pipeline and every unsupported item is surfaced to the caller.

#### Acceptance Criteria

1. WHEN a file extracted from a ZIP has Magic Bytes that identify it as PDF, THE DossierIntake SHALL add it to the processing queue.
2. WHEN a file extracted from a ZIP has Magic Bytes that identify it as DOCX, THE DossierIntake SHALL add it to the DOCX conversion queue.
3. WHEN a file extracted from a ZIP has Magic Bytes that do not match PDF or DOCX (including `.doc`, `.xlsx`, `.rar`, and image formats), THEN THE DossierIntake SHALL record it as an UnsupportedFile with its detected type and reason `unsupported_type` and SHALL NOT attempt to process it.
4. THE DossierIntake SHALL detect content type from Magic Bytes for every ZIP entry and SHALL NOT rely on the entry filename or extension.
5. IF THE DossierIntake produces any UnsupportedFile records for a dossier, THEN THE DossierIntake SHALL include all such records in its return value so that the caller can present them to the user.

---

### Requirement 5: DOCX Conversion

**User Story:** As a downstream pipeline, I want DossierIntake to convert DOCX files to PDF using LibreOffice headless, so that DOCX dossiers can enter the same text-extraction pipeline as native PDFs.

#### Acceptance Criteria

1. WHEN a DOCX file is to be converted, THE DossierIntake SHALL invoke LibreOffice headless via a subprocess call with macro execution disabled (`--nomacroexecution` or equivalent flag).
2. WHEN invoking LibreOffice, THE DossierIntake SHALL pass an isolated temporary profile directory via `--env:UserInstallation` (or equivalent) and SHALL NOT use the system LibreOffice profile.
3. WHEN invoking LibreOffice, THE DossierIntake SHALL enforce a subprocess timeout equal to the configured `LLM_TIMEOUT_S` value (or a dedicated DOCX conversion timeout if one is added to Config); IF the process does not complete within the timeout, THEN THE DossierIntake SHALL terminate the process and SHALL record the DOCX file as a failed SourceFile.
4. WHEN invoking LibreOffice, THE DossierIntake SHALL NOT pass any network-enabling flags to the process. THE DossierIntake SHALL document in source-code comments that OS-level network isolation (such as Docker network policy or Linux namespace restrictions) is a deployment responsibility and is not enforced by this module.
5. WHEN LibreOffice conversion fails for any reason (non-zero exit code, timeout, missing output file), THEN THE DossierIntake SHALL record the DOCX file as a failed SourceFile with the failure reason and SHALL NOT silently skip it.
6. WHEN LibreOffice conversion succeeds, THE DossierIntake SHALL verify that the output PDF exists and is non-empty before proceeding; IF the output is absent or empty, THEN THE DossierIntake SHALL treat the conversion as failed per criterion 5.
7. WHEN a DOCX is converted to PDF, THE DossierIntake SHALL use a Generated Filename for all intermediate and output paths and SHALL NOT use the original DOCX filename in any path.

---

### Requirement 6: PDF Validation

**User Story:** As a security reviewer, I want DossierIntake to validate each PDF before extracting text, so that malformed, encrypted, or malicious PDFs are rejected without executing embedded content.

#### Acceptance Criteria

1. WHEN a PDF file is to be processed, THE DossierIntake SHALL open it with PyMuPDF; IF PyMuPDF raises an exception on open, THEN THE DossierIntake SHALL record it as a failed SourceFile and SHALL NOT process it further.
2. WHEN opening a PDF, THE DossierIntake SHALL check whether the document is encrypted; IF the document is encrypted, THEN THE DossierIntake SHALL record it as a failed SourceFile with reason `encrypted_pdf` and SHALL NOT attempt decryption.
3. WHEN processing a PDF, THE DossierIntake SHALL NOT follow, execute, or open embedded scripts, links, attachments, or JavaScript actions present in the document.
4. WHEN a PDF page count exceeds `MAX_PAGES`, THE DossierIntake SHALL stop extraction at `MAX_PAGES` and SHALL record the truncation in the SourceFile status.

---

### Requirement 7: Native Text Extraction

**User Story:** As a downstream extraction pipeline, I want DossierIntake to extract native text from every PDF page and return it with 1-based page numbers, so that downstream components can cite exact page locations.

#### Acceptance Criteria

1. WHEN a valid PDF is opened, THE DossierIntake SHALL extract text from each page using PyMuPDF's native text extraction and SHALL NOT invoke OCR or any LLM at this stage.
2. WHEN extracting text from a page, THE DossierIntake SHALL assign the page a 1-based `num` equal to its position in the PDF (first page = 1).
3. THE DossierIntake SHALL produce one Page record per extracted page, each carrying `file_id`, `num`, `method` set to `native`, and the extracted `text` string.
4. WHEN PyMuPDF raises an exception while extracting text from a specific page, THEN THE DossierIntake SHALL record that page as failed in the SourceFile status and SHALL continue extracting remaining pages.
5. IF a page produces an empty text string after extraction, THE DossierIntake SHALL still create a Page record for that page with an empty `text` field and SHALL NOT silently omit the page.

---

### Requirement 8: Failure Transparency (Invariant I6)

**User Story:** As a caller of DossierIntake, I want every failure at the file or page level to be explicitly included in the return value, so that the UI can present a complete and accurate list of what was and was not analysed.

#### Acceptance Criteria

1. THE DossierIntake SHALL return, for every call, a result object that separates successfully produced Page records from UnsupportedFile records and failed SourceFile records.
2. WHEN any file in a dossier cannot be processed for any reason, THE DossierIntake SHALL include an UnsupportedFile or failed SourceFile record in the result and SHALL NOT omit it.
3. WHEN any page in a PDF cannot have text extracted, THE DossierIntake SHALL include a record of that failed page in the SourceFile status and SHALL NOT omit it.
4. THE DossierIntake SHALL NOT return a result that implies a dossier was fully processed when any file or page within it failed or was skipped.
5. WHEN a dossier contains only unsupported or failed files and zero Page records are produced, THE DossierIntake SHALL return an empty page list accompanied by all failure records rather than raising an unhandled exception.

---

### Requirement 9: Filesystem and Path Security

**User Story:** As a security reviewer, I want DossierIntake to never use client-supplied names in filesystem paths and to store all temporary files outside the web-serving directory, so that path injection and directory traversal attacks are impossible.

#### Acceptance Criteria

1. THE DossierIntake SHALL generate a UUID-based filename for every file written to a temporary or working directory and SHALL NOT incorporate the client-supplied filename or ZIP entry name into any filesystem path.
2. THE DossierIntake SHALL write all temporary files to a directory that is not under `static/` and that is not reachable by the web server's static file handler.
3. WHEN constructing any filesystem path, THE DossierIntake SHALL use `pathlib.Path` operations or equivalent safe path-joining and SHALL NOT use string concatenation with untrusted input.
4. WHEN a temporary directory is created for processing a dossier and processing FAILS, THE DossierIntake SHALL delete the temporary working directory and all its contents before returning the result. WHEN processing SUCCEEDS, THE DossierIntake SHALL NOT delete the working directory; the IntakeResult SHALL include the path to the working directory so that the caller can manage its lifecycle (for example, deleting it when the tender is purged via `DELETE /tenders/{id}`).

---

### Requirement 10: Configuration Discipline

**User Story:** As a maintainer, I want all numeric thresholds and system-level parameters to be read from Config, so that the module can be tuned without changing source code.

#### Acceptance Criteria

1. THE DossierIntake SHALL read `MAX_ZIP_ENTRIES`, `MAX_UNZIPPED_MB`, `MAX_UPLOAD_MB`, `MAX_PAGES`, and `OCR_DPI` exclusively from the Config object passed to it or imported from `config.py`.
2. THE DossierIntake SHALL NOT contain any numeric literal that represents a size limit, page limit, timeout, or threshold.
3. WHEN the Config object is missing a required field or supplies an out-of-range value, THE DossierIntake SHALL raise a configuration error at module initialisation time and SHALL NOT proceed with file processing.

---

### Requirement 11: Module Boundary

**User Story:** As an architect, I want DossierIntake to be a pure Python library with no FastAPI routes and no database writes, so that it can be tested in isolation and reused by any caller.

#### Acceptance Criteria

1. THE DossierIntake SHALL expose its functionality exclusively through plain Python functions or classes and SHALL NOT define any FastAPI route, endpoint, or middleware.
2. THE DossierIntake SHALL NOT import or call any database session, ORM model write operation, or SQLAlchemy `Session.add()` / `Session.commit()` within its own code.
3. THE DossierIntake SHALL accept input as a file path or bytes object and SHALL return structured Python objects (SourceFile records, Page records, UnsupportedFile records) to the caller.
4. THE DossierIntake SHALL NOT log document content, extracted text, or profile data; log entries SHALL contain only identifiers, timings, and error codes.
