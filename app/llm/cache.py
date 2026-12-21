"""Disk-backed LLM response cache.

Cache key   → SHA-256 hex digest of (window_text + prompt_version + schema_version + model).
Cache file  → ``{CACHE_DIR}/{key}.json``
Write path  → atomic: write to ``.tmp`` then rename.

A corrupt or unreadable cache file is treated as a miss and deleted so it
does not permanently block a key.  The cache directory is created on first use.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


class DiskCache:
    """Simple file-system cache for raw LLM JSON responses."""

    def __init__(self, cache_dir: str | Path) -> None:
        self._dir = Path(cache_dir)

    # ── Public API ─────────────────────────────────────────────────────────────

    def get(self, key: str) -> str | None:
        """Return the cached string for *key*, or ``None`` on miss/corrupt."""
        path = self._path(key)
        if not path.exists():
            return None
        try:
            text = path.read_text(encoding="utf-8")
            json.loads(text)   # Validate JSON; treat invalid as miss
            return text
        except Exception:
            logger.warning("Cache entry corrupt for key %s — deleting", key)
            path.unlink(missing_ok=True)
            return None

    def put(self, key: str, value: str) -> None:
        """Write *value* to the cache under *key* atomically."""
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(value, encoding="utf-8")
            tmp.rename(path)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

    # ── Internals ─────────────────────────────────────────────────────────────

    def _path(self, key: str) -> Path:
        return self._dir / f"{key}.json"
