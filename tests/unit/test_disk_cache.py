"""Unit tests for app.llm.cache.DiskCache."""

from __future__ import annotations

import json

import pytest

from app.llm.cache import DiskCache


# ── Miss ──────────────────────────────────────────────────────────────────────

def test_miss_on_nonexistent_key(tmp_path):
    cache = DiskCache(tmp_path / "cache")
    assert cache.get("nonexistent") is None


def test_miss_does_not_create_directory(tmp_path):
    cache_dir = tmp_path / "cache"
    cache = DiskCache(cache_dir)
    cache.get("key")
    assert not cache_dir.exists()


# ── Hit ───────────────────────────────────────────────────────────────────────

def test_put_then_get_returns_value(tmp_path):
    cache = DiskCache(tmp_path / "cache")
    value = '{"requirements": []}'
    cache.put("key1", value)
    assert cache.get("key1") == value


def test_get_after_put_round_trips_json(tmp_path):
    cache = DiskCache(tmp_path / "cache")
    original = json.dumps({"tender": {"reference": "REF-001"}, "requirements": []})
    cache.put("key2", original)
    result = cache.get("key2")
    assert json.loads(result) == json.loads(original)


def test_different_keys_are_independent(tmp_path):
    cache = DiskCache(tmp_path / "cache")
    cache.put("a", '{"v": 1}')
    cache.put("b", '{"v": 2}')
    assert json.loads(cache.get("a"))["v"] == 1
    assert json.loads(cache.get("b"))["v"] == 2


# ── Corrupt cache ─────────────────────────────────────────────────────────────

def test_corrupt_json_returns_none(tmp_path):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    cache = DiskCache(cache_dir)
    # Write invalid JSON directly
    (cache_dir / "badkey.json").write_text("not json at all", encoding="utf-8")
    assert cache.get("badkey") is None


def test_corrupt_file_is_deleted(tmp_path):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    cache = DiskCache(cache_dir)
    corrupt_file = cache_dir / "badkey.json"
    corrupt_file.write_text("{broken", encoding="utf-8")
    cache.get("badkey")
    assert not corrupt_file.exists()


# ── Atomic write ──────────────────────────────────────────────────────────────

def test_no_tmp_file_left_after_put(tmp_path):
    cache = DiskCache(tmp_path / "cache")
    cache.put("mykey", '{"x": 1}')
    tmp_files = list((tmp_path / "cache").glob("*.tmp"))
    assert tmp_files == []


def test_put_creates_cache_directory(tmp_path):
    cache_dir = tmp_path / "deep" / "nested" / "cache"
    cache = DiskCache(cache_dir)
    cache.put("k", '{"v": 0}')
    assert cache_dir.exists()


# ── Overwrite ─────────────────────────────────────────────────────────────────

def test_put_overwrites_existing_value(tmp_path):
    cache = DiskCache(tmp_path / "cache")
    cache.put("key", '{"v": 1}')
    cache.put("key", '{"v": 2}')
    assert json.loads(cache.get("key"))["v"] == 2
