"""Security tests for app/ingestion/zip_expander.py.

Covers:
  - ZIP bomb: cumulative size limit aborts before reading large bytes
  - Path traversal: ../etc/passwd, /../etc/passwd, C:\\Windows\\System32\\cmd.exe
  - Symlink entry: rejected with reason='symlink'
  - Nested ZIP entry: rejected with reason='nested_zip', inner ZIP not opened
  - Encrypted entry: rejected with reason='encrypted_entry'
  - UUID path isolation: written filenames are hex UUIDs only, never derived
    from original entry names

Requirements: 2.1, 2.2, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 9.1
"""

import io
import re
import struct
import zipfile

import pytest

from app.config import Config
from app.ingestion.models import UnsupportedFile
from app.ingestion.zip_expander import expand_zip


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def cfg() -> Config:
    """Config with generous limits so only the specific limit under test fires."""
    return Config(MAX_ZIP_ENTRIES=1_000, MAX_UNZIPPED_MB=200.0)


@pytest.fixture()
def tight_cfg() -> Config:
    """Config with a very small uncompressed-size limit (1 byte effective)."""
    return Config(MAX_ZIP_ENTRIES=1_000, MAX_UNZIPPED_MB=0.000001)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _make_zip(members: dict[str, bytes]) -> bytes:
    """Return in-memory ZIP bytes containing the given {name: content} pairs."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, content in members.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _make_zip_with_inflated_file_size(entry_name: str, real_content: bytes, claimed_size: int) -> bytes:
    """Build a ZIP whose central-directory entry declares *claimed_size* as the
    uncompressed size but whose local file contains only *real_content*.

    This is the ZIP-bomb technique: tiny compressed payload but an enormous
    declared size in the central directory.  The expander must check
    ``info.file_size`` (from the central directory) *before* reading bytes.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        info = zipfile.ZipInfo(entry_name)
        # Write the real (small) content
        zf.writestr(info, real_content)

    data = bytearray(buf.getvalue())

    # Patch the uncompressed size in the central-directory record.
    # Central-directory signature: b'PK\x01\x02'
    # Offset within the CD fixed header to the uncompressed size:
    #   4  PK\x01\x02
    #   2  version made by
    #   2  version needed
    #   2  general purpose bit flag
    #   2  compression method
    #   2  last mod file time
    #   2  last mod file date
    #   4  CRC-32
    #   4  compressed size
    # → 24 bytes from start of signature → offset 28 is uncompressed size (4 bytes)
    CD_SIG = b"PK\x01\x02"
    cd_offset = data.find(CD_SIG)
    if cd_offset == -1:
        raise RuntimeError("Could not locate central directory")

    uncompressed_size_offset = cd_offset + 24
    struct.pack_into("<I", data, uncompressed_size_offset, claimed_size)

    # Also patch the local file header (LFH) so zipfile.ZipFile agrees on file_size.
    # LFH signature: b'PK\x03\x04'
    # Offset to uncompressed size within LFH:
    #   4  PK\x03\x04
    #   2  version needed
    #   2  general purpose bit flag
    #   2  compression method
    #   2  last mod file time
    #   2  last mod file date
    #   4  CRC-32
    #   4  compressed size
    # → 22 bytes from start of signature → offset 22 is uncompressed size (4 bytes)
    LFH_SIG = b"PK\x03\x04"
    lfh_offset = data.find(LFH_SIG)
    if lfh_offset != -1:
        struct.pack_into("<I", data, lfh_offset + 22, claimed_size)

    return bytes(data)


def _make_symlink_zip(link_name: str = "link.txt") -> bytes:
    """Return a ZIP containing one entry that declares itself a symlink via
    the Unix external attributes (S_IFLNK = 0xA000)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        info = zipfile.ZipInfo(link_name)
        # Unix mode: 0xA1FF = S_IFLNK | 0777
        info.external_attr = (0xA1FF << 16)
        info.create_system = 3  # Unix
        zf.writestr(info, b"/etc/passwd")  # symlink target stored as content
    return buf.getvalue()


def _make_nested_zip() -> bytes:
    """Return a ZIP whose sole entry is itself a ZIP file."""
    inner = _make_zip({"inner.txt": b"secret"})
    return _make_zip({"archive.zip": inner})


def _make_encrypted_zip() -> bytes:
    """Return a ZIP whose sole entry has the encryption flag (bit 0) set.

    Python's zipfile module cannot write encrypted ZIPs, so we build one
    with a valid structure but manually flip the general-purpose bit flag.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("secret.txt", b"hidden content")
    data = bytearray(buf.getvalue())

    # Patch the general-purpose bit flag in the local file header.
    # LFH layout (from start of PK\x03\x04):
    #   4  signature
    #   2  version needed to extract
    #   2  general purpose bit flag  ← offset 6
    LFH_SIG = b"PK\x03\x04"
    lfh_offset = data.find(LFH_SIG)
    assert lfh_offset != -1, "LFH not found"
    flag_offset = lfh_offset + 6
    flags = struct.unpack_from("<H", data, flag_offset)[0]
    struct.pack_into("<H", data, flag_offset, flags | 0x1)

    # Patch the same field in the central-directory header.
    # CD layout (from start of PK\x01\x02):
    #   4  signature
    #   2  version made by
    #   2  version needed
    #   2  general purpose bit flag  ← offset 8
    CD_SIG = b"PK\x01\x02"
    cd_offset = data.find(CD_SIG)
    assert cd_offset != -1, "CD not found"
    cd_flag_offset = cd_offset + 8
    cd_flags = struct.unpack_from("<H", data, cd_flag_offset)[0]
    struct.pack_into("<H", data, cd_flag_offset, cd_flags | 0x1)

    return bytes(data)


# ─────────────────────────────────────────────────────────────────────────────
# 1. ZIP bomb — size_limit
# ─────────────────────────────────────────────────────────────────────────────

class TestZipBomb:
    """Requirements: 2.1, 3.1"""

    def test_size_limit_abort_returns_unsupported(self, tight_cfg, tmp_path):
        """An entry that claims a huge uncompressed size triggers size_limit
        abort before the bytes are loaded into memory."""
        # 200 MB claimed, but only 10 real bytes stored.
        claimed_bytes = 200 * 1_048_576  # 200 MB
        data = _make_zip_with_inflated_file_size("bomb.txt", b"A" * 10, claimed_bytes)

        safe, unsupported = expand_zip(data, tight_cfg, tmp_path)

        reasons = [u.reason for u in unsupported]
        assert "size_limit" in reasons, f"Expected size_limit, got: {reasons}"

    def test_size_limit_abort_produces_no_safe_entries(self, tight_cfg, tmp_path):
        """When we abort due to size_limit, no safe entries are written."""
        claimed_bytes = 200 * 1_048_576
        data = _make_zip_with_inflated_file_size("bomb.txt", b"A" * 10, claimed_bytes)

        safe, _ = expand_zip(data, tight_cfg, tmp_path)

        assert safe == [], "No safe entries should be produced on size_limit abort"

    def test_size_limit_abort_writes_no_files(self, tight_cfg, tmp_path):
        """The tmp_dir must be empty after a size_limit abort."""
        claimed_bytes = 200 * 1_048_576
        data = _make_zip_with_inflated_file_size("bomb.txt", b"A" * 10, claimed_bytes)

        expand_zip(data, tight_cfg, tmp_path)

        written = list(tmp_path.iterdir())
        assert written == [], f"Expected no files written, found: {written}"

    def test_cumulative_size_triggers_limit(self, tmp_path):
        """Multiple normal entries that together exceed the limit abort with size_limit."""
        cfg = Config(MAX_ZIP_ENTRIES=1_000, MAX_UNZIPPED_MB=0.001)  # ~1 KB
        # Each entry is 512 bytes; three entries = 1536 bytes > 1024 bytes limit
        members = {f"file_{i}.txt": b"X" * 512 for i in range(3)}
        data = _make_zip(members)

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        reasons = [u.reason for u in unsupported]
        assert "size_limit" in reasons


# ─────────────────────────────────────────────────────────────────────────────
# 2. Path traversal
# ─────────────────────────────────────────────────────────────────────────────

class TestPathTraversal:
    """Requirements: 2.2, 3.2"""

    TRAVERSAL_NAMES = [
        "../etc/passwd",
        "/../etc/passwd",
        r"C:\Windows\System32\cmd.exe",
    ]

    @pytest.mark.parametrize("entry_name", TRAVERSAL_NAMES)
    def test_path_traversal_rejected(self, cfg, tmp_path, entry_name):
        """Every traversal variant produces UnsupportedFile(reason='path_traversal')."""
        data = _make_zip({entry_name: b"malicious content"})

        _, unsupported = expand_zip(data, cfg, tmp_path)

        reasons = [u.reason for u in unsupported]
        assert "path_traversal" in reasons, (
            f"Expected path_traversal for {entry_name!r}, got: {reasons}"
        )

    @pytest.mark.parametrize("entry_name", TRAVERSAL_NAMES)
    def test_path_traversal_original_name_recorded(self, cfg, tmp_path, entry_name):
        """The rejected entry's original name is preserved in the UnsupportedFile."""
        data = _make_zip({entry_name: b"malicious content"})

        _, unsupported = expand_zip(data, cfg, tmp_path)

        traversal_records = [u for u in unsupported if u.reason == "path_traversal"]
        assert len(traversal_records) >= 1
        assert any(u.original_name == entry_name for u in traversal_records)

    @pytest.mark.parametrize("entry_name", TRAVERSAL_NAMES)
    def test_path_traversal_no_file_written_at_target(self, cfg, tmp_path, entry_name):
        """Traversal entries must not write any file to the filesystem."""
        data = _make_zip({entry_name: b"malicious content"})

        expand_zip(data, cfg, tmp_path)

        # No files should be written anywhere in tmp_path
        written = list(tmp_path.iterdir())
        assert written == [], (
            f"File(s) written despite path traversal {entry_name!r}: {written}"
        )

    def test_path_traversal_does_not_abort_processing(self, cfg, tmp_path):
        """A traversal entry is a per-entry rejection; safe entries continue."""
        # ZIP with one traversal entry and one clean entry
        data = _make_zip({
            "../evil.txt": b"bad",
            "good.txt": b"safe content",
        })

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        traversal_reasons = [u for u in unsupported if u.reason == "path_traversal"]
        assert len(traversal_reasons) == 1
        assert len(safe) == 1
        assert safe[0][1] == "good.txt"


# ─────────────────────────────────────────────────────────────────────────────
# 3. Symlink entry
# ─────────────────────────────────────────────────────────────────────────────

class TestSymlinkEntry:
    """Requirements: 3.3"""

    def test_symlink_rejected(self, cfg, tmp_path):
        """A symlink entry produces UnsupportedFile(reason='symlink')."""
        data = _make_symlink_zip("link.txt")

        _, unsupported = expand_zip(data, cfg, tmp_path)

        reasons = [u.reason for u in unsupported]
        assert "symlink" in reasons, f"Expected symlink rejection, got: {reasons}"

    def test_symlink_no_file_written(self, cfg, tmp_path):
        """The symlink entry must not create any file on disk."""
        data = _make_symlink_zip("link.txt")

        expand_zip(data, cfg, tmp_path)

        written = list(tmp_path.iterdir())
        assert written == [], f"File written for symlink entry: {written}"

    def test_symlink_original_name_recorded(self, cfg, tmp_path):
        """The symlink entry's name is preserved in the UnsupportedFile."""
        data = _make_symlink_zip("my_link.txt")

        _, unsupported = expand_zip(data, cfg, tmp_path)

        symlink_records = [u for u in unsupported if u.reason == "symlink"]
        assert len(symlink_records) == 1
        assert symlink_records[0].original_name == "my_link.txt"

    def test_symlink_does_not_abort_processing(self, cfg, tmp_path):
        """Symlink rejection is per-entry; a safe sibling entry still appears."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            # Safe entry first
            zf.writestr("safe.txt", b"hello")
            # Symlink entry
            info = zipfile.ZipInfo("bad_link.txt")
            info.external_attr = (0xA1FF << 16)
            info.create_system = 3
            zf.writestr(info, b"/etc/passwd")
        data = buf.getvalue()

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        symlink_records = [u for u in unsupported if u.reason == "symlink"]
        assert len(symlink_records) == 1
        assert len(safe) == 1
        assert safe[0][1] == "safe.txt"


# ─────────────────────────────────────────────────────────────────────────────
# 4. Nested ZIP entry
# ─────────────────────────────────────────────────────────────────────────────

class TestNestedZipEntry:
    """Requirements: 3.4"""

    def test_nested_zip_rejected(self, cfg, tmp_path):
        """A ZIP entry that is itself a ZIP produces UnsupportedFile(reason='nested_zip')."""
        data = _make_nested_zip()

        _, unsupported = expand_zip(data, cfg, tmp_path)

        reasons = [u.reason for u in unsupported]
        assert "nested_zip" in reasons, f"Expected nested_zip, got: {reasons}"

    def test_nested_zip_not_opened(self, cfg, tmp_path):
        """The inner ZIP is not extracted: no files from the inner archive on disk."""
        inner = _make_zip({"inner_secret.txt": b"secret data"})
        outer = _make_zip({"archive.zip": inner})

        safe, unsupported = expand_zip(outer, cfg, tmp_path)

        # The inner ZIP must not be expanded
        assert safe == [], "Inner ZIP entries must not appear in safe output"
        # No file called inner_secret.txt anywhere
        all_files = list(tmp_path.iterdir())
        assert all_files == [], f"Files written from nested ZIP: {all_files}"

    def test_nested_zip_original_name_recorded(self, cfg, tmp_path):
        """The nested ZIP entry's name is preserved in the UnsupportedFile."""
        inner = _make_zip({"x.txt": b"x"})
        outer = _make_zip({"nested.zip": inner})

        _, unsupported = expand_zip(outer, cfg, tmp_path)

        nested_records = [u for u in unsupported if u.reason == "nested_zip"]
        assert len(nested_records) == 1
        assert nested_records[0].original_name == "nested.zip"

    def test_nested_zip_does_not_abort_processing(self, cfg, tmp_path):
        """A nested ZIP is a per-entry rejection; safe siblings still appear."""
        inner = _make_zip({"x.txt": b"x"})
        data = _make_zip({
            "archive.zip": inner,
            "readme.txt": b"safe content",
        })

        safe, unsupported = expand_zip(data, cfg, tmp_path)

        nested_records = [u for u in unsupported if u.reason == "nested_zip"]
        assert len(nested_records) == 1
        assert len(safe) == 1
        assert safe[0][1] == "readme.txt"


# ─────────────────────────────────────────────────────────────────────────────
# 5. Encrypted entry
# ─────────────────────────────────────────────────────────────────────────────

class TestEncryptedEntry:
    """Requirements: 3.5"""

    def test_encrypted_entry_rejected(self, cfg, tmp_path):
        """An entry with the encryption flag set produces UnsupportedFile(reason='encrypted_entry')."""
        data = _make_encrypted_zip()

        _, unsupported = expand_zip(data, cfg, tmp_path)

        reasons = [u.reason for u in unsupported]
        assert "encrypted_entry" in reasons, f"Expected encrypted_entry, got: {reasons}"

    def test_encrypted_entry_no_file_written(self, cfg, tmp_path):
        """Encrypted entries must not write any file to disk."""
        data = _make_encrypted_zip()

        expand_zip(data, cfg, tmp_path)

        written = list(tmp_path.iterdir())
        assert written == [], f"File written for encrypted entry: {written}"

    def test_encrypted_entry_does_not_abort_processing(self, cfg, tmp_path):
        """Encrypted entry rejection is per-entry; a safe sibling still appears."""
        # Build a ZIP with one encrypted entry and one plain entry.
        # We produce the encrypted entry's bytes manually and merge them.
        # Strategy: build two separate ZIPs, extract their raw bytes, and
        # merge local file headers + central directory records.
        # Simpler: just build the encrypted ZIP with a single entry and
        # test that a fresh call with two entries where the second is clean works.

        # Build a ZIP with two entries, then patch only the first entry's flag.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
            zf.writestr("secret.txt", b"encrypted content")
            zf.writestr("open.txt", b"plain content")
        raw = bytearray(buf.getvalue())

        # Find and patch the first LFH general-purpose bit flag
        LFH_SIG = b"PK\x03\x04"
        first_lfh = raw.find(LFH_SIG)
        assert first_lfh != -1
        flag_offset = first_lfh + 6
        flags = struct.unpack_from("<H", raw, flag_offset)[0]
        struct.pack_into("<H", raw, flag_offset, flags | 0x1)

        # Patch the first central directory record's flag too
        CD_SIG = b"PK\x01\x02"
        first_cd = raw.find(CD_SIG)
        assert first_cd != -1
        cd_flag_offset = first_cd + 8
        cd_flags = struct.unpack_from("<H", raw, cd_flag_offset)[0]
        struct.pack_into("<H", raw, cd_flag_offset, cd_flags | 0x1)

        data = bytes(raw)
        safe, unsupported = expand_zip(data, cfg, tmp_path)

        encrypted_records = [u for u in unsupported if u.reason == "encrypted_entry"]
        assert len(encrypted_records) >= 1

        # The plain entry should still be in safe (or at least processing continued)
        safe_names = [s[1] for s in safe]
        assert "open.txt" in safe_names, (
            f"Expected 'open.txt' in safe entries, got: {safe_names}"
        )


# ─────────────────────────────────────────────────────────────────────────────
# 6. UUID path isolation
# ─────────────────────────────────────────────────────────────────────────────

UUID_HEX_RE = re.compile(r"^[0-9a-f]{32}$")


class TestUUIDPathIsolation:
    """Requirements: 3.6, 9.1"""

    @pytest.mark.parametrize("entry_name", [
        "document.pdf",
        "my report.docx",
        "../../evil.txt",   # traversal — will be rejected, not written
        "invoices/jan.pdf",
        "重要文件.txt",        # Unicode name
        "file with spaces and $pecial ch@rs!.txt",
    ])
    def test_written_filenames_are_uuid_hex(self, cfg, tmp_path, entry_name):
        """Every file written to tmp_dir has a 32-char lowercase hex name (UUID hex).

        Traversal entries are not written at all — that's correct behaviour too.
        """
        data = _make_zip({entry_name: b"content"})
        safe, _ = expand_zip(data, cfg, tmp_path)

        for path, original_name, _ in safe:
            assert UUID_HEX_RE.match(path.name), (
                f"Written filename {path.name!r} is not a UUID hex for entry {original_name!r}"
            )

    def test_written_path_does_not_contain_original_name(self, cfg, tmp_path):
        """The generated file path must not contain any substring from the original
        entry name (guards against filename injection via UUIDs)."""
        entry_name = "sensitive_document_v2.pdf"
        data = _make_zip({entry_name: b"content"})

        safe, _ = expand_zip(data, cfg, tmp_path)

        assert len(safe) == 1
        generated_path, original_name, _ = safe[0]

        # The stem of the original name must not appear in the generated path
        for part in ["sensitive_document_v2", "sensitive", "document", "v2", ".pdf"]:
            assert part not in str(generated_path), (
                f"Original name part {part!r} found in generated path {generated_path}"
            )

    def test_multiple_entries_all_get_unique_uuid_names(self, cfg, tmp_path):
        """Each safe entry receives a distinct UUID hex filename."""
        members = {f"file_{i}.txt": f"content {i}".encode() for i in range(10)}
        data = _make_zip(members)

        safe, _ = expand_zip(data, cfg, tmp_path)

        assert len(safe) == 10
        names = [s[0].name for s in safe]
        # All names are unique
        assert len(set(names)) == len(names), "Duplicate UUID filenames detected"
        # All names are UUID hex
        for name in names:
            assert UUID_HEX_RE.match(name), f"Non-UUID filename: {name!r}"

    def test_uuid_files_exist_on_disk(self, cfg, tmp_path):
        """Files reported in safe_entries must actually exist at the given path."""
        data = _make_zip({"hello.txt": b"hello world"})

        safe, _ = expand_zip(data, cfg, tmp_path)

        assert len(safe) == 1
        path, _, raw = safe[0]
        assert path.exists(), f"Expected file at {path} but it does not exist"
        assert path.read_bytes() == raw

    def test_original_name_preserved_in_tuple(self, cfg, tmp_path):
        """The original entry name is preserved in position [1] of the safe tuple,
        but is NEVER used in the path (position [0])."""
        entry_name = "my_invoice_2024.txt"
        data = _make_zip({entry_name: b"invoice data"})

        safe, _ = expand_zip(data, cfg, tmp_path)

        assert len(safe) == 1
        path, original_name, _ = safe[0]
        assert original_name == entry_name
        assert entry_name not in str(path), (
            f"Original name leaked into path: {path}"
        )
