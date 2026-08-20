"""Read a .xgal binary gallery file.

Provides an :class:`XgalStore` that implements the same read-side interface
as :class:`xdl.store.SQLiteStore`, so ``xdl serve`` can use it as a drop-in
replacement.  Write operations (delete, save favorites) are no-ops or
kept in-memory since the .xgal file is read-only.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

MAGIC = b"XGAL"
HEADER_SIZE = 256

_CODE_TYPES = {0: "photo", 1: "video", 2: "animated_gif"}


class _Header:
    __slots__ = (
        "version", "flags", "user_count", "media_count",
        "str_off", "str_len", "user_off", "user_len",
        "media_off", "media_len", "thumb_off", "thumb_len",
        "data_off", "data_len", "settings_off", "settings_len",
    )


class XgalStore:
    """Read-only store backed by a .xgal binary file.

    Implements the subset of :class:`SQLiteStore` methods that
    ``xdl.serve._SQLiteHandler`` calls.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._fd = open(self._path, "rb")
        self._header = self._parse_header()
        self._str_table: bytes | None = None
        self._users: list[dict] | None = None
        self._media: list[dict] | None = None
        self._settings: dict | None = None
        self._uid_to_idx: dict[str, int] = {}

    # ------------------------------------------------------------------
    # Low-level file I/O
    # ------------------------------------------------------------------

    def _read_at(self, offset: int, length: int) -> bytes:
        self._fd.seek(offset)
        return self._fd.read(length)

    def _parse_header(self) -> _Header:
        raw = self._read_at(0, HEADER_SIZE)
        if raw[:4] != MAGIC:
            raise ValueError(f"Not a valid .xgal file: {self._path}")
        h = _Header()
        h.version, h.flags = struct.unpack_from("<HH", raw, 4)
        h.user_count, h.media_count = struct.unpack_from("<II", raw, 8)
        (
            h.str_off, h.str_len,
            h.user_off, h.user_len,
            h.media_off, h.media_len,
            h.thumb_off, h.thumb_len,
            h.data_off, h.data_len,
            h.settings_off, h.settings_len,
        ) = struct.unpack_from("<12Q", raw, 20)
        return h

    def _get_str_table(self) -> bytes:
        if self._str_table is None:
            self._str_table = self._read_at(self._header.str_off, self._header.str_len)
        return self._str_table

    def _read_str(self, offset: int, length: int) -> str:
        if length == 0:
            return ""
        tbl = self._get_str_table()
        return tbl[offset : offset + length].decode("utf-8")

    # ------------------------------------------------------------------
    # Index loading (lazy)
    # ------------------------------------------------------------------

    def _load_users(self) -> list[dict]:
        if self._users is not None:
            return self._users
        h = self._header
        raw = self._read_at(h.user_off, h.user_len)
        users = []
        for i in range(h.user_count):
            base = i * 64
            (
                uid_off, uid_len,
                scr_off, scr_len,
                dis_off, dis_len,
                avt_off, avt_len,
                bio_off, bio_len,
                followers, following,
            ) = struct.unpack_from("<12I", raw, base)
            media_count, media_start = struct.unpack_from("<II", raw, base + 48)
            latest_id = struct.unpack_from("<Q", raw, base + 56)[0]
            uid = self._read_str(uid_off, uid_len)
            self._uid_to_idx[uid] = i
            users.append({
                "user_id": uid,
                "screen_name": self._read_str(scr_off, scr_len),
                "display_name": self._read_str(dis_off, dis_len),
                "avatar_url": self._read_str(avt_off, avt_len),
                "bio": self._read_str(bio_off, bio_len),
                "followers_count": followers,
                "following_count": following,
                "media_count": media_count,
                "media_start": media_start,
                "latest_at": "",
                "latest_id": latest_id,
                "preview": [],
            })
        self._users = users
        return users

    def _load_media(self) -> list[dict]:
        if self._media is not None:
            return self._media
        h = self._header
        raw = self._read_at(h.media_off, h.media_len)
        media = []
        for i in range(h.media_count):
            base = i * 64
            (
                uidx,
                fn_off, fn_len,
                tid_off, tid_len,
                txt_off, txt_len,
            ) = struct.unpack_from("<I 6I", raw, base)
            mtype_code = struct.unpack_from("<B", raw, base + 28)[0]
            ts = struct.unpack_from("<Q", raw, base + 32)[0]
            data_off = struct.unpack_from("<Q", raw, base + 40)[0]
            data_size = struct.unpack_from("<I", raw, base + 48)[0]
            thumb_off = struct.unpack_from("<Q", raw, base + 52)[0]
            thumb_size = struct.unpack_from("<I", raw, base + 60)[0]
            media.append({
                "user_idx": uidx,
                "user_id": "",  # filled below
                "filename": self._read_str(fn_off, fn_len),
                "tweet_id": self._read_str(tid_off, tid_len),
                "tweet_text": self._read_str(txt_off, txt_len),
                "media_type": _CODE_TYPES.get(mtype_code, "photo"),
                "has_thumb": thumb_size > 0,
                "_ts": ts,
                "_data_off": data_off,
                "_data_size": data_size,
                "_thumb_off": thumb_off,
                "_thumb_size": thumb_size,
            })
        # Backfill user_id from user index
        users = self._load_users()
        for m in media:
            u = users[m["user_idx"]]
            m["user_id"] = u["user_id"]
        self._media = media
        return media

    def _load_settings(self) -> dict:
        if self._settings is not None:
            return self._settings
        h = self._header
        raw = self._read_at(h.settings_off, h.settings_len)
        self._settings = json.loads(raw.decode("utf-8")) if raw else {}
        return self._settings

    # ------------------------------------------------------------------
    # SQLiteStore-compatible read methods
    # ------------------------------------------------------------------

    def list_users(self) -> list[dict]:
        return self._load_users()

    def list_all_users(self) -> list[dict]:
        return self._load_users()

    def list_users_with_previews(self, preview_limit: int = 6) -> list[dict]:
        users = self._load_users()
        media = self._load_media()
        for u in users:
            start = u["media_start"]
            count = min(preview_limit, u["media_count"])
            u["preview"] = [
                {
                    "filename": m["filename"],
                    "media_type": m["media_type"],
                    "has_thumb": m["has_thumb"],
                }
                for m in media[start : start + count]
            ]
        return users

    def list_users_paginated(
        self,
        offset: int = 0,
        limit: int = 50,
        sort: str = "name",
        query: str = "",
        preview_limit: int = 6,
    ) -> list[dict]:
        users = list(self._load_users())
        if query:
            q = query.lower()
            users = [
                u for u in users
                if q in (u["display_name"] or "").lower()
                or q in (u["screen_name"] or "").lower()
                or q in u["user_id"].lower()
            ]
        if sort == "count":
            users.sort(key=lambda u: (-u["media_count"], u["display_name"], u["screen_name"]))
        elif sort == "recent":
            users.sort(key=lambda u: (-u.get("latest_id", 0), u["display_name"]))
        else:
            users.sort(key=lambda u: (u["display_name"], u["screen_name"]))

        page = users[offset : offset + limit]

        # Populate previews from the media index (batch, in-memory).
        media = self._load_media()
        for u in page:
            start = u["media_start"]
            count = min(preview_limit, u["media_count"])
            u["preview"] = [
                {
                    "filename": m["filename"],
                    "media_type": m["media_type"],
                    "has_thumb": m["has_thumb"],
                }
                for m in media[start : start + count]
            ]
        return page

    def count_users(self, query: str = "") -> int:
        if not query:
            return len(self._load_users())
        q = query.lower()
        return sum(
            1 for u in self._load_users()
            if q in (u["display_name"] or "").lower()
            or q in (u["screen_name"] or "").lower()
            or q in u["user_id"].lower()
        )

    def get_user(self, user_id: str) -> dict | None:
        for u in self._load_users():
            if u["user_id"] == user_id:
                return u
        return None

    def list_media_with_thumbs(self, user_id: str) -> list[dict]:
        media = self._load_media()
        return [m for m in media if m["user_id"] == user_id]

    def list_media(self, user_id: str) -> list[dict]:
        return self.list_media_with_thumbs(user_id)

    def list_media_paginated(
        self,
        user_id: str,
        offset: int = 0,
        limit: int = 200,
        media_type: str = "",
        order: str = "default",
    ) -> list[dict]:
        media = self._load_media()
        items = [m for m in media if m["user_id"] == user_id]
        if media_type == "image":
            items = [m for m in items if m["media_type"] == "photo"]
        elif media_type == "video":
            items = [m for m in items if m["media_type"] in ("video", "animated_gif")]
        if order == "desc":
            items.sort(key=lambda m: -m["_ts"])
        elif order == "asc":
            items.sort(key=lambda m: m["_ts"])
        # default: keep insertion order (already id DESC)
        return items[offset : offset + limit]

    def count_media(self, user_id: str, media_type: str = "") -> int:
        media = self._load_media()
        items = [m for m in media if m["user_id"] == user_id]
        if media_type == "image":
            items = [m for m in items if m["media_type"] == "photo"]
        elif media_type == "video":
            items = [m for m in items if m["media_type"] in ("video", "animated_gif")]
        return len(items)

    def media_type_counts(self, user_id: str) -> dict:
        media = self._load_media()
        items = [m for m in media if m["user_id"] == user_id]
        img = sum(1 for m in items if m["media_type"] == "photo")
        vid = sum(1 for m in items if m["media_type"] in ("video", "animated_gif"))
        return {
            "image": img,
            "video": vid,
            "total": len(items),
            "has_dates": any(m["tweet_id"] for m in items),
        }

    def get_media_blob(self, user_id: str, filename: str) -> bytes | None:
        media = self._load_media()
        for m in media:
            if m["user_id"] == user_id and m["filename"] == filename:
                h = self._header
                return self._read_at(h.data_off + m["_data_off"], m["_data_size"])
        return None

    def get_media_rowid_size(self, user_id: str, filename: str) -> tuple[int, int] | None:
        """Return (rowid, byte_size) for streaming.  For .xgal we use the
        media index as a synthetic rowid and read via :meth:`read_media_chunk`."""
        media = self._load_media()
        for i, m in enumerate(media):
            if m["user_id"] == user_id and m["filename"] == filename:
                return (i, m["_data_size"])
        return None

    def read_media_chunk(self, rowid: int, offset: int, length: int) -> bytes:
        media = self._load_media()
        if rowid < 0 or rowid >= len(media):
            return b""
        m = media[rowid]
        h = self._header
        abs_off = h.data_off + m["_data_off"] + offset
        return self._read_at(abs_off, min(length, m["_data_size"] - offset))

    def get_thumb_blob(self, user_id: str, filename: str) -> bytes | None:
        media = self._load_media()
        for m in media:
            if m["user_id"] == user_id and m["filename"] == filename:
                if m["_thumb_size"] == 0:
                    return None
                h = self._header
                return self._read_at(h.thumb_off + m["_thumb_off"], m["_thumb_size"])
        return None

    def stats(self) -> dict:
        return {
            "total_files": self._header.media_count,
            "unique_authors": self._header.user_count,
        }

    # ------------------------------------------------------------------
    # KVStore protocol (settings / favorites) - in-memory
    # ------------------------------------------------------------------

    _IN_MEMORY_KV: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        if key == "gallery_favorites_v1":
            favs = self._load_settings().get("favorites", {})
            return json.dumps(favs, separators=(",", ":")) if favs else None
        return self._IN_MEMORY_KV.get(key)

    def set(self, key: str, value: str | None) -> None:
        if value is None:
            self._IN_MEMORY_KV.pop(key, None)
        else:
            self._IN_MEMORY_KV[key] = value

    def delete(self, key: str) -> None:
        self._IN_MEMORY_KV.pop(key, None)

    # ------------------------------------------------------------------
    # Write operations (no-ops for read-only .xgal)
    # ------------------------------------------------------------------

    def delete_user(self, user_id: str) -> int:
        return 0

    def delete_media(self, user_id: str, filename: str) -> bool:
        return False

    def save_thumbs_batch(self, items: list[tuple[str, str, bytes]]) -> None:
        pass

    def close_all(self) -> None:
        if self._fd and not self._fd.closed:
            self._fd.close()

    @property
    def _path_obj(self) -> Path:
        return self._path
