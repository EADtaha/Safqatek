"""Safe entry-by-entry ZIP expansion for the dossier-intake-module.

Security guarantees:
- Never calls ``extractall()``; each entry is read individually after all
  safety checks pass.
- Accumulates uncompressed sizes *before* reading entry bytes; aborts the
  entire archive when the cumulative total would exceed
  ``config.MAX_UNZIPPED_MB * 1_048_576``.
- Aborts the entire archive when the entry count exceeds
  ``config.MAX_ZIP_ENTRIES``.
- Rejects path-traversal entries (``..`` components, absolute paths, Windows
  drive specifiers) per entry without aborting the archive.
- Rejects symlink entries, encrypted entries, and nested ZIP entries per
  entry without aborting the archive.
- All safe entries are written under ``tmp_dir`` using ``uuid4().hex``
  filenames only; the original entry name is stored for display but never
  used in any path operation.
"""

import stat
import zipfile
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from uuid import uuid4

from app.ingestion.models import UnsupportedFile

if TYPE_CHECKING:
    from app.config import Config


def expand_zip(
    data: bytes,
    config: "Config",
    tmp_dir: Path,
) -> tuple[list[tuple[Path, str, bytes]], list[UnsupportedFile]]:
    """Expand a ZIP archive safely, entry by entry.

    Parameters
    ----------
    data:
        Raw bytes of the ZIP file.
    config:
        Application configuration supplying ``MAX_ZIP_ENTRIES`` and
        ``MAX_UNZIPPED_MB``.
    tmp_dir:
        Directory in which safe entries are written under UUID hex filenames.

    Returns
    -------
    A 2-tuple ``(safe_entries, unsupported)`` where:

    - ``safe_entries`` is a list of ``(generated_path, original_name, raw_bytes)``
      tuples for every entry that passed all safety checks.
    - ``unsupported`` is a list of ``UnsupportedFile`` records for every
      rejected or aborted entry.  Per-entry rejections (symlink,
      path_traversal, encrypted_entry, nested_zip) accumulate here while
      processing continues.  Abort conditions (size_limit,
      entry_count_limit) add one record here and cause the function to
      return early with whatever has been accumulated so far.
    """
    # Deferred import to avoid a circular dependency at module load time.
    # ``detect_format`` imports nothing from ``zip_expander``.
    from app.ingestion.detect import detect_format  # noqa: PLC0415

    safe_entries: list[tuple[Path, str, bytes]] = []
    unsupported: list[UnsupportedFile] = []

    try:
        zf = zipfile.ZipFile(BytesIO(data), "r")
    except (zipfile.BadZipFile, Exception) as exc:
        # Corrupt or truncated archive — surface as a single unsupported record
        # and return an empty safe-entry list.
        unsupported.append(
            UnsupportedFile(
                original_name="<archive>",
                detected_type="zip",
                reason="unsupported_type",  # type: ignore[arg-type]
            )
        )
        return safe_entries, unsupported

    entry_count: int = 0
    cumulative_uncompressed: int = 0

    with zf:
        for info in zf.infolist():
            # ── Junk entries (silently skipped before counting) ───────────────
            # Directory entries, macOS metadata, and Office temp files are
            # excluded from the entry count so they don't consume the budget.
            if _is_junk_entry(info.filename):
                continue

            entry_count += 1

            # ── Entry count limit (abort) ─────────────────────────────────────
            if entry_count > config.MAX_ZIP_ENTRIES:
                unsupported.append(
                    UnsupportedFile(
                        original_name=info.filename,
                        detected_type="zip",
                        reason="entry_count_limit",
                    )
                )
                return safe_entries, unsupported

            # ── Symlink (per-entry rejection) ─────────────────────────────────
            # ``ZipInfo.is_symlink()`` was added in Python 3.12 but may not be
            # present in all environments.  We fall back to inspecting the
            # Unix external attributes directly (upper 16 bits of
            # ``external_attr`` hold the Unix file mode; S_IFLNK = 0xA000).
            if _is_symlink(info):
                unsupported.append(
                    UnsupportedFile(
                        original_name=info.filename,
                        detected_type=None,
                        reason="symlink",
                    )
                )
                continue

            # ── Path traversal (per-entry rejection) ──────────────────────────
            name = info.filename
            if _is_path_traversal(name):
                unsupported.append(
                    UnsupportedFile(
                        original_name=name,
                        detected_type=None,
                        reason="path_traversal",
                    )
                )
                continue

            # ── Encrypted entry (per-entry rejection) ─────────────────────────
            if info.flag_bits & 0x1:
                unsupported.append(
                    UnsupportedFile(
                        original_name=name,
                        detected_type=None,
                        reason="encrypted_entry",
                    )
                )
                continue

            # ── Cumulative uncompressed size limit (abort) ────────────────────
            # Size is accumulated *before* the actual read so we never load
            # bytes we wouldn't be allowed to.
            cumulative_uncompressed += info.file_size
            if cumulative_uncompressed > config.MAX_UNZIPPED_MB * 1_048_576:
                unsupported.append(
                    UnsupportedFile(
                        original_name=name,
                        detected_type="zip",
                        reason="size_limit",
                    )
                )
                return safe_entries, unsupported

            # ── Read entry bytes ──────────────────────────────────────────────
            raw: bytes = zf.read(info)

            # ── Detect inner format (used for nested-ZIP check and extension) ─
            inner_fmt = detect_format(raw, config)

            # ── Nested ZIP (per-entry rejection) ──────────────────────────────
            # xlsx is a ZIP-family format that is out of scope; treat it as
            # unsupported (not nested_zip) with a descriptive label.
            if inner_fmt == "xlsx":
                unsupported.append(
                    UnsupportedFile(
                        original_name=name,
                        detected_type="xlsx",
                        reason="unsupported_type",
                    )
                )
                continue

            if inner_fmt == "zip":
                unsupported.append(
                    UnsupportedFile(
                        original_name=name,
                        detected_type="zip",
                        reason="nested_zip",
                    )
                )
                continue

            # ── Write safe entry under a UUID hex filename ────────────────────
            # Keep a file extension that reflects the actual format so that
            # downstream tools (LibreOffice headless) can detect the type
            # without relying on the original entry name.
            if inner_fmt == "docx":
                ext = ".docx"
            elif inner_fmt == "pdf":
                ext = ".pdf"
            else:
                ext = ""   # unknown — intake will mark as unsupported_type
            generated_path = tmp_dir / (uuid4().hex + ext)
            generated_path.write_bytes(raw)
            safe_entries.append((generated_path, name, raw))

    return safe_entries, unsupported


# ─────────────────────────────────────────────────────────────────────────────
# Path-safety helpers
# ─────────────────────────────────────────────────────────────────────────────

def _is_symlink(info: zipfile.ZipInfo) -> bool:
    """Return True when *info* represents a symbolic link.

    ``ZipInfo.is_symlink()`` was introduced in Python 3.12.  For earlier
    versions we inspect the Unix external attributes directly:
    the upper 16 bits of ``external_attr`` hold the Unix mode and
    ``S_IFLNK`` (``0xA000``) in bits 12-15 indicates a symlink.
    ``create_system == 3`` identifies a Unix-originating archive.
    """
    # Prefer the stdlib method when available (Python 3.12+).
    is_symlink_method = getattr(info, "is_symlink", None)
    if is_symlink_method is not None:
        return bool(is_symlink_method())

    # Fallback: check Unix external attributes.
    if info.create_system == 3:  # 3 == Unix
        unix_mode = info.external_attr >> 16
        if unix_mode and (unix_mode & 0xF000) == stat.S_IFLNK:
            return True
    return False


def _is_junk_entry(name: str) -> bool:
    """Return True for directory entries and known junk files that should be
    silently skipped: directories, macOS .DS_Store / __MACOSX/, and Office
    temporary files (names starting with ``~$``).
    """
    # Directory entries end with '/' in the ZIP spec.
    if name.endswith("/"):
        return True

    # Basename checks (use the last component of the path).
    basename = name.rsplit("/", 1)[-1]

    # Office temporary / lock files.
    if basename.startswith("~$"):
        return True

    # macOS finder metadata.
    if basename == ".DS_Store":
        return True

    # macOS resource-fork directory (any entry whose path starts with __MACOSX/).
    if name.startswith("__MACOSX/"):
        return True

    return False


def _has_drive_specifier(name: str) -> bool:
    """Return True when *name* contains a Windows drive specifier (e.g. ``C:``)."""
    # A drive specifier is a single ASCII letter followed by a colon,
    # optionally preceded by directory separators.  We normalise path
    # separators to forward slashes before checking.
    normalised = name.replace("\\", "/")
    for part in normalised.split("/"):
        # Match <letter>: at the start of any path component.
        if len(part) >= 2 and part[0].isalpha() and part[1] == ":":
            return True
    return False


def _is_path_traversal(name: str) -> bool:
    """Return True when *name* would escape the extraction root.

    Checks for three distinct conditions:

    1. ``..`` appears as a path component in the POSIX interpretation of the
       name (catches ``../etc/passwd``, ``foo/../../../etc/passwd``, etc.).
    2. The POSIX path is absolute (starts with ``/``).
    3. The name contains a Windows drive specifier (``C:\\...`` or ``C:/...``).
    """
    posix_path = PurePosixPath(name)

    # Condition 1: traversal component
    if ".." in posix_path.parts:
        return True

    # Condition 2: absolute path
    if posix_path.is_absolute():
        return True

    # Condition 3: Windows drive specifier
    if _has_drive_specifier(name):
        return True

    return False
