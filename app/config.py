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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

import yaml
from yaml import YAMLError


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
    LLM_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    """Base URL for the OpenAI-compatible chat completions API."""

    LLM_MODEL: str = "gemini-2.0-flash-lite"
    """Model name."""

    LLM_API_KEY: str = ""
    """API key — empty string means not configured; raises ConfigurationError at use time.
    Set via LLM_API_KEY env var or .env file. NEVER commit a real key."""

    LLM_WINDOW_INTERVAL_S: float = 7.0
    """Seconds to wait between consecutive window calls (rate-limit headroom)."""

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

    # ── Persistence ───────────────────────────────────────────────────────────
    DATABASE_URL: str = "sqlite:///./data/safqatek.db"
    """SQLAlchemy database URL (SQLite by default)."""

    UPLOAD_DIR: str = "data/uploads"
    """Directory for stored uploads/page sources, outside static/."""

    PAGE_IMAGE_DPI: int = 120
    """Rendering DPI for source-page images."""

    PAGE_IMAGE_MAX_PIXELS: int = 4_000_000
    """Maximum pixel area for a rendered source-page image."""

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
            LLM_BASE_URL=_str("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"),
            LLM_MODEL=_str("LLM_MODEL", "gemini-2.0-flash-lite"),
            LLM_API_KEY=_str("LLM_API_KEY", ""),
            LLM_WINDOW_INTERVAL_S=_float("LLM_WINDOW_INTERVAL_S", 7.0),
            WINDOW_PAGES=_int("WINDOW_PAGES", 5),
            WINDOW_OVERLAP=_int("WINDOW_OVERLAP", 1),
            FUZZY_THRESHOLD=_int("FUZZY_THRESHOLD", 85),
            MIN_CONFIDENCE=_float("MIN_CONFIDENCE", 0.70),
            MIN_EXCERPT_CHARS=_int("MIN_EXCERPT_CHARS", 20),
            CACHE_DIR=_str("CACHE_DIR", ".cache/llm"),
            OCR_DPI=_int("OCR_DPI", 300),
            OCR_LANGS=_str("OCR_LANGS", "fra"),
            TIMEZONE=_str("TIMEZONE", "Africa/Casablanca"),
            DATABASE_URL=_str("DATABASE_URL", "sqlite:///./data/safqatek.db"),
            UPLOAD_DIR=_str("UPLOAD_DIR", "data/uploads"),
            PAGE_IMAGE_DPI=_int("PAGE_IMAGE_DPI", 120),
            PAGE_IMAGE_MAX_PIXELS=_int("PAGE_IMAGE_MAX_PIXELS", 4_000_000),
        )


# ── Domain configuration (config/*.yaml) ───────────────────────────────────────

class DomainConfigError(ValueError):
    """Invalid or missing domain configuration file."""


@dataclass(frozen=True)
class DocumentTypeInfo:
    label: str
    days_needed: int | None = None


@dataclass(frozen=True)
class DomainData:
    """Verified domain data loaded from ``config/*.yaml``.

    Exposes ``known_doc_types``, ``days_needed`` and ``qualification_order``
    compatible with ``app.rules.RuleConfig`` (duck typing). Missing or empty
    data is valid and leads to safe ``À vérifier`` behaviour in the rules.
    """

    document_types: Mapping[str, DocumentTypeInfo] = field(default_factory=dict)
    eliminatory_keywords: tuple[str, ...] = ()
    qualification_order: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def known_doc_types(self) -> frozenset[str]:
        return frozenset(self.document_types)

    @property
    def days_needed(self) -> dict[str, int]:
        return {
            name: info.days_needed
            for name, info in self.document_types.items()
            if info.days_needed is not None
        }


def _load_yaml_file(path: Path) -> dict:
    if not path.is_file():
        raise DomainConfigError(f"Fichier de configuration manquant : {path.name}")
    try:
        with path.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except (OSError, YAMLError) as exc:
        raise DomainConfigError(f"YAML invalide dans {path.name}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise DomainConfigError(f"La racine de {path.name} doit être un objet YAML")
    return data


def _load_document_types(path: Path) -> dict[str, DocumentTypeInfo]:
    data = _load_yaml_file(path)
    if "document_types" not in data:
        raise DomainConfigError(f"Clé « document_types » absente de {path.name}")
    raw = data["document_types"]
    if not isinstance(raw, dict):
        raise DomainConfigError(f"« document_types » doit être un objet dans {path.name}")
    result: dict[str, DocumentTypeInfo] = {}
    for name, info in raw.items():
        if not isinstance(name, str) or not name.strip():
            raise DomainConfigError(f"Nom de type de pièce invalide dans {path.name}")
        if not isinstance(info, dict):
            raise DomainConfigError(
                f"Type de pièce « {name} » invalide dans {path.name}"
            )
        unknown = set(info) - {"label", "days_needed"}
        if unknown:
            raise DomainConfigError(
                f"Clé(s) inconnue(s) pour « {name} » dans {path.name} : "
                f"{', '.join(sorted(str(k) for k in unknown))}"
            )
        label = info.get("label")
        if not isinstance(label, str) or not label.strip():
            raise DomainConfigError(
                f"Libellé français manquant pour « {name} » dans {path.name}"
            )
        days = info.get("days_needed")
        if days is not None:
            if isinstance(days, bool) or not isinstance(days, int) or days < 0:
                raise DomainConfigError(
                    f"« days_needed » invalide pour « {name} » dans {path.name}"
                )
        result[name.strip()] = DocumentTypeInfo(label=label.strip(), days_needed=days)
    return result


def _load_keywords(path: Path) -> tuple[str, ...]:
    data = _load_yaml_file(path)
    if "keywords" not in data:
        raise DomainConfigError(f"Clé « keywords » absente de {path.name}")
    raw = data["keywords"]
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise DomainConfigError(f"« keywords » doit être une liste dans {path.name}")
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise DomainConfigError(f"Mot-clé invalide dans {path.name}")
        cleaned = item.strip()
        if cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return tuple(result)


def _load_qualification_order(path: Path) -> dict[str, tuple[str, ...]]:
    data = _load_yaml_file(path)
    if "qualification_order" not in data:
        raise DomainConfigError(
            f"Clé « qualification_order » absente de {path.name}"
        )
    raw = data["qualification_order"]
    if not isinstance(raw, dict):
        raise DomainConfigError(
            f"« qualification_order » doit être un objet dans {path.name}"
        )
    result: dict[str, tuple[str, ...]] = {}
    for secteur, classes in raw.items():
        if not isinstance(secteur, str) or not secteur.strip():
            raise DomainConfigError(f"Secteur invalide dans {path.name}")
        if not isinstance(classes, list) or not classes:
            raise DomainConfigError(
                f"Liste de classes vide ou invalide pour « {secteur} » dans {path.name}"
            )
        cleaned: list[str] = []
        seen: set[str] = set()
        for classe in classes:
            if not isinstance(classe, str) or not classe.strip():
                raise DomainConfigError(
                    f"Classe invalide pour « {secteur} » dans {path.name}"
                )
            value = classe.strip()
            key = value.casefold()
            if key in seen:
                raise DomainConfigError(
                    f"Classe en double « {value} » pour « {secteur} » dans {path.name}"
                )
            seen.add(key)
            cleaned.append(value)
        result[secteur.strip()] = tuple(cleaned)
    return result


def load_domain_config(config_dir: str | Path | None = None) -> DomainData:
    """Load and validate ``config/*.yaml`` (document types, keywords, qualifications).

    Default directory is the repository's ``config/`` folder. Malformed or
    missing files raise :class:`DomainConfigError`; valid empty files yield an
    empty :class:`DomainData` (never guessed data).
    """
    directory = (
        Path(config_dir)
        if config_dir is not None
        else Path(__file__).parent.parent / "config"
    )
    return DomainData(
        document_types=_load_document_types(directory / "document_types.yaml"),
        eliminatory_keywords=_load_keywords(directory / "eliminatory_keywords.yaml"),
        qualification_order=_load_qualification_order(
            directory / "qualifications.yaml"
        ),
    )
