"""Pack a SQLite gallery DB into a single .xgal binary file.

The .xgal format is a simple container designed for random-access reading
on platforms where SQLite is unavailable or restricted (e.g. HarmonyOS).

File layout (all integers little-endian):

    ┌───────────────────────────────────┐
    │ HEADER  (256 bytes, fixed)        │
    ├───────────────────────────────────┤
    │ STRING TABLE  (deduplicated UTF-8)│
    ├───────────────────────────────────┤
    │ USER INDEX    (64 bytes / entry)  │
    ├───────────────────────────────────┤
    │ MEDIA INDEX   (64 bytes / entry)  │
    ├───────────────────────────────────┤
    │ THUMBNAIL DATA (raw JPEG BLOBs)   │
    ├───────────────────────────────────┤
    │ MEDIA DATA    (raw image/video)   │
    ├───────────────────────────────────┤
    │ SETTINGS      (UTF-8 JSON)        │
    └───────────────────────────────────┘

Two-pass streaming writer: the first pass collects metadata and sizes
(without loading BLOB data) to pre-calculate offsets, then writes the
index sections.  The second pass streams BLOB data row-by-row directly
to the output file, so peak memory stays low even for multi-GB DBs.
"""
from __future__ import annotations

import json
import os
import sqlite3
import struct
import tempfile
from collections.abc import Callable
from pathlib import Path

from ..gallery import _snowflake_ms

MAGIC = b"XGAL"
VERSION = 1
HEADER_SIZE = 256

_TYPE_CODES = {"photo": 0, "video": 1, "animated_gif": 2}


class _StringTable:
    """Deduplicating UTF-8 string table.  Returns (offset, length) pairs."""

    def __init__(self) -> None:
        self._data = bytearray()
        self._map: dict[str, tuple[int, int]] = {}

    def add(self, s: str) -> tuple[int, int]:
        if not s:
            return (0, 0)
        if s in self._map:
            return self._map[s]
        b = s.encode("utf-8")
        off = len(self._data)
        self._data.extend(b)
        self._map[s] = (off, len(b))
        return (off, len(b))

    @property
    def data(self) -> bytes:
        return bytes(self._data)


def update_xgal(
    db_path: str | Path,
    xgal_path: str | Path,
    *,
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> int:
    """Add DB media missing from *xgal_path* and atomically replace that file.

    The .xgal indexes contain absolute offsets, so an update is rebuilt into a
    temporary standalone file before replacing the original.
    """
    from ..media_parser import MediaItem
    from ..store import SQLiteStore
    from .xgal_reader import XgalStore

    db_path = Path(db_path)
    xgal_path = Path(xgal_path)
    existing = XgalStore(xgal_path)
    with tempfile.TemporaryDirectory(dir=xgal_path.parent) as temp_dir:
        merged_db_path = Path(temp_dir) / "merged.db"
        merged = SQLiteStore(merged_db_path)
        existing_keys: set[tuple[str, str, str]] = set()
        existing_latest_ids: dict[str, int] = {}

        try:
            for user in existing.list_all_users():
                existing_latest_ids[user["user_id"]] = int(user.get("latest_id") or 0)
                merged.upsert_user(
                    user["user_id"],
                    user["screen_name"],
                    user["display_name"],
                    profile={
                        "avatar_url": user["avatar_url"],
                        "bio": user["bio"],
                        "followers_count": user["followers_count"],
                        "following_count": user["following_count"],
                    },
                )
                thumbs: list[tuple[str, str, bytes]] = []
                for media in existing.list_media(user["user_id"]):
                    key = (media["user_id"], media["filename"], media["tweet_id"] or "")
                    existing_keys.add(key)
                    merged.save(
                        MediaItem(
                            media["tweet_id"], media["user_id"], user["screen_name"],
                            user["display_name"], "", media["filename"], media["media_type"],
                            media["tweet_text"],
                        ),
                        existing.get_media_blob(media["user_id"], media["filename"]) or b"",
                    )
                    thumb = existing.get_thumb_blob(media["user_id"], media["filename"])
                    if thumb:
                        thumbs.append((media["user_id"], media["filename"], thumb))
                if thumbs:
                    merged.save_thumbs_batch(thumbs)

            settings = existing._load_settings()
            if settings.get("favorites"):
                merged.set("gallery_favorites_v1", json.dumps(settings["favorites"]))
            if settings.get("theme"):
                merged.set("gallery_theme", settings["theme"])
        finally:
            existing.close_all()

        source = SQLiteStore(db_path)
        added = 0
        added_users: set[str] = set()
        try:
            source_users = source.list_all_users()
            with source._conn() as conn:
                source_latest_ids = {
                    row["user_id"]: int(row["latest_id"] or 0)
                    for row in conn.execute("SELECT user_id, latest_id FROM user_stats")
                }

            for user in source_users:
                merged.upsert_user(
                    user["user_id"], user["screen_name"], user["display_name"],
                    profile={
                        "avatar_url": user.get("avatar_url", ""),
                        "bio": user.get("bio", ""),
                        "followers_count": user.get("followers_count", 0),
                        "following_count": user.get("following_count", 0),
                    },
                )
                thumbs = []
                for media in source.list_media(user["user_id"]):
                    key = (user["user_id"], media["filename"], media["tweet_id"] or "")
                    if key in existing_keys:
                        continue
                    merged.save(
                        MediaItem(
                            media["tweet_id"], user["user_id"], user["screen_name"],
                            user["display_name"], "", media["filename"], media["media_type"],
                            media["tweet_text"] or "",
                        ),
                        source.get_media_blob(user["user_id"], media["filename"]) or b"",
                    )
                    thumb = source.get_thumb_blob(user["user_id"], media["filename"])
                    if thumb:
                        thumbs.append((user["user_id"], media["filename"], thumb))
                    added += 1
                    added_users.add(user["user_id"])
                if thumbs:
                    merged.save_thumbs_batch(thumbs)

            for key in ("gallery_favorites_v1", "gallery_theme"):
                value = source.get(key)
                if value is not None:
                    merged.set(key, value)

            max_existing_latest_id = max(existing_latest_ids.values(), default=0)
            ordered_added_users = sorted(
                added_users,
                key=lambda user_id: (source_latest_ids.get(user_id, 0), user_id),
            )
            with merged._conn() as conn:
                conn.executemany(
                    "UPDATE user_stats SET latest_id=? WHERE user_id=?",
                    [
                        (max_existing_latest_id + rank, user_id)
                        for rank, user_id in enumerate(ordered_added_users, start=1)
                    ],
                )
        finally:
            source.close_all()
            merged.close_all()

        with tempfile.NamedTemporaryFile(
            suffix=".xgal", prefix=f".{xgal_path.stem}-", dir=xgal_path.parent, delete=False
        ) as temp_file:
            temp_xgal_path = Path(temp_file.name)
        try:
            write_xgal(merged_db_path, temp_xgal_path, progress_cb=progress_cb)
            os.replace(temp_xgal_path, xgal_path)
        finally:
            temp_xgal_path.unlink(missing_ok=True)

    return added


def write_xgal(
    db_path: str | Path,
    output_path: str | Path,
    *,
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> int:
    """Read *db_path* SQLite DB and write a .xgal file to *output_path*.

    *progress_cb(description, completed, total)* is invoked periodically
    during the BLOB-streaming phase so callers can update a progress bar.
    *total* is ``0`` while metadata is still being collected.

    Returns the number of media items written.
    """
    db_path = Path(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    strs = _StringTable()

    # ── Pass 1: collect metadata + sizes (no BLOB data loaded) ──

    users = conn.execute(
        """
        SELECT s.user_id, u.screen_name, u.display_name, u.avatar_url, u.bio,
               u.followers_count, u.following_count, s.media_count, s.latest_id
        FROM user_stats s
        JOIN users u ON u.user_id = s.user_id
        WHERE s.media_count > 0
        ORDER BY u.display_name, u.screen_name
        """
    ).fetchall()

    # Media metadata + sizes only (no data BLOB)
    # MUST use the same ordering as users (display_name, screen_name) so
    # that media_start offsets in user index entries are correct.
    media_meta = conn.execute(
        """
        SELECT m.user_id, m.filename, m.media_type, m.tweet_id,
               t.text AS tweet_text,
               LENGTH(m.data) AS data_size,
               LENGTH(th.data) AS thumb_size
        FROM media m
        JOIN users u ON u.user_id = m.user_id
        LEFT JOIN tweets t ON t.tweet_id = m.tweet_id
        LEFT JOIN thumbnails th
               ON th.user_id = m.user_id AND th.filename = m.filename
        ORDER BY u.display_name, u.screen_name, m.id DESC
        """
    ).fetchall()
    selected_counts: dict[str, int] = {}
    for m in media_meta:
        selected_counts[m["user_id"]] = selected_counts.get(m["user_id"], 0) + 1
    users = [u for u in users if selected_counts.get(u["user_id"], 0) > 0]
    uid_to_idx: dict[str, int] = {}
    for i, u in enumerate(users):
        uid_to_idx[u["user_id"]] = i
        # Prime the string table
        strs.add(u["user_id"])
        strs.add(u["screen_name"] or "")
        strs.add(u["display_name"] or "")
        strs.add(u["avatar_url"] or "")
        strs.add(u["bio"] or "")

    # Prime string table for media strings
    for m in media_meta:
        strs.add(m["filename"])
        strs.add(m["tweet_id"] or "")
        strs.add(m["tweet_text"] or "")

    # ── Build index entries with pre-calculated offsets ──

    user_entries: list[bytes] = []
    media_start = 0
    for i, u in enumerate(users):
        entry = struct.pack(
            "<12I",
            *strs.add(u["user_id"]),
            *strs.add(u["screen_name"] or ""),
            *strs.add(u["display_name"] or ""),
            *strs.add(u["avatar_url"] or ""),
            *strs.add(u["bio"] or ""),
            u["followers_count"] or 0,
            u["following_count"] or 0,
        ) + struct.pack(
            "<IIQ",
            selected_counts[u["user_id"]],
            media_start,
            u["latest_id"] or 0,
        )
        user_entries.append(entry)
        media_start += selected_counts[u["user_id"]]

    # Calculate data offsets (cumulative)
    media_entries: list[bytes] = []
    thumb_cur = 0
    media_cur = 0
    for m in media_meta:
        uid = m["user_id"]
        uidx = uid_to_idx.get(uid, 0)
        ts = _snowflake_ms(m["tweet_id"]) if m["tweet_id"] else 0
        mtype = _TYPE_CODES.get(m["media_type"], 0)

        m_size = m["data_size"] or 0
        t_size = m["thumb_size"] or 0

        m_off = media_cur
        t_off = thumb_cur if t_size > 0 else 0

        entry = struct.pack(
            "<I 6I B3x Q QI QI",
            uidx,
            *strs.add(m["filename"]),
            *strs.add(m["tweet_id"] or ""),
            *strs.add(m["tweet_text"] or ""),
            mtype,
            ts,
            m_off,
            m_size,
            t_off,
            t_size,
        )
        media_entries.append(entry)
        media_cur += m_size
        thumb_cur += t_size

    # ── Settings ──
    fav_row = conn.execute(
        "SELECT value FROM settings WHERE key='gallery_favorites_v1'"
    ).fetchone()
    theme_row = conn.execute(
        "SELECT value FROM settings WHERE key='gallery_theme'"
    ).fetchone()
    settings = json.dumps(
        {
            "favorites": json.loads(fav_row["value"]) if fav_row and fav_row["value"] else {},
            "theme": theme_row["value"] if theme_row and theme_row["value"] else "dark",
        },
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")

    # ── Calculate section offsets ──
    str_data = strs.data
    user_idx = b"".join(user_entries)
    media_idx = b"".join(media_entries)

    str_off = HEADER_SIZE
    user_off = str_off + len(str_data)
    media_idx_off = user_off + len(user_idx)
    thumb_off = media_idx_off + len(media_idx)
    media_off = thumb_off + thumb_cur  # thumb_cur = total thumb data size
    settings_off = media_off + media_cur  # media_cur = total media data size
    total_bytes = thumb_cur + media_cur

    # ── Write header + indexes ──
    with open(output_path, "wb") as f:
        written = 0
        if progress_cb and total_bytes:
            progress_cb("准备写入…", 0, total_bytes)
        header = bytearray(HEADER_SIZE)
        struct.pack_into(
            "<4sHHII", header, 0,
            MAGIC, VERSION, 0,
            len(users), len(media_meta),
        )
        struct.pack_into("<QQ", header, 20, str_off, len(str_data))
        struct.pack_into("<QQ", header, 36, user_off, len(user_idx))
        struct.pack_into("<QQ", header, 52, media_idx_off, len(media_idx))
        struct.pack_into("<QQ", header, 68, thumb_off, thumb_cur)
        struct.pack_into("<QQ", header, 84, media_off, media_cur)
        struct.pack_into("<QQ", header, 100, settings_off, len(settings))

        f.write(header)
        f.write(str_data)
        f.write(user_idx)
        f.write(media_idx)

        # ── Pass 2: stream BLOB data row-by-row ──

        # Thumbnails (query with actual BLOB data)
        # Same ordering as media_meta above.
        thumb_cursor = conn.execute(
            """
            SELECT m.user_id, m.filename, th.data AS thumb_data
            FROM media m
            JOIN users u ON u.user_id = m.user_id
            INNER JOIN thumbnails th
                   ON th.user_id = m.user_id AND th.filename = m.filename
            ORDER BY u.display_name, u.screen_name, m.id DESC
            """
        )
        for row in thumb_cursor:
            data = row["thumb_data"]
            if data:
                b = bytes(data)
                f.write(b)
                written += len(b)
                if progress_cb:
                    progress_cb("写入缩略图…", written, total_bytes)

        # Media BLOBs (stream row-by-row, don't fetchall)
        # Same ordering as media_meta above.
        media_cursor = conn.execute(
            """
            SELECT m.user_id, m.filename, m.data
            FROM media m
            JOIN users u ON u.user_id = m.user_id
            ORDER BY u.display_name, u.screen_name, m.id DESC
            """
        )
        for row in media_cursor:
            data = row["data"]
            if data:
                b = bytes(data)
                f.write(b)
                written += len(b)
            if progress_cb:
                progress_cb("写入媒体数据…", written, total_bytes)

        # Settings
        f.write(settings)

    conn.close()
    return len(media_meta)
