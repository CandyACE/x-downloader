"""Tests for the SQLite-to-XGAL export and read path."""
from __future__ import annotations

from xdl.format.xgal_reader import XgalStore
from xdl.format.xgal_writer import update_xgal, write_xgal
from xdl.media_parser import MediaItem
from xdl.store import SQLiteStore


def _save(store, user_id, screen_name, display_name, suffix):
    store.save(
        MediaItem(
            tweet_id=f"tweet-{suffix}",
            author_id=user_id,
            author_screen_name=screen_name,
            author_full_name=display_name,
            url=f"https://example.com/{suffix}.jpg",
            filename=f"{suffix}.jpg",
            media_type="photo",
        ),
        suffix.encode(),
    )


def test_xgal_recent_sort_uses_exported_latest_id(tmp_path):
    db_path = tmp_path / "gallery.db"
    xgal_path = tmp_path / "gallery.xgal"
    store = SQLiteStore(db_path)
    try:
        # Insert the alphabetically later user first so media offsets cannot
        # accidentally produce the expected recent ordering.
        _save(store, "zoe-id", "zoe", "Zoe", "zoe")
        _save(store, "alice-id", "alice", "Alice", "alice")
    finally:
        store.close_all()

    assert write_xgal(db_path, xgal_path) == 2

    xgal = XgalStore(xgal_path)
    try:
        users = xgal.list_users_paginated(sort="recent", limit=10)
    finally:
        xgal.close_all()

    assert [user["user_id"] for user in users] == ["alice-id", "zoe-id"]


def test_update_xgal_preserves_source_recent_order(tmp_path):
    db_path = tmp_path / "gallery.db"
    xgal_path = tmp_path / "gallery.xgal"
    store = SQLiteStore(db_path)
    try:
        _save(store, "zoe-id", "zoe", "Zoe", "zoe-old")
        _save(store, "alice-id", "alice", "Alice", "alice-old")
        assert write_xgal(db_path, xgal_path) == 2

        # Both users get new media. Alice is newest in the source DB, while
        # alphabetical rebuilding would insert Zoe last and reverse the order.
        _save(store, "zoe-id", "zoe", "Zoe", "zoe-new")
        _save(store, "alice-id", "alice", "Alice", "alice-new")
    finally:
        store.close_all()

    assert update_xgal(db_path, xgal_path) == 2

    xgal = XgalStore(xgal_path)
    try:
        users = xgal.list_users_paginated(sort="recent", limit=10)
    finally:
        xgal.close_all()

    assert [user["user_id"] for user in users] == ["alice-id", "zoe-id"]
