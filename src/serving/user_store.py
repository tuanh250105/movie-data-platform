"""
Anonymous User Data Store (SQLite — designed for drop-in PostgreSQL migration).
Stores minimal non-PII preference data keyed by an anonymous UUID cookie (`ml_uid`):
  - users (user_id, created_at)
  - feedback (user_id, movie_id, action IN ('like','dislike'), updated_at)
  - watchlist (user_id, movie_id, added_at)
  - impressions (id, user_id, movie_id, source, clicked, created_at)
Supports full self-deletion via delete_user_data(user_id).
"""

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Dict, Iterator, List


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class UserStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._lock = threading.Lock()
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS feedback (
                    user_id TEXT NOT NULL,
                    movie_id INTEGER NOT NULL,
                    action TEXT NOT NULL CHECK (action IN ('like', 'dislike')),
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, movie_id),
                    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS watchlist (
                    user_id TEXT NOT NULL,
                    movie_id INTEGER NOT NULL,
                    added_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, movie_id),
                    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS impressions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    movie_id INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    clicked INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_impressions_user ON impressions(user_id);
                """
            )

    def ensure_user(self, user_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO users (user_id, created_at) VALUES (?, ?)",
                (user_id, _utc_now()),
            )

    def set_feedback(self, user_id: str, movie_id: int, action: str) -> None:
        self.ensure_user(user_id)
        with self._lock, self._connect() as conn:
            if action == "remove":
                conn.execute(
                    "DELETE FROM feedback WHERE user_id = ? AND movie_id = ?",
                    (user_id, int(movie_id)),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO feedback (user_id, movie_id, action, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id, movie_id) DO UPDATE SET
                        action = excluded.action,
                        updated_at = excluded.updated_at
                    """,
                    (user_id, int(movie_id), action, _utc_now()),
                )

    def set_watchlist(self, user_id: str, movie_id: int, action: str) -> None:
        self.ensure_user(user_id)
        with self._lock, self._connect() as conn:
            if action == "remove":
                conn.execute(
                    "DELETE FROM watchlist WHERE user_id = ? AND movie_id = ?",
                    (user_id, int(movie_id)),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO watchlist (user_id, movie_id, added_at) VALUES (?, ?, ?)",
                    (user_id, int(movie_id), _utc_now()),
                )

    def log_impression(self, user_id: str, movie_id: int, source: str, clicked: bool = False) -> None:
        self.ensure_user(user_id)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO impressions (user_id, movie_id, source, clicked, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, int(movie_id), str(source)[:64], 1 if clicked else 0, _utc_now()),
            )

    def get_user_state(self, user_id: str) -> Dict[str, List[int]]:
        with self._lock, self._connect() as conn:
            fb_rows = conn.execute(
                "SELECT movie_id, action FROM feedback WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
            wl_rows = conn.execute(
                "SELECT movie_id FROM watchlist WHERE user_id = ? ORDER BY added_at DESC",
                (user_id,),
            ).fetchall()
        likes = [int(r["movie_id"]) for r in fb_rows if r["action"] == "like"]
        dislikes = [int(r["movie_id"]) for r in fb_rows if r["action"] == "dislike"]
        watchlist = [int(r["movie_id"]) for r in wl_rows]
        return {"likes": likes, "dislikes": dislikes, "watchlist": watchlist}

    def delete_user_data(self, user_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
            return cur.rowcount > 0
