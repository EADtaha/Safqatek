"""Unit tests for app.extraction.windower.build_windows."""

from __future__ import annotations

import pytest

from app.config import Config
from app.extraction.windower import build_windows
from app.ingestion.models import Page


# ── Helpers ────────────────────────────────────────────────────────────────────

def make_pages(count: int, file_id: str = "file-a", start_num: int = 1) -> list[Page]:
    """Create *count* synthetic pages for *file_id*."""
    return [
        Page(file_id=file_id, num=start_num + i, method="native", text=f"Text page {start_num + i}")
        for i in range(count)
    ]


def cfg(window_pages: int = 5, overlap: int = 1) -> Config:
    c = Config()
    c.WINDOW_PAGES = window_pages
    c.WINDOW_OVERLAP = overlap
    return c


# ── Basic counts ──────────────────────────────────────────────────────────────

def test_empty_pages_returns_empty():
    assert build_windows([], cfg()) == []


def test_single_page_produces_one_window():
    pages = make_pages(1)
    windows = build_windows(pages, cfg())
    assert len(windows) == 1
    assert windows[0].page_start == 1
    assert windows[0].page_end == 1


def test_pages_less_than_window_size_gives_one_window():
    """3 pages with window=5 → one window containing all 3 pages."""
    pages = make_pages(3)
    windows = build_windows(pages, cfg(window_pages=5, overlap=1))
    assert len(windows) == 1
    assert len(windows[0].pages) == 3


def test_exact_window_size_gives_one_window():
    pages = make_pages(5)
    windows = build_windows(pages, cfg(window_pages=5, overlap=1))
    assert len(windows) == 1
    assert len(windows[0].pages) == 5


def test_window_count_step_4():
    """10 pages, window=5, overlap=1 → step=4 → windows starting at 1, 5, 9 → 3 windows."""
    pages = make_pages(10)
    windows = build_windows(pages, cfg(window_pages=5, overlap=1))
    assert len(windows) == 3


def test_window_count_step_3():
    """10 pages, window=4, overlap=1 → step=3 → windows starting at index 0,3,6 → pages 1-4, 4-7, 7-10 → 3 windows."""
    pages = make_pages(10)
    windows = build_windows(pages, cfg(window_pages=4, overlap=1))
    assert len(windows) == 3


def test_window_count_no_overlap():
    """10 pages, window=5, overlap=0 → step=5 → 2 windows."""
    pages = make_pages(10)
    windows = build_windows(pages, cfg(window_pages=5, overlap=0))
    assert len(windows) == 2


# ── Page numbers ──────────────────────────────────────────────────────────────

def test_page_start_end_first_window():
    pages = make_pages(10)
    windows = build_windows(pages, cfg(window_pages=5, overlap=1))
    assert windows[0].page_start == 1
    assert windows[0].page_end == 5


def test_page_start_end_second_window():
    """Step=4, so second window starts at page 5."""
    pages = make_pages(10)
    windows = build_windows(pages, cfg(window_pages=5, overlap=1))
    assert windows[1].page_start == 5
    assert windows[1].page_end == 9


def test_last_window_partial():
    """11 pages, window=5, overlap=1 → step=4 → last window is pages 9-11 (3 pages)."""
    pages = make_pages(11)
    windows = build_windows(pages, cfg(window_pages=5, overlap=1))
    last = windows[-1]
    assert len(last.pages) == 3
    assert last.page_start == 9
    assert last.page_end == 11


# ── Overlap ───────────────────────────────────────────────────────────────────

def test_overlap_pages_appear_in_both_windows():
    """With overlap=1, the last page of window N equals the first page of window N+1."""
    pages = make_pages(10)
    windows = build_windows(pages, cfg(window_pages=5, overlap=1))
    for i in range(len(windows) - 1):
        assert windows[i].pages[-1].num == windows[i + 1].pages[0].num


def test_overlap_2_repeats_two_pages():
    """With overlap=2, last 2 pages of window N appear as first 2 pages of window N+1."""
    pages = make_pages(12)
    windows = build_windows(pages, cfg(window_pages=5, overlap=2))
    for i in range(len(windows) - 1):
        assert windows[i].pages[-2].num == windows[i + 1].pages[0].num
        assert windows[i].pages[-1].num == windows[i + 1].pages[1].num


# ── File isolation ────────────────────────────────────────────────────────────

def test_windows_never_span_two_files():
    """Pages from file-a and file-b must never appear in the same window."""
    pages_a = make_pages(3, file_id="file-a", start_num=1)
    pages_b = make_pages(3, file_id="file-b", start_num=4)
    windows = build_windows(pages_a + pages_b, cfg(window_pages=5, overlap=1))
    for w in windows:
        file_ids = {p.file_id for p in w.pages}
        assert len(file_ids) == 1, f"Window spans multiple files: {file_ids}"


def test_two_files_each_get_own_windows():
    pages_a = make_pages(6, file_id="file-a", start_num=1)
    pages_b = make_pages(6, file_id="file-b", start_num=1)
    windows = build_windows(pages_a + pages_b, cfg(window_pages=5, overlap=1))
    file_ids_seen = [w.file_id for w in windows]
    # Both files should appear
    assert "file-a" in file_ids_seen
    assert "file-b" in file_ids_seen


def test_single_page_file_gets_one_window():
    pages_a = make_pages(1, file_id="file-a")
    pages_b = make_pages(8, file_id="file-b", start_num=2)
    windows = build_windows(pages_a + pages_b, cfg(window_pages=5, overlap=1))
    file_a_windows = [w for w in windows if w.file_id == "file-a"]
    assert len(file_a_windows) == 1
    assert len(file_a_windows[0].pages) == 1


# ── Window text ───────────────────────────────────────────────────────────────

def test_window_text_contains_page_markers():
    pages = make_pages(2)
    windows = build_windows(pages, cfg(window_pages=5, overlap=1))
    text = windows[0].text
    assert "--- Page 1 ---" in text
    assert "--- Page 2 ---" in text


def test_window_text_contains_page_content():
    pages = make_pages(2)
    windows = build_windows(pages, cfg(window_pages=5, overlap=1))
    text = windows[0].text
    assert "Text page 1" in text
    assert "Text page 2" in text


# ── file_id assignment ────────────────────────────────────────────────────────

def test_window_file_id_matches_pages():
    pages = make_pages(10, file_id="xyz")
    windows = build_windows(pages, cfg())
    for w in windows:
        assert w.file_id == "xyz"
