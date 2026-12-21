"""Application configuration.

All numeric thresholds, timeouts, and limits are defined here.
No magic numbers appear in the module source code — every value is read
exclusively from this Config object.

Loading order (later values win):
  1. Dataclass field defaults
  2. Environment variables (or .env file, loaded at import time)

Usage::

    from app.config import Config
    config = Config.from_env()   # loads .env, applies overrides
    # or just:
    config = Config()            # uses defaults only (useful in tests)
"""

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv() -> None:
    """Load .env from the project root if present (never fails if absent)."""
    try:
        from dotenv import load_dotenv
        env_path = Path(__file__).parent.parent / ".env"
        load_dotenv(env_path, override=False)  # never overwrites already-set env vars
    except ImportError:
        pass  # python-dotenv not installed — fall back to environment only


_load_dotenv()


@dataclass
class Config:
    # ── ZIP limits ────────────────────────────────────────────────────────────
    MAX_ZIP_ENTRIES: int = 50
    """Maximum number of entries allowed in a ZIP archive."""

    MAX_UNZIPPED_MB: float = 200.0
    """Maximum cumulative uncompressed size (in megabytes) of a ZIP archive."""

    # ── Upload limits ─────────────────────────────────────────────────────────
    MAX_UPLOAD_MB: float = 30.0
    """Maximum size (in megabytes) of a directly uploaded PDF or DOCX file."""

    MAX_PAGES: int = 200
    """Maximum total pages extracted across all files in a single dossier."""

    # ── LibreOffice settings ──────────────────────────────────────────────────
    LIBREOFFICE_TIMEOUT_S: float = 120.0
    """Seconds before the LibreOffice headless subprocess is killed."""

    # ── LLM settings ─────────────────────────────────────────────────────────
    LLM_PROVIDER: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    """Base URL for the OpenAI-compatible chat completions API (Google AI Studio)."""

    LLM_MODEL: str = "gemini-2.0-flash-lite"
    """Model name. gemini-2.0-flash-lite: fast, low-cost. Upgrade to gemini-2.0-flash
    if extraction quality needs improvement."""

    LLM_API_KEY: str = ""
    """API key — empty string means not configured; raises ConfigurationError at use time.
    Set via LLM_API_KEY env var or .env file. NEVER commit a real key."""

    LLM_TIMEOUT_S: float = 60.0
    """Seconds before an LLM HTTP request is aborted."""

    LLM_MAX_RETRIES_TRANSPORT: int = 2
    """Maximum retries for transient transport errors (backoff: 1s, 2s, 4s)."""

    # ── Extraction / windowing ────────────────────────────────────────────────
    WINDOW_PAGES: int = 5
    """Pages per extraction window (spec allows 4–6)."""

    WINDOW_OVERLAP: int = 1
    """Pages repeated between consecutive windows."""

    FUZZY_THRESHOLD: int = 85
    """Minimum rapidfuzz partial_ratio score to consider two excerpts duplicates."""

    MIN_CONFIDENCE: float = 0.70
    """Minimum LLM confidence; below this a requirement gets À vérifier."""

    MIN_EXCERPT_CHARS: int = 20
    """Minimum excerpt length for a requirement to be considered verifiable."""

    # ── Cache ─────────────────────────────────────────────────────────────────
    CACHE_DIR: str = ".cache/llm"
    """Directory for the LLM response disk cache (relative to working directory)."""

    # ── OCR ───────────────────────────────────────────────────────────────────
    OCR_DPI: int = 300
    """DPI used when rasterising pages for OCR."""

    OCR_LANGS: str = "fra"
    """Tesseract language codes, comma-separated (e.g. 'fra' or 'fra+ara')."""

    # ── App ───────────────────────────────────────────────────────────────────
    TIMEZONE: str = "Africa/Casablanca"
    """IANA timezone name for deadline calculations."""

    # ── Factory ───────────────────────────────────────────────────────────────

    @classmethod
    def from_env(cls) -> "Config":
        """Create a Config instance with values overridden from environment variables.

        Environment variables take precedence over dataclass defaults.
        The .env file is already loaded at module import time by _load_dotenv().
        """
        def _int(key: str, default: int) -> int:
            return int(os.environ[key]) if key in os.environ else default

        def _float(key: str, default: float) -> float:
            return float(os.environ[key]) if key in os.environ else default

        def _str(key: str, default: str) -> str:
            return os.environ.get(key, default)

        return cls(
            MAX_ZIP_ENTRIES=_int("MAX_ZIP_ENTRIES", 50),
            MAX_UNZIPPED_MB=_float("MAX_UNZIPPED_MB", 200.0),
            MAX_UPLOAD_MB=_float("MAX_UPLOAD_MB", 30.0),
            MAX_PAGES=_int("MAX_PAGES", 200),
            LIBREOFFICE_TIMEOUT_S=_float("LIBREOFFICE_TIMEOUT_S", 120.0),
            LLM_PROVIDER=_str("LLM_PROVIDER", "https://generativelanguage.googleapis.com/v1beta/openai"),
            LLM_MODEL=_str("LLM_MODEL", "gemini-2.0-flash-lite"),
            LLM_API_KEY=_str("LLM_API_KEY", ""),
            LLM_TIMEOUT_S=_float("LLM_TIMEOUT_S", 60.0),
            LLM_MAX_RETRIES_TRANSPORT=_int("LLM_MAX_RETRIES_TRANSPORT", 2),
            WINDOW_PAGES=_int("WINDOW_PAGES", 5),
            WINDOW_OVERLAP=_int("WINDOW_OVERLAP", 1),
            FUZZY_THRESHOLD=_int("FUZZY_THRESHOLD", 85),
            MIN_CONFIDENCE=_float("MIN_CONFIDENCE", 0.70),
            MIN_EXCERPT_CHARS=_int("MIN_EXCERPT_CHARS", 20),
            CACHE_DIR=_str("CACHE_DIR", ".cache/llm"),
            OCR_DPI=_int("OCR_DPI", 300),
            OCR_LANGS=_str("OCR_LANGS", "fra"),
            TIMEZONE=_str("TIMEZONE", "Africa/Casablanca"),
        )
