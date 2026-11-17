"""Step 4: one gateway limiter, a whole-question deadline, an async ask gate, one retry policy, per-user limits, WAL everywhere, mtime caches,
the answer cache, CPU settings, worker warning. BullsAI is faked; nothing here reaches the network."""
import json
import sqlite3
import threading
import time

import pytest

from src import sqlite_util


# ---- item 6: SQLite -----------------------------------------------------------------------------------------------------------
def pragmas(con):
    return (con.execute("PRAGMA journal_mode").fetchone()[0].lower(), con.execute("PRAGMA synchronous").fetchone()[0],
            con.execute("PRAGMA busy_timeout").fetchone()[0], con.execute("PRAGMA foreign_keys").fetchone()[0])


WANT = ("wal", 1, 5000, 1)             # WAL, synchronous NORMAL, busy timeout 5000 ms, foreign keys ON


def test_the_helper_sets_the_four_pragmas(tmp_path):
    con = sqlite_util.connect(tmp_path / "x.db")
    try:
        assert pragmas(con) == WANT
    finally:
        con.close()


def stores(tmp_path):
    from app_api.sessions import SessionStore
    from src import chat_store, grader, guide_marks, guide_store, notes_manager
    from src.qbank import store as bank
    from src.quiz import store as quiz
    notes_manager.DB_PATH = tmp_path / "nm.db"
    grader.DB_PATH = tmp_path / "gc.db"
    return {"sessions": lambda: SessionStore(tmp_path / "s.db")._db(), "chats": lambda: chat_store.ChatStore(tmp_path / "c.db")._db(),
            "guide_sessions": lambda: guide_store.GuideStore(tmp_path / "g.db")._db(), "quizzes": lambda: quiz.QuizStore(tmp_path / "q.db")._db(),
            "guide_marks": lambda: guide_marks.MarkStore(tmp_path / "m.db")._db(), "question_bank": lambda: bank.BankStore(tmp_path / "b.db")._db(),
            "notes_manager": lambda: notes_manager.db(), "grader_cache": lambda: _closing(grader._db())}


class _closing:
    def __init__(self, con):
        self.con = con

    def __enter__(self):
        return self.con

    def __exit__(self, *a):
        self.con.close()


@pytest.mark.parametrize("name", ["sessions", "chats", "guide_sessions", "quizzes", "guide_marks", "question_bank", "notes_manager", "grader_cache"])
def test_every_database_is_opened_with_wal_normal_busy_timeout_and_foreign_keys(tmp_path, monkeypatch, name):
    from src import grader, notes_manager
    monkeypatch.setattr(notes_manager, "DB_PATH", tmp_path / "nm.db")
    monkeypatch.setattr(grader, "DB_PATH", tmp_path / "gc.db")
    with stores(tmp_path)[name]() as con:
        assert pragmas(con) == WANT


def test_no_module_opens_sqlite_without_the_helper():
    import pathlib
    offenders = []
    for p in list(pathlib.Path("src").rglob("*.py")) + list(pathlib.Path("app_api").rglob("*.py")):
        if p.name == "sqlite_util.py":
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if "sqlite3.connect(" in line and "mode=ro" not in line and not line.strip().startswith("#"):
                offenders.append(f"{p}:{n}")
    assert offenders == []


def test_the_notes_manager_schema_runs_once_not_on_every_connection(tmp_path, monkeypatch):
    from src import notes_manager as NM
    monkeypatch.setattr(NM, "DB_PATH", tmp_path / "nm.db")
    sqlite_util.forget_all()
    runs = []
    real = sqlite3.Connection.executescript
    monkeypatch.setattr(sqlite_util, "ensure_schema", (lambda orig: lambda con, path, script: (runs.append(1) if orig(con, path, script) else None))(sqlite_util.ensure_schema))
    for _ in range(5):
        with NM.db():
            pass
    assert len(runs) == 1


def test_a_deleted_database_gets_its_schema_again(tmp_path, monkeypatch):
    from src import notes_manager as NM
    monkeypatch.setattr(NM, "DB_PATH", tmp_path / "nm.db")
    with NM.db() as con:
        con.execute("SELECT count(*) FROM sqlite_master").fetchone()
    for f in tmp_path.glob("nm.db*"):
        f.unlink()
    with NM.db() as con:
        assert con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()


def test_the_app_creates_the_notes_manager_schema_at_startup(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app_api.main import create_app
    from src import auth, notes_manager as NM
    monkeypatch.setattr(NM, "DB_PATH", tmp_path / "nm.db")
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    with TestClient(create_app(warm_runtime=False)):
        pass
    con = sqlite3.connect(tmp_path / "nm.db")
    try:
        assert con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    finally:
        con.close()


# ---- sessions: a lookup does not write ------------------------------------------------------------------------------------------
def test_a_session_lookup_writes_nothing_until_last_seen_is_five_minutes_old(tmp_path, monkeypatch):
    from app_api.sessions import SessionStore
    store = SessionStore(tmp_path / "s.db")
    token = store.create("stud", now=1000.0)
    writes = []
    real = store._db
    monkeypatch.setattr(store, "_db", lambda write=True: (writes.append(write), real(write))[1])
    for t in (1001.0, 1100.0, 1299.0):
        assert store.get(token, now=t)["username"] == "stud"
    assert True not in writes                                          # only reads so far
    assert store.get(token, now=1000.0 + 301)["username"] == "stud"
    assert writes.count(True) == 1                                     # one refresh of last_seen
    store.get(token, now=1000.0 + 400)
    assert writes.count(True) == 1                                     # and not again within five minutes of it


def test_last_seen_is_stored_and_an_old_sessions_file_gets_the_column(tmp_path):
    from app_api.sessions import SessionStore
    con = sqlite3.connect(tmp_path / "s.db")
    con.execute("CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL, preview TEXT, cost REAL NOT NULL DEFAULT 0)")
    con.commit()
    con.close()
    store = SessionStore(tmp_path / "s.db")
    token = store.create("stud", now=50.0)
    store.get(token, now=50.0 + 400)
    con = sqlite3.connect(tmp_path / "s.db")
    try:
        assert con.execute("SELECT last_seen FROM sessions").fetchone()[0] == 450.0
    finally:
        con.close()


def test_expired_sessions_are_removed_by_the_cleanup_not_by_a_login_or_a_lookup(tmp_path):
    from app_api.sessions import SessionStore
    store = SessionStore(tmp_path / "s.db")
    old = store.create("a", now=1.0)
    assert store.get(old, now=1.0 + 13 * 3600) is None               # expired: not served ...
    new = store.create("b", now=1.0 + 14 * 3600)
    con = sqlite3.connect(tmp_path / "s.db")
    try:
        assert con.execute("SELECT count(*) FROM sessions").fetchone()[0] == 2          # ... but still there: no DELETE on login or lookup
    finally:
        con.close()
    assert store.purge_expired(now=1.0 + 14 * 3600) == 1
    assert store.get(new, now=1.0 + 14 * 3600)["username"] == "b"
