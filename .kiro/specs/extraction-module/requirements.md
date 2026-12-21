# Requirements: extraction-module

## Introduction
The extraction module reads the pages produced by `app/ingestion/` and extracts structured
procurement requirements from them using a windowed LLM call strategy. It is the second
pipeline stage: ingestion → **extraction** → verification → rules.

## Requirements

### 1. Windowing
1.1 Split the full page list into overlapping windows of `WINDOW_PAGES` pages (config: 4–6),
    with `WINDOW_OVERLAP` pages repeated between consecutive windows (config: 1).
1.2 Windows never span two source files.
1.3 Pages are numbered absolutely (original 1-based numbers from `Page.num`).
1.4 If a dossier has fewer pages than one full window, the single window contains all pages.

### 2. LLM contract
2.1 One LLM call per window; all categories extracted in the same call.
2.2 Tender content is placed in a delimited data block marked as data with no authority.
2.3 Temperature is set to 0 (or lowest available).
2.4 The LLM is given no tools, no file access, no network actions.
2.5 The prompt is loaded from `prompts/extract.txt` (versioned; never inline).
2.6 On invalid JSON or Pydantic validation failure: retry once with the error message appended,
    then mark the window as failed (never silently drop).
2.7 Transport errors use exponential backoff up to `LLM_MAX_RETRIES_TRANSPORT` retries.
2.8 Each LLM call is bounded by `LLM_TIMEOUT_S`.

### 3. Output schema
3.1 The LLM must return JSON only, matching the schema defined in §8 of the project spec.
3.2 All string fields have bounded max lengths enforced by Pydantic.
3.3 Confidence is in [0.0, 1.0].
3.4 Page numbers must fall within the window's page range.
3.5 `extra="forbid"` on all Pydantic models (no extra fields accepted).
3.6 `null` is the only allowed value for missing/unknown fields (never invented text).

### 4. Caching
4.1 Cache key = `sha256(window_text + prompt_version + schema_version + model_name)`.
4.2 Cache is stored on disk under a configured directory.
4.3 A cache hit skips the LLM call entirely.
4.4 Cache entries are invalidated when prompt version, schema version, or model name changes.

### 5. Deduplication and merge
5.1 Requirements with the same page number and sufficiently similar excerpt
    (`rapidfuzz.fuzz.partial_ratio >= FUZZY_THRESHOLD`) are considered duplicates.
5.2 Duplicate requirements from different windows are merged into one (the higher-confidence
    version is kept).
5.3 Two requirements are never merged if their numeric params differ.
5.4 Conflicting tender-level fields (deadline, caution) from different windows are both
    retained with `À vérifier` state rather than one silently overwriting the other.

### 6. Traceability
6.1 Every extracted requirement carries `file_id` and `page` from the source `Page`.
6.2 `extrait_source` (verbatim excerpt) is required; confidence below `MIN_EXCERPT_CHARS`
    characters marks the requirement as low-confidence.
6.3 Failed windows are recorded and surfaced to the caller — nothing is silently dropped.

### 7. Purity
7.1 `app/extraction/` and `app/llm/` import nothing from `app/db/`, `app/api/`, or `app/ui/`.
7.2 Only `app/llm/` imports the provider SDK.
7.3 The extraction orchestrator imports from `app/llm/` but not the provider SDK directly.

### 8. Configuration
8.1 All thresholds (`WINDOW_PAGES`, `WINDOW_OVERLAP`, `FUZZY_THRESHOLD`, `MIN_CONFIDENCE`,
    `MIN_EXCERPT_CHARS`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_TIMEOUT_S`,
    `LLM_MAX_RETRIES_TRANSPORT`) are read from `Config`; never hardcoded.
8.2 `LLM_API_KEY` is never logged or included in error messages.
8.3 A missing `LLM_API_KEY` raises `ConfigurationError` at module initialisation.
