"""Per-USER rate limits (not per IP), kept in SQLite so a restart does not reset them. Professors are exempt (the caller skips them).

    ratelimit.check(user, "ask")     raises RateLimited(retry_after) when the user is over a limit, writes nothing
    ratelimit.record(user, "ask")    counts one use

Limits (0 turns one off): RATE_ASK_PER_MIN 6, RATE_ASK_PER_HOUR 120, RATE_QUIZ_PER_HOUR 6, RATE_GUIDE_PER_MIN 10.
A limit is a count of uses inside a sliding window; retry_after is when the oldest use in that window leaves it.
"""
import math
import os
import time
from pathlib import Path

from dotenv import load_dotenv

from src import sqlite_util

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("ANATOVISION_RATELIMIT_PATH") or ROOT / "data" / "ratelimit.db")
LIMITS = {                            # key -> [(env name, default, window seconds)]
    "ask": [("RATE_ASK_PER_MIN", 6, 60), ("RATE_ASK_PER_HOUR", 120, 3600)],
    "quiz": [("RATE_QUIZ_PER_HOUR", 6, 3600)],
    "guide": [("RATE_GUIDE_PER_MIN", 10, 60)],
}
FRIENDLY = {"ask": "You are asking quickly. Please wait {n} seconds and ask again.",
            "quiz": "You have built several quizzes in the last hour. Please try again in {n} minutes.",
            "guide": "You are checking steps quickly. Please wait {n} seconds and try again."}
SCHEMA = "CREATE TABLE IF NOT EXISTS uses (user TEXT NOT NULL, key TEXT NOT NULL, ts REAL NOT NULL); CREATE INDEX IF NOT EXISTS uses_by ON uses (user, key, ts);"
KEEP_SECONDS = 7200


class RateLimited(Exception):
    def __init__(self, key, retry_after):
        super().__init__(key)
        self.key, self.retry_after = key, max(1, int(math.ceil(retry_after)))

    @property
    def message(self):
        n = self.retry_after if self.key != "quiz" else max(1, math.ceil(self.retry_after / 60))
        return FRIENDLY[self.key].format(n=n)


def _limits(key):
    load_dotenv(ROOT / ".env")
    out = []
    for name, default, window in LIMITS[key]:
        try:
            n = int(os.environ.get(name) or default)
        except ValueError:
            n = default
        if n > 0:
            out.append((n, window))
    return out


def _db():
    con = sqlite_util.connect(DB_PATH)
    sqlite_util.ensure_schema(con, DB_PATH, SCHEMA)
    return con


def check(user, key, now=None):
    now = time.time() if now is None else now
    limits = _limits(key)
    if not limits:
        return
    con = _db()
    try:
        worst = 0.0
        for n, window in limits:
            rows = [r[0] for r in con.execute("SELECT ts FROM uses WHERE user = ? AND key = ? AND ts > ? ORDER BY ts", (user, key, now - window))]
            if len(rows) >= n:
                worst = max(worst, rows[len(rows) - n] + window - now)       # the use whose leaving brings the count under the limit
        if worst > 0:
            raise RateLimited(key, worst)
    finally:
        con.close()


def record(user, key, now=None):
    now = time.time() if now is None else now
    con = _db()
    try:
        con.execute("INSERT INTO uses (user, key, ts) VALUES (?,?,?)", (user, key, now))
        con.execute("DELETE FROM uses WHERE ts < ?", (now - KEEP_SECONDS,))
        con.commit()
    finally:
        con.close()


def hit(user, key, now=None):
    """check then record (guide and quiz use it: nothing waits for them)."""
    check(user, key, now)
    record(user, key, now)
