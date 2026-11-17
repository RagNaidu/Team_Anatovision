"""The daily cleanup: nothing grows without limit.

    run_cleanup() -> {"chats", "guide_sessions", "quizzes", "question_log", "web_cache_files", "timing_log_lines"}  (how many were removed)

Runs at startup and then every 24 hours (app_api/main.py). Ages (all in days):
  CHAT_RETENTION_DAYS            chats, saved Guide sessions, quizzes (default 90)
  QUESTION_LOG_RETENTION_DAYS    the students' question log in app_state.db (default 90; 0 = keep everything)
  WEB_CACHE_DAYS                 files of data/web_cache/ by modification time (default 30)
  the API_TIMING_LOG file        lines older than WEB_CACHE_DAYS (it holds question text: delete it as soon as a measured session is over)
A failing step is logged (its name only) and never stops the others.
"""
import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("anatovision.startup")


def _days(name, default):
    try:
        v = float(os.environ.get(name) or default)
        return v if v >= 0 else default
    except ValueError:
        return default


def question_log_days():
    return _days("QUESTION_LOG_RETENTION_DAYS", 90)


def web_cache_days():
    return _days("WEB_CACHE_DAYS", 30) or 30


def prune_web_cache(days=None, now=None):
    """Delete cache files not modified for `days` days. -> how many."""
    from src import web_fallback
    days = web_cache_days() if days is None else days
    folder = Path(web_fallback.CACHE_DIR)
    if not folder.is_dir():
        return 0
    cutoff = (time.time() if now is None else now) - days * 86400
    n = 0
    for p in folder.iterdir():
        try:
            if p.is_file() and p.stat().st_mtime < cutoff:
                p.unlink()
                n += 1
        except OSError:
            pass
    return n


def prune_timing_log(days=None, now=None, path=None):
    """Drop lines of the API_TIMING_LOG file older than `days`. A line from before lines carried a timestamp is judged by the file's own age. -> lines removed."""
    path = path or os.environ.get("API_TIMING_LOG")
    if not path or not Path(path).is_file():
        return 0
    days = web_cache_days() if days is None else days
    now = time.time() if now is None else now
    cutoff = now - days * 86400
    p = Path(path)
    file_old = p.stat().st_mtime < cutoff
    keep, dropped = [], 0
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            ts = json.loads(line).get("ts")
        except ValueError:
            ts = None
        old = (ts < cutoff) if isinstance(ts, (int, float)) else file_old
        if old:
            dropped += 1
        else:
            keep.append(line)
    if dropped:
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text("".join(line + "\n" for line in keep), encoding="utf-8")
        tmp.replace(p)
    return dropped


def run_cleanup(now=None):
    from src import chat_store, guide_store, usage
    from src.quiz import store as quiz_store
    out = {}
    for name, fn in (("chats", lambda: chat_store.ChatStore().purge()), ("guide_sessions", lambda: guide_store.GuideStore().purge()),
                     ("quizzes", lambda: quiz_store.QuizStore().purge()), ("question_log", lambda: usage.prune_log(question_log_days())),
                     ("web_cache_files", lambda: prune_web_cache(now=now)), ("timing_log_lines", lambda: prune_timing_log(now=now))):
        try:
            out[name] = fn()
        except Exception as exc:
            out[name] = 0
            log.warning(json.dumps({"event": "cleanup_failed", "step": name, "error": type(exc).__name__}))
    log.info(json.dumps({"event": "cleanup", **out}))
    return out
