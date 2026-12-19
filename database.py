"""
database.py — persistent storage (SQLite, stdlib only).

Stores each user's language and the like-request log. All public methods are
async; blocking sqlite calls run in a worker thread guarded by one lock, so the
event loop is never blocked. Language lookups are cached in memory (write-through)
because they happen on every message and button press.
"""
import asyncio
import logging
import os
import sqlite3
import threading
import time
from typing import List, Optional

import config

log = logging.getLogger("FFLike.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id    INTEGER PRIMARY KEY,
    lang       TEXT,
    first_name TEXT,
    username   TEXT,
    first_seen INTEGER NOT NULL,
    last_seen  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    uid        TEXT    NOT NULL,
    region     TEXT    NOT NULL,
    status     TEXT    NOT NULL,   -- success | no_likes | failed | error
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_req_user_time ON requests (user_id, created_at);
-- added for autolike API management; existing tables above are unchanged
CREATE TABLE IF NOT EXISTS unreachable (       -- users a broadcast could not reach (blocked, deleted, never started)
    user_id INTEGER PRIMARY KEY,
    reason  TEXT NOT NULL,
    at      INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);
"""


def _day_start(now: Optional[float] = None) -> int:
    now = int(now or time.time())
    return now - (now % 86400)          # 00:00 UTC


class Database:
    def __init__(self, path: str):
        self.path = path
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.Lock()
        self._lang_cache: dict[int, str] = {}

    # ── lifecycle ────────────────────────────────────────────────────────────
    async def connect(self) -> None:
        def _open():
            folder = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(folder, exist_ok=True)
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(_SCHEMA)
            conn.commit()
            return conn

        self._conn = await asyncio.to_thread(_open)
        log.info("Database ready at %s", self.path)

    async def close(self) -> None:
        if self._conn is not None:
            await asyncio.to_thread(self._conn.close)
            self._conn = None

    async def _run(self, sql: str, params: tuple = (), *, fetch: str = "none"):
        def _do():
            with self._lock:
                cur = self._conn.execute(sql, params)
                result = None
                if fetch == "one":
                    result = cur.fetchone()
                elif fetch == "all":
                    result = cur.fetchall()
                self._conn.commit()
                return result

        return await asyncio.to_thread(_do)

    # ── users / language ─────────────────────────────────────────────────────
    async def touch_user(self, user_id: int, first_name: str = "", username: str = "") -> None:
        now = int(time.time())
        await self._run(
            "INSERT INTO users (user_id, first_name, username, first_seen, last_seen) "
            "VALUES (?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET first_name=excluded.first_name, "
            "username=excluded.username, last_seen=excluded.last_seen",
            (user_id, first_name or "", username or "", now, now),
        )
        await self._run("DELETE FROM unreachable WHERE user_id=?", (user_id,))   # they are talking to us again

    async def get_lang(self, user_id: int) -> str:
        cached = self._lang_cache.get(user_id)
        if cached:
            return cached
        row = await self._run("SELECT lang FROM users WHERE user_id=?", (user_id,), fetch="one")
        lang = (row["lang"] if row and row["lang"] else config.DEFAULT_LANG)
        self._lang_cache[user_id] = lang
        return lang

    async def set_lang(self, user_id: int, lang: str) -> None:
        now = int(time.time())
        await self._run(
            "INSERT INTO users (user_id, lang, first_seen, last_seen) VALUES (?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET lang=excluded.lang",
            (user_id, lang, now, now),
        )
        self._lang_cache[user_id] = lang

    async def broadcast_targets(self) -> List[int]:
        """Every known user that a previous broadcast did not find unreachable."""
        rows = await self._run(
            "SELECT user_id FROM users WHERE user_id NOT IN (SELECT user_id FROM unreachable) ORDER BY user_id",
            fetch="all")
        return [r["user_id"] for r in rows]

    async def mark_unreachable(self, user_id: int, reason: str) -> None:
        await self._run(
            "INSERT INTO unreachable (user_id, reason, at) VALUES (?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET reason=excluded.reason, at=excluded.at",
            (user_id, reason, int(time.time())))

    async def count_users(self) -> int:
        row = await self._run("SELECT COUNT(*) AS c FROM users", fetch="one")
        return row["c"]

    # ── generic settings (JSON documents) ────────────────────────────────────
    async def get_setting(self, key: str) -> Optional[str]:
        row = await self._run("SELECT value FROM settings WHERE key=?", (key,), fetch="one")
        return row["value"] if row else None

    async def set_setting(self, key: str, value: str) -> None:
        await self._run(
            "INSERT INTO settings (key, value, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, value, int(time.time())),
        )

    # ── like requests ────────────────────────────────────────────────────────
    async def add_request(self, user_id: int, uid: str, region: str, status: str) -> None:
        await self._run(
            "INSERT INTO requests (user_id, uid, region, status, created_at) VALUES (?,?,?,?,?)",
            (user_id, uid, region, status, int(time.time())),
        )

    async def last_request_ts(self, user_id: int) -> Optional[int]:
        row = await self._run(
            "SELECT MAX(created_at) AS t FROM requests WHERE user_id=?", (user_id,), fetch="one"
        )
        return row["t"] if row and row["t"] else None

    async def successes_today(self, user_id: int) -> int:
        row = await self._run(
            "SELECT COUNT(*) AS c FROM requests WHERE user_id=? AND status='success' AND created_at>=?",
            (user_id, _day_start()),
            fetch="one",
        )
        return row["c"]

    async def stats(self) -> dict:
        day = _day_start()
        row = await self._run(
            "SELECT COUNT(*) AS total, "
            "SUM(status='success') AS ok, "
            "SUM(status IN ('failed','error')) AS bad, "
            "SUM(created_at>=?) AS today FROM requests",
            (day,),
            fetch="one",
        )
        return {
            "users": await self.count_users(),
            "total": row["total"] or 0,
            "success": row["ok"] or 0,
            "failed": row["bad"] or 0,
            "today": row["today"] or 0,
        }


db = Database(config.DB_PATH)
