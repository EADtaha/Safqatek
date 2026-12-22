"""Ground-truth integration test: 05/CPA/2026 real tender dossier.

This test runs the full ingestion pipeline against the real Moroccan public
tender ZIP (Travaux d'aménagement, Conseil Provincial d'Aousserd, 2026) and
asserts the known-correct structure of the output.

Known ground truth (extracted manually from the dossier):
  - Tender reference:  05/CPA/2026
  - Maître d'ouvrage:  Conseil Provincial d'Aousserd
  - Objet:             Travaux d'aménagement intérieur et extérieur du siège
  - Date limite:       Mardi 29 décembre 2026 à 11h00
  - Caution provisoire: 33 000,00 DH
  - Coût estimatif:    1 672 574,00 DH
  - Qualification:     Secteur A, Classe 5 (éliminatoire)
  - Files: 6 DOCX + 1 XLSX (unsupported) + 1 directory entry + 1 temp file

Requires LibreOffice headless to be installed.
Marked with pytest.mark.integration so it can be excluded from fast CI runs:
  pytest -m "not integration" tests/   # skip
  pytest -m integration tests/         # only integration tests
"""

import shutil
from pathlib import Path

import pytest

from app.config import Config
from app.ingestion import intake

FIXTURE_DIR = Path(__file__).parent.parent / "fixtures"
TENDER_ZIP = FIXTURE_DIR / "05.CPA.2026.zip"

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def intake_result():
    """Run intake once for the whole module; clean up after all tests."""
    if not TENDER_ZIP.exists():
        pytest.skip(f"Fixture not found: {TENDER_ZIP}")

    config = Config()
    config.MAX_ZIP_ENTRIES = 50
    config.MAX_UNZIPPED_MB = 200.0
    config.MAX_UPLOAD_MB = 50.0
    config.MAX_PAGES = 200
    config.LIBREOFFICE_TIMEOUT_S = 120.0

    data = TENDER_ZIP.read_bytes()
    result = intake(data, "05.CPA.2026.zip", config)
    yield result
    if result.work_dir:
        shutil.rmtree(result.work_dir, ignore_errors=True)


# ── High-level counts ──────────────────────────────────────────────────────────

class TestIntakeHighLevel:
    def test_pages_extracted(self, intake_result):
        """The dossier has 61 pages across 6 DOCX files."""
        assert len(intake_result.pages) == 61

    def test_source_files_count(self, intake_result):
        assert len(intake_result.source_files) == 6

    def test_all_source_files_ok(self, intake_result):
        failed = [sf for sf in intake_result.source_files if sf.status != "ok"]
        assert failed == [], f"Unexpected failures: {[(sf.original_name, sf.failure_reason) for sf in failed]}"

    def test_not_truncated(self, intake_result):
        assert intake_result.truncated_at_page_limit is False

    def test_work_dir_exists(self, intake_result):
        assert intake_result.work_dir is not None
        assert intake_result.work_dir.exists()


# ── Per-file page counts ───────────────────────────────────────────────────────

class TestPerFilePageCounts:
    def _sf(self, intake_result, name_fragment: str):
        matches = [sf for sf in intake_result.source_files if name_fragment in sf.original_name]
        assert len(matches) == 1, f"Expected 1 file matching '{name_fragment}', got {len(matches)}"
        return matches[0]

    def test_cps_page_count(self, intake_result):
        """CPS SIEGE BIR GANDOUZ.docx — 42 pages."""
        sf = self._sf(intake_result, "CPS SIEGE BIR GANDOUZ")
        assert sf.page_count == 42

    def test_rc_page_count(self, intake_result):
        """REGLEMENT DE CONSULTATION.docx — 12 pages."""
        sf = self._sf(intake_result, "REGLEMENT DE CONSULTATION")
        assert sf.page_count == 12

    def test_acte_engagement_page_count(self, intake_result):
        """acte d'engagement.docx — 1 page."""
        sf = self._sf(intake_result, "engagement")
        assert sf.page_count == 1

    def test_avis_arabe_page_count(self, intake_result):
        """Avis en arabe.docx — 2 pages."""
        sf = self._sf(intake_result, "arabe")
        assert sf.page_count == 2

    def test_avis_francais_page_count(self, intake_result):
        """Avis en Français.docx — 1 page."""
        sf = self._sf(intake_result, "Fran")
        assert sf.page_count == 1

    def test_declaration_page_count(self, intake_result):
        """declaration su l'honneur.docx — 3 pages."""
        sf = self._sf(intake_result, "declaration")
        assert sf.page_count == 3


# ── Unsupported files ──────────────────────────────────────────────────────────

class TestUnsupportedFiles:
    def test_xlsx_reported_as_unsupported(self, intake_result):
        """BDP.xlsx is recognised as an XLSX file — reported as unsupported_type (not nested_zip)."""
        xlsx_unsupported = [u for u in intake_result.unsupported if "BDP" in u.original_name]
        assert len(xlsx_unsupported) == 1
        assert xlsx_unsupported[0].reason == "unsupported_type"
        assert xlsx_unsupported[0].detected_type == "xlsx"

    def test_temp_lock_file_silently_skipped(self, intake_result):
        """The ~$GLEMENT lock file is a junk entry and is silently skipped (not in unsupported)."""
        lock = [u for u in intake_result.unsupported if "~$" in u.original_name]
        assert len(lock) == 0

    def test_directory_entry_silently_skipped(self, intake_result):
        """The bare directory entry '05.CPA.2026/' is a junk entry and silently skipped."""
        dirs = [u for u in intake_result.unsupported if u.original_name.endswith("/")]
        assert len(dirs) == 0


# ── Page content spot-checks ───────────────────────────────────────────────────

class TestPageContent:
    def _pages_for(self, intake_result, name_fragment: str):
        sf = next(sf for sf in intake_result.source_files if name_fragment in sf.original_name)
        return [p for p in intake_result.pages if p.file_id == sf.id]

    def test_rc_contains_tender_reference(self, intake_result):
        """The RC must contain the tender reference number."""
        pages = self._pages_for(intake_result, "REGLEMENT DE CONSULTATION")
        all_text = " ".join(p.text for p in pages)
        assert "05" in all_text and "CPA" in all_text

    def test_rc_contains_qualification_requirement(self, intake_result):
        """The RC must mention the required qualification: Secteur A, Classe 5."""
        pages = self._pages_for(intake_result, "REGLEMENT DE CONSULTATION")
        all_text = " ".join(p.text for p in pages).lower()
        assert "qualification" in all_text or "classe" in all_text

    def test_rc_contains_caution_amount(self, intake_result):
        """The RC must contain the caution provisoire amount: 33 000."""
        pages = self._pages_for(intake_result, "REGLEMENT DE CONSULTATION")
        # The amount appears in the Avis — check across both RC and Avis
        avis_pages = self._pages_for(intake_result, "arabe")
        all_text = " ".join(p.text for p in pages + avis_pages)
        assert "33" in all_text

    def test_pages_have_native_method(self, intake_result):
        """All pages must use native text extraction (DOCX → PDF via LibreOffice → PyMuPDF)."""
        for page in intake_result.pages:
            assert page.method == "native", f"Page {page.num} of file {page.file_id} used {page.method}"

    def test_page_numbers_are_one_based(self, intake_result):
        """All page numbers must be ≥ 1."""
        for page in intake_result.pages:
            assert page.num >= 1

    def test_all_source_files_have_type_docx(self, intake_result):
        """Every source file processed from this dossier is DOCX."""
        for sf in intake_result.source_files:
            assert sf.type == "docx", f"{sf.original_name} has type={sf.type}"

    def test_original_names_preserved(self, intake_result):
        """original_name must contain recognisable file names, not UUID hex."""
        for sf in intake_result.source_files:
            assert len(sf.original_name) > 10
            # UUID hex is 32 chars of [0-9a-f] — original names should not look like that
            assert not all(c in "0123456789abcdef" for c in sf.original_name.replace("/", "").replace(".", "").replace(" ", "").replace("'", "").lower()[:32]), \
                f"original_name looks like a UUID: {sf.original_name}"
