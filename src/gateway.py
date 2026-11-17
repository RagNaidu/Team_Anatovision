"""Everything that calls the BullsAI gateway goes through here: ONE limiter for the whole process, a whole-question deadline, and a daily call counter.

    with gateway.slot(kind):            # held only while one HTTP request is in flight (llm.complete, llm.rerank); not while backing off
    with gateway.use_kind("quiz"):      # which class of work the calls inside belong to (a contextvar; default "ask")
    with gateway.use_user("alice"):     # who the calls are counted for
    with gateway.question_deadline():   # ASK_TOTAL_DEADLINE_S for the optional steps of one question (grading, rewrite)

Priority when the gateway is full: ask (and its grader) first, then guide, then quiz and notes. Quiz and notes work together can hold at most
QUIZ_MAX_INFLIGHT slots, so a quiz build can never fill the gateway. A call that cannot get a slot within GATEWAY_QUEUE_TIMEOUT_S raises
GatewayBusy (the API turns it into 503 busy). It works from plain threads: the pipeline is synchronous.

Env: GATEWAY_MAX_INFLIGHT (8), QUIZ_MAX_INFLIGHT (2), GATEWAY_QUEUE_TIMEOUT_S (15), ASK_TOTAL_DEADLINE_S (45), ASK_HARD_DEADLINE_S (75),
GATEWAY_DAILY_CALL_SOFT_CAP (unset: no warning), GATEWAY_DAILY_CALL_HARD_CAP (unset: off; when reached, quiz and notes calls stop, ask and guide keep working).
"""
import contextvars
import heapq
import itertools
import json
import logging
import os
import threading
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from src import sqlite_util

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("ANATOVISION_GATEWAY_USAGE_PATH") or ROOT / "data" / "gateway_usage.db")
log = logging.getLogger("anatovision.gateway")

PRIORITY = {"ask": 0, "guide": 1, "quiz": 2, "notes": 2}
BACKGROUND = ("quiz", "notes")           # share the QUIZ_MAX_INFLIGHT cap
BUSY_MESSAGE = "Lots of students are asking right now. Trying again in a few seconds."
RETRY_AFTER_SECONDS = 10
FLUSH_SECONDS = 2.0


class GatewayBusy(Exception):
    """No gateway slot (or admission place) became free in time. Not an LLMError on purpose: the API answers 503 busy instead of a failed answer."""
    code = "busy"
    message = BUSY_MESSAGE


class HardDeadline(GatewayBusy):
    """The whole ask request (the answer path included) ran past ASK_HARD_DEADLINE_S. Same 503 "busy" shape, different words."""
    message = "This is taking longer than usual. Please try again."


class DailyLimit(GatewayBusy):
    """GATEWAY_DAILY_CALL_HARD_CAP is reached: quiz and notes calls stop for today (ask and guide keep working)."""
    code = "daily_limit"
    message = "Quiz building is paused for today. Questions and the Guide still work."


def _env(name, default=""):
    load_dotenv(ROOT / ".env")
    return (os.environ.get(name) or default).strip()


def _num(name, default, cast=float, minimum=0):
    try:
        v = cast(_env(name))
        return v if v > minimum else default
    except ValueError:
        return default


def max_inflight():
    return _num("GATEWAY_MAX_INFLIGHT", 8, int)


def quiz_max_inflight():
    return _num("QUIZ_MAX_INFLIGHT", 2, int)


def queue_timeout():
    return _num("GATEWAY_QUEUE_TIMEOUT_S", 15.0)


def total_deadline_seconds():
    return _num("ASK_TOTAL_DEADLINE_S", 45.0)


def ask_hard_deadline():
    """ASK_HARD_DEADLINE_S (default 75): the cap on the WHOLE ask request. nginx's read timeout must be higher (90 s), the front end's abort lower (about 85 s)."""
    return _num("ASK_HARD_DEADLINE_S", 75.0)


def _cap(name):
    return _num(name, 0, int)


# ---- context: which kind of work, which user, which deadline --------------------------------------------------------------------
_kind = contextvars.ContextVar("gateway_kind", default="ask")
_user = contextvars.ContextVar("gateway_user", default="")
_deadline = contextvars.ContextVar("gateway_deadline", default=None)       # absolute time.monotonic() value
_enforce = contextvars.ContextVar("gateway_enforce", default=False)


@contextmanager
def use_kind(kind):
    token = _kind.set(kind if kind in PRIORITY else "ask")
    try:
        yield
    finally:
        _kind.reset(token)


@contextmanager
def use_user(user):
    token = _user.set(user or "")
    try:
        yield
    finally:
        _user.reset(token)


def current_kind():
    return _kind.get()


def in_kind(kind, fn):
    """fn wrapped so that, when a pool thread runs it, its gateway requests belong to `kind` and are counted for the user who wrapped it
    (a worker thread does not inherit contextvars). Safe to call from many threads at once."""
    user = _user.get()

    def run(*a, **k):
        with use_kind(kind), use_user(user):
            return fn(*a, **k)
    return run


@contextmanager
def question_deadline(seconds=None):
    """Start the clock of one question (default ASK_TOTAL_DEADLINE_S). The optional steps (grader, rewrite) read remaining() and stop in time."""
    token = _deadline.set(time.monotonic() + (total_deadline_seconds() if seconds is None else seconds))
    try:
        yield
    finally:
        _deadline.reset(token)


def remaining():
    """Seconds left of the question's deadline, or None when no deadline is running."""
    d = _deadline.get()
    return None if d is None else d - time.monotonic()


@contextmanager
def enforced():
    """Inside this block a call may not run past the question's deadline: its wait for a slot and its read timeout are cut to what is left."""
    token = _enforce.set(True)
    try:
        yield
    finally:
        _enforce.reset(token)


def is_enforced():
    return _enforce.get()


# ---- the limiter ----------------------------------------------------------------------------------------------------------------
class Limiter:
    def __init__(self, total, background):
        self.total, self.background = max(1, total), max(1, background)
        self.cond = threading.Condition()
        self.inflight = self.bg_inflight = 0
        self.waiting = []                                   # heap of (priority, seq, kind, ticket)
        self.seq = itertools.count()
        self.granted_order = []                             # tests: the kinds in the order slots were granted

    def _next(self):
        """The waiter that should get the next free slot: the best (priority, arrival) among those allowed to run now."""
        best = None
        for entry in self.waiting:
            if entry[2] in BACKGROUND and self.bg_inflight >= self.background:
                continue
            if best is None or entry[:2] < best[:2]:
                best = entry
        return best

    def acquire(self, kind, timeout):
        entry = (PRIORITY.get(kind, 0), next(self.seq), kind, object())
        end = time.monotonic() + timeout
        with self.cond:
            self.waiting.append(entry)
            try:
                while True:
                    if self.inflight < self.total and self._next() is entry:
                        self.inflight += 1
                        if kind in BACKGROUND:
                            self.bg_inflight += 1
                        self.granted_order.append(kind)
                        return
                    left = end - time.monotonic()
                    if left <= 0:
                        raise GatewayBusy()
                    self.cond.wait(left)
            finally:
                self.waiting.remove(entry)
                self.cond.notify_all()                      # the waiter behind this one may be next now

    def release(self, kind):
        with self.cond:
            self.inflight -= 1
            if kind in BACKGROUND:
                self.bg_inflight -= 1
            self.cond.notify_all()

    def stats(self):
        with self.cond:
            return {"inflight": self.inflight, "background_inflight": self.bg_inflight, "waiting": len(self.waiting),
                    "total": self.total, "background_cap": self.background}


_limiter = None
_limiter_lock = threading.Lock()


def limiter():
    global _limiter
    with _limiter_lock:
        if _limiter is None:
            _limiter = Limiter(max_inflight(), quiz_max_inflight())
        return _limiter


def reset(total=None, background=None):
    """Replace the process limiter (tests, and a changed GATEWAY_MAX_INFLIGHT). Also forgets the daily counter's memory."""
    global _limiter
    with _limiter_lock:
        _limiter = Limiter(total or max_inflight(), background or quiz_max_inflight())
    with _pending_lock:
        _pending.clear()
        _total.update(day="", n=0)
        _warned.clear()
    return _limiter


@contextmanager
def slot(kind=None, user=None):
    """One gateway request in flight. Raises GatewayBusy when no slot is free within GATEWAY_QUEUE_TIMEOUT_S (less, if the question's
    deadline is enforced), DailyLimit for quiz/notes work after the hard cap. Counts the call for the daily counter."""
    kind = kind or current_kind()
    timeout = queue_timeout()
    if is_enforced() and remaining() is not None:
        timeout = max(0.0, min(timeout, remaining()))
    if kind in BACKGROUND and hard_cap_reached():
        raise DailyLimit()
    lim = limiter()
    lim.acquire(kind, timeout)
    try:
        record_call(user if user is not None else _user.get())
        yield
    finally:
        lim.release(kind)


# ---- the daily call counter ------------------------------------------------------------------------------------------------------
_pending = {}                  # (day, user) -> calls not yet written
_pending_lock = threading.Lock()
_flushed_at = [0.0]
_total = {"day": "", "n": 0}      # calls counted today by this process plus what the database already held when the day began
_warned = set()


def _today():
    return date.today().isoformat()


def _db():
    con = sqlite_util.connect(DB_PATH)
    sqlite_util.ensure_schema(con, DB_PATH, "CREATE TABLE IF NOT EXISTS gateway_calls (day TEXT NOT NULL, user TEXT NOT NULL, calls INTEGER NOT NULL, "
                                            "PRIMARY KEY (day, user));")
    return con


def _count_today():
    """Today's total from memory; at the first use of a day it starts from the database (so a restart does not reset it)."""
    day = _today()
    with _pending_lock:
        if _total["day"] == day:
            return _total["n"]
    base = _db_counts(day)                                   # read outside the lock
    with _pending_lock:
        if _total["day"] != day:
            _total["day"], _total["n"] = day, sum(base.values()) + sum(n for (d, _u), n in _pending.items() if d == day)
        return _total["n"]


def record_call(user=""):
    day = _today()
    _count_today()
    with _pending_lock:
        _pending[(day, user or "")] = _pending.get((day, user or ""), 0) + 1
        _total["n"] += 1
        n = _total["n"]
        due = time.monotonic() - _flushed_at[0] >= FLUSH_SECONDS
    if due:
        flush()
    soft = _cap("GATEWAY_DAILY_CALL_SOFT_CAP")
    if soft and n >= soft and (day, "soft") not in _warned:
        _warned.add((day, "soft"))
        log.warning(json.dumps({"event": "gateway_daily_soft_cap_reached", "calls": n, "soft_cap": soft}))


def flush():
    """Write the counted calls to SQLite (called every few seconds by whoever counts, and at shutdown). Never raises."""
    with _pending_lock:
        batch = dict(_pending)
        _pending.clear()
        _flushed_at[0] = time.monotonic()
    if not batch:
        return
    try:
        con = _db()
        try:
            for (day, user), n in batch.items():
                con.execute("INSERT INTO gateway_calls (day, user, calls) VALUES (?,?,?) ON CONFLICT(day, user) DO UPDATE SET calls = calls + excluded.calls",
                            (day, user, n))
            con.commit()
        finally:
            con.close()
    except Exception:
        with _pending_lock:                                  # keep the counts for the next flush
            for k, n in batch.items():
                _pending[k] = _pending.get(k, 0) + n


def _db_counts(day):
    counts = {}
    try:
        con = _db()
        try:
            for user, n in con.execute("SELECT user, calls FROM gateway_calls WHERE day = ?", (day,)):
                counts[user] = counts.get(user, 0) + n
        finally:
            con.close()
    except Exception:
        pass
    return counts


def calls_today(by_user=False):
    """Calls counted today. by_user=True -> {user: calls} (the database plus what is not flushed yet)."""
    if not by_user:
        return _count_today()
    day = _today()
    counts = _db_counts(day)
    with _pending_lock:
        for (d, user), n in _pending.items():
            if d == day:
                counts[user] = counts.get(user, 0) + n
    return counts


def hard_cap_reached():
    cap = _cap("GATEWAY_DAILY_CALL_HARD_CAP")
    return bool(cap) and calls_today() >= cap


def usage_summary():
    """For the professor's stats: today's calls and the caps (0 = not set)."""
    return {"calls_today": calls_today(), "soft_cap": _cap("GATEWAY_DAILY_CALL_SOFT_CAP"), "hard_cap": _cap("GATEWAY_DAILY_CALL_HARD_CAP")}
