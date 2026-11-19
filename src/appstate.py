"""data/app_state.db: the mutable application state that used to live in five JSON files that were updated by read-modify-write with no lock.

    flags            data/flags.jsonl            review queue: Q&A flags, student reports, answer checks. id = the flag number "#n" (never reused)
    verified_fixes   data/verified_fixes.jsonl   Dr. Inglis's decisions
    users            data/users.json             accounts: role, salt+hash, allowed lectures, must_change_password
    question_log     data/question_log.jsonl     what students asked (instructor usage page)
    settings         data/settings.json          the spending cap and defaults
    schema_version   the schema version and the migration marker
    versions         a change counter per table the hot path caches (users)

Opened ONLY through src/sqlite_util.py (WAL, synchronous NORMAL, busy timeout 5 s, foreign keys). Every read-modify-write is ONE transaction that starts with
BEGIN IMMEDIATE, so two writers take turns instead of losing each other's update. Each table has real columns for what is queried and a `data` JSON column
holding the whole record: readers get back exactly the dict that was stored, so callers do not change.

The old files are never read here, and never changed: scripts/migrate_to_sqlite.py copies them in, once, when the operator asks. Startup never migrates
(see legacy_problem()).
"""
import json
import os
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from src import sqlite_util

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("ANATOVISION_APP_STATE_PATH") or ROOT / "data" / "app_state.db")
LEGACY_DIR = ROOT / "data"                                # where the old JSON files are (tests point this at a temp folder)
SCHEMA_VERSION = 1
MIGRATION_NOTE = "migrated_from_json"

LEGACY_NAMES = {"flags": "flags.jsonl", "verified_fixes": "verified_fixes.jsonl", "users": "users.json",
                "question_log": "question_log.jsonl", "settings": "settings.json"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL, applied TEXT NOT NULL, note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS flags (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, type TEXT, status TEXT, ts TEXT, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS flags_by_status ON flags (status, type);
CREATE TABLE IF NOT EXISTS verified_fixes (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, lecture TEXT, breadcrumb TEXT, decision TEXT,
                                           data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (seq INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, name TEXT, role TEXT NOT NULL, salt TEXT, hash TEXT,
                                  allowed_lectures TEXT NOT NULL DEFAULT '[]', must_change_password INTEGER NOT NULL DEFAULT 0, extra TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS question_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, kind TEXT, user TEXT, mode TEXT, status TEXT, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS question_log_by_ts ON question_log (ts);
CREATE INDEX IF NOT EXISTS question_log_by_user ON question_log (user, ts);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS versions (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ask_progress (request_id TEXT PRIMARY KEY, owner TEXT NOT NULL, stage TEXT NOT NULL, rank INTEGER NOT NULL, updated REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ask_progress_by_updated ON ask_progress (updated);
CREATE TABLE IF NOT EXISTS quiz_jobs (job_id TEXT PRIMARY KEY, owner TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, done INTEGER NOT NULL DEFAULT 0,
                                      have INTEGER NOT NULL DEFAULT 0, requested INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '', result TEXT, pid INTEGER);
CREATE INDEX IF NOT EXISTS quiz_jobs_by_owner ON quiz_jobs (owner, done);
CREATE TABLE IF NOT EXISTS publish_jobs (job_id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, user TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                                         status TEXT NOT NULL, step TEXT NOT NULL DEFAULT '', result TEXT, error TEXT, pid INTEGER);
CREATE TABLE IF NOT EXISTS roster_imports (import_id TEXT PRIMARY KEY, owner TEXT NOT NULL, created REAL NOT NULL, rows TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_fails (key TEXT NOT NULL, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS message_feedback (message_id TEXT NOT NULL, user_id TEXT NOT NULL, value TEXT NOT NULL CHECK (value IN ('up', 'down')),
                                             created_at TEXT NOT NULL, PRIMARY KEY (message_id, user_id));
CREATE INDEX IF NOT EXISTS login_fails_by_key ON login_fails (key, ts);
"""

_local = threading.local()          # one long-lived READ connection per thread and path (the change counter is read on every request)


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect():
    """A new autocommit connection (transactions are explicit, see txn()). The schema is created if the file is new."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    existed = DB_PATH.exists()
    con = sqlite_util.connect(DB_PATH, isolation_level=None)
    if not existed:
        try:
            os.chmod(DB_PATH, 0o600)                     # the accounts (salted hashes) and the student question log: owner only
        except OSError:
            pass
    sqlite_util.ensure_schema(con, DB_PATH, SCHEMA)
    con.execute("INSERT INTO schema_version (version, applied, note) SELECT ?, ?, 'created' WHERE NOT EXISTS (SELECT 1 FROM schema_version)",
                (SCHEMA_VERSION, now_iso()))
    con.row_factory = _row
    return con


def _row(cur, row):
    return {d[0]: v for d, v in zip(cur.description, row)}


@contextmanager
def txn():
    """One write transaction: BEGIN IMMEDIATE takes the write lock up front (waiting up to the busy timeout), so a read-modify-write inside it cannot interleave
    with another writer. COMMIT on success, ROLLBACK on any exception (nothing is half applied)."""
    con = connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
        except BaseException:
            con.execute("ROLLBACK")
            raise
        con.execute("COMMIT")
    finally:
        con.close()


@contextmanager
def read():
    con = connect()
    try:
        yield con
    finally:
        con.close()


def reader():
    """The calling thread's long-lived read connection for the current DB_PATH (cheap, for the per-request change counter)."""
    key = str(DB_PATH)
    cons = getattr(_local, "cons", None)
    if cons is None:
        cons = _local.cons = {}
    con = cons.get(key)
    if con is None or not Path(key).exists():
        if con is not None:
            con.close()
        con = cons[key] = connect()
    return con


def forget_readers():
    """Tests: drop this thread's cached read connections (the database file was replaced)."""
    for con in getattr(_local, "cons", {}).values():
        try:
            con.close()
        except Exception:
            pass
    _local.cons = {}


def j(obj):
    return json.dumps(obj, ensure_ascii=False)


# ---- change counters -------------------------------------------------------------------------------------------------------------------
def bump(con, name):
    con.execute("INSERT INTO versions (name, n) VALUES (?, 1) ON CONFLICT(name) DO UPDATE SET n = n + 1", (name,))


def counter(name):
    """The change counter of one table (it changes in the same transaction as the data, in every process). One tiny indexed read."""
    row = reader().execute("SELECT n FROM versions WHERE name = ?", (name,)).fetchone()
    return row["n"] if row else 0


# ---- flags -------------------------------------------------------------------------------------------------------------------------------
def flag_insert(con, entry, key=None):
    """-> the new flag number, or None when a flag with this key already exists (dedupe is the UNIQUE key, not a read of the whole table)."""
    cur = con.execute("INSERT INTO flags (key, type, status, ts, data) VALUES (?,?,?,?,?) ON CONFLICT(key) DO NOTHING",
                      (key, entry.get("type"), entry.get("status"), entry.get("ts"), j(entry)))
    return cur.lastrowid if cur.rowcount else None


def flag_save(con, n, entry):
    cur = con.execute("UPDATE flags SET type = ?, status = ?, ts = ?, data = ? WHERE id = ?", (entry.get("type"), entry.get("status"), entry.get("ts"), j(entry), n))
    if not cur.rowcount:
        raise KeyError(n)


def flag_get(con, n):
    row = con.execute("SELECT data FROM flags WHERE id = ?", (n,)).fetchone()
    return json.loads(row["data"]) if row else None


def flag_by_key(con, key):
    row = con.execute("SELECT id, data FROM flags WHERE key = ?", (key,)).fetchone()
    return (row["id"], json.loads(row["data"])) if row else (None, None)


def flags_all(con, where="", args=()):
    return [(r["id"], json.loads(r["data"])) for r in con.execute(f"SELECT id, data FROM flags {where} ORDER BY id", args)]


# ---- verified fixes ----------------------------------------------------------------------------------------------------------------------
def fix_insert(con, rec):
    con.execute("INSERT INTO verified_fixes (id, lecture, breadcrumb, decision, data) VALUES (?,?,?,?,?)",
                (rec["id"], rec.get("lecture"), rec.get("breadcrumb"), rec.get("decision"), j(rec)))


def fix_save(con, rec):
    cur = con.execute("UPDATE verified_fixes SET lecture = ?, breadcrumb = ?, decision = ?, data = ? WHERE id = ?",
                      (rec.get("lecture"), rec.get("breadcrumb"), rec.get("decision"), j(rec), rec["id"]))
    if not cur.rowcount:
        raise KeyError(rec["id"])


def fix_delete(con, fix_id):
    return con.execute("DELETE FROM verified_fixes WHERE id = ?", (fix_id,)).rowcount


def fixes_all(con):
    return [json.loads(r["data"]) for r in con.execute("SELECT data FROM verified_fixes ORDER BY seq")]


# ---- users -----------------------------------------------------------------------------------------------------------------------------------
_USER_COLUMNS = ("name", "role", "salt", "hash", "allowed_lectures", "must_change_password")


def _user_row(username, rec):
    extra = {k: v for k, v in rec.items() if k not in _USER_COLUMNS}
    return (username, rec.get("name"), rec.get("role", "student"), rec.get("salt"), rec.get("hash"), j(list(rec.get("allowed_lectures", []))),
            1 if rec.get("must_change_password") else 0, j(extra))


def user_record(row):
    rec = {"name": row["name"], "role": row["role"], "salt": row["salt"], "hash": row["hash"], "allowed_lectures": json.loads(row["allowed_lectures"])}
    rec.update(json.loads(row["extra"]))
    if row["must_change_password"]:
        rec["must_change_password"] = True
    return rec


def user_put(con, username, rec):
    """Insert or replace one account (keeps its place in the list when it already exists)."""
    row = _user_row(username, rec)
    con.execute("INSERT INTO users (username, name, role, salt, hash, allowed_lectures, must_change_password, extra) VALUES (?,?,?,?,?,?,?,?) "
                "ON CONFLICT(username) DO UPDATE SET name=excluded.name, role=excluded.role, salt=excluded.salt, hash=excluded.hash, "
                "allowed_lectures=excluded.allowed_lectures, must_change_password=excluded.must_change_password, extra=excluded.extra", row)
    bump(con, "users")


def user_get(con, username):
    row = con.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    return user_record(row) if row else None


def user_delete(con, username):
    n = con.execute("DELETE FROM users WHERE username = ?", (username,)).rowcount
    bump(con, "users")
    return n


def users_all(con):
    return {r["username"]: user_record(r) for r in con.execute("SELECT * FROM users ORDER BY seq")}


def users_replace(con, users):
    """Make the table equal to `users` (a dict). Accounts that stay keep their place; the rest are removed or added."""
    for gone in [r["username"] for r in con.execute("SELECT username FROM users") if r["username"] not in users]:
        con.execute("DELETE FROM users WHERE username = ?", (gone,))
    for username, rec in users.items():
        user_put(con, username, rec)
    bump(con, "users")


# ---- question log ------------------------------------------------------------------------------------------------------------------------------
def log_insert(con, entry):
    con.execute("INSERT INTO question_log (ts, kind, user, mode, status, data) VALUES (?,?,?,?,?,?)",
                (entry.get("ts"), entry.get("kind"), entry.get("user"), entry.get("mode"), entry.get("status"), j(entry)))


def log_all(con, since=None):
    if since:
        rows = con.execute("SELECT data FROM question_log WHERE ts >= ? ORDER BY id", (since,))
    else:
        rows = con.execute("SELECT data FROM question_log ORDER BY id")
    return [json.loads(r["data"]) for r in rows]


# ---- settings ------------------------------------------------------------------------------------------------------------------------------------
def settings_all(con):
    out = {}
    for r in con.execute("SELECT key, value FROM settings"):
        try:
            out[r["key"]] = json.loads(r["value"])
        except ValueError:
            pass
    return out


def settings_put(con, key, value):
    con.execute("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, j(value)))


# ---- legacy files and the migration marker ------------------------------------------------------------------------------------------------------
def legacy_path(name):
    """Where the old file of this table lives (an ANATOVISION_USERS_PATH override still counts for the users file)."""
    if name == "users" and os.environ.get("ANATOVISION_USERS_PATH"):
        return Path(os.environ["ANATOVISION_USERS_PATH"])
    return Path(LEGACY_DIR) / LEGACY_NAMES[name]


def legacy_files():
    """The old JSON files that exist and are not empty (empty ones hold nothing to lose)."""
    out = []
    for name in LEGACY_NAMES:
        p = legacy_path(name)
        try:
            if p.is_file() and p.stat().st_size > 2:
                out.append((name, p))
        except OSError:
            pass
    return out


def migrated():
    """True once scripts/migrate_to_sqlite.py has written its marker row."""
    try:
        with read() as con:
            return bool(con.execute("SELECT 1 FROM schema_version WHERE note LIKE ?", (MIGRATION_NOTE + "%",)).fetchone())
    except Exception:
        return False


def legacy_problem():
    """None, or the sentence that says the old files are there and the migration has not been run. Production refuses to start on it; development warns."""
    old = legacy_files()
    if not old or migrated():
        return None
    names = ", ".join(str(p) for _n, p in old)
    return (f"Old state files exist ({names}) but they have not been migrated into {DB_PATH}. Back up data/, then run "
            "`.venv/bin/python scripts/migrate_to_sqlite.py --dry-run` and, if the counts look right, `.venv/bin/python scripts/migrate_to_sqlite.py`. "
            "Startup never migrates by itself.")
