"""Server-side sessions: one SQLite file (data/api_sessions.db, git-ignored).

The browser holds only a random token in an httpOnly cookie; the database holds sha256(token), so a copy of the file cannot be used
to sign in. A session lasts 12 hours from login (a page reload keeps it; a server restart keeps it too, because it is on disk).
A session also remembers the instructor's "preview as student" choice and the model spend of the session (for the spending cap).
"""
import hashlib
import json
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from app_api import config
from src import sqlite_util

TOUCH_SECONDS = 300            # last_seen is refreshed at most once per 5 minutes per session; a lookup that changes nothing writes nothing

SCHEMA = """CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, created REAL NOT NULL,
            expires REAL NOT NULL, preview TEXT, cost REAL NOT NULL DEFAULT 0, last_seen REAL);"""


def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class SessionStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else config.sessions_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._touched = {}                         # token_hash -> the time last_seen was last written by this process
        self._lock = threading.Lock()
        with self._db() as db:
            sqlite_util.ensure_schema(db, self.path, SCHEMA)
            cols = {r["name"] for r in db.execute("PRAGMA table_info(sessions)")}
            if "last_seen" not in cols:            # a sessions file made before last_seen existed
                db.execute("ALTER TABLE sessions ADD COLUMN last_seen REAL")
        self.purge_expired()

    @contextmanager
    def _db(self, write=True):
        db = sqlite_util.connect(self.path, timeout=10, row_factory=sqlite3.Row)
        try:
            yield db
            if write:
                db.commit()
        finally:
            db.close()

    def purge_expired(self, now=None):
        """Delete expired sessions. Runs at startup and from the periodic cleanup (see main.py); not on every login or lookup."""
        with self._db() as db:
            return db.execute("DELETE FROM sessions WHERE expires < ?", (now if now is not None else time.time(),)).rowcount

    def create(self, username, now=None):
        now = now if now is not None else time.time()
        token = secrets.token_urlsafe(32)
        with self._db() as db:
            db.execute("INSERT INTO sessions (token_hash, username, created, expires, last_seen) VALUES (?, ?, ?, ?, ?)",
                       (_hash(token), username, now, now + config.SESSION_HOURS * 3600, now))
        with self._lock:
            self._touched[_hash(token)] = now
        return token

    def get(self, token, now=None):
        """-> {"username", "preview", "cost"} or None (unknown or expired)."""
        if not token:
            return None
        now = now if now is not None else time.time()
        h = _hash(token)
        with self._db(write=False) as db:                     # a lookup only reads
            row = db.execute("SELECT * FROM sessions WHERE token_hash = ?", (h,)).fetchone()
        if row is None or row["expires"] < now:               # an expired row is removed by purge_expired, not here
            return None
        self._touch(h, row["last_seen"], now)
        return {"username": row["username"], "preview": json.loads(row["preview"]) if row["preview"] else None, "cost": row["cost"]}

    def _touch(self, h, stored, now):
        """Write last_seen when it is more than TOUCH_SECONDS old (checked against this process's memory first, so a busy session costs no write)."""
        with self._lock:
            last = self._touched.get(h, stored or 0)
            if now - last < TOUCH_SECONDS:
                return
            self._touched[h] = now
        with self._db() as db:
            db.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, h))

    def set_preview(self, token, preview):
        with self._db() as db:
            db.execute("UPDATE sessions SET preview = ? WHERE token_hash = ?", (json.dumps(preview) if preview else None, _hash(token)))

    def add_cost(self, token, cost):
        if cost:
            with self._db() as db:
                db.execute("UPDATE sessions SET cost = cost + ? WHERE token_hash = ?", (cost, _hash(token)))

    def delete_user_sessions(self, username, keep_token=None):
        """End every session of a user, except `keep_token` (the one that just changed the password). -> how many were ended."""
        with self._db() as db:
            if keep_token:
                return db.execute("DELETE FROM sessions WHERE username = ? AND token_hash != ?", (username, _hash(keep_token))).rowcount
            return db.execute("DELETE FROM sessions WHERE username = ?", (username,)).rowcount

    def delete(self, token):
        with self._db() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash(token),))
