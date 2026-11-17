"""One way to open every SQLite database of the app.

connect(path) sets, on EVERY connection: journal_mode=WAL (readers never block the writer and the other way round), synchronous=NORMAL
(safe with WAL; far fewer disk syncs), busy_timeout=5000 (wait up to 5 s for a lock instead of failing at once) and foreign_keys=ON.
ensure_schema() runs a CREATE-IF-NOT-EXISTS script only when the file has no schema yet or this process has not run it before, instead of on
every connection (the notes manager used to run its script on each one).
"""
import sqlite3
import threading
import time
from pathlib import Path

BUSY_TIMEOUT_MS = 5000
_ready = set()
_lock = threading.Lock()


def _wal(con):
    """PRAGMA journal_mode=WAL on every connection (as before). Switching a brand-new file needs an exclusive moment that the busy timeout does not cover, so when many
    connections open a new file at once the statement is retried a few times if (and only if) SQLite says the database is locked."""
    for attempt in range(20):
        try:
            con.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == 19:
                raise
            time.sleep(0.05)


def connect(path, timeout=None, row_factory=None, **kw):
    """A connection with the four pragmas. timeout is the sqlite3 timeout in seconds (default: the busy timeout)."""
    con = sqlite3.connect(path, timeout=(BUSY_TIMEOUT_MS / 1000) if timeout is None else timeout, **kw)
    con.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    _wal(con)                                              # persistent in the file; a filesystem that cannot do WAL keeps its old mode
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    if row_factory is not None:
        con.row_factory = row_factory
    return con


def ensure_schema(con, path, script):
    """Run `script` (CREATE ... IF NOT EXISTS) once per process and path, and again whenever the file is new/empty (schema_version 0)."""
    key = str(Path(path).resolve())
    with _lock:
        fresh = con.execute("PRAGMA schema_version").fetchone()[0] == 0
        if key in _ready and not fresh:
            return False
        con.executescript(script)
        _ready.add(key)
        return True


def forget_all():
    """Tests: make the next connection run its schema script again."""
    with _lock:
        _ready.clear()
