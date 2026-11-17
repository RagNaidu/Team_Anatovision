"""An exact-match cache of the model's answer to a question, in its own SQLite file (data/answer_cache.db, WAL).

What is stored is the model's own JSON reply (before the app's citation repair and formatting, which run again on every use), and ONLY for an
answer that the grader marked "checked". There is no semantic or fuzzy matching: "left" and "right", "medial" and "lateral" differ by one word, so a
question must match after normalising case and spacing, and so must everything the answer rested on.

The key is a hash of: the answer mode, the normalised question, the lecture scope (what the student may open), the sorted ids of the retrieved
passages with a hash of each one's text AS THE MODEL SAW IT (so a published change to a note, a new verified fix or a new "under review" flag changes it),
the fact-check marks, the body type, the answer options, the answer model, the grader model, the grader prompt version and a hash of the answer prompt.
Never cached: a follow-up that used the chat history, a rewrite after the grader's feedback, answers with web text, answers with coverage gaps.
TTL ANSWER_CACHE_DAYS (7). ANSWER_CACHE=off turns it off. clear() runs when the notes are published (the changed text would miss anyway).
"""
import hashlib
import json
import os
import re
import time
from pathlib import Path

from dotenv import load_dotenv

from src import sqlite_util

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("ANATOVISION_ANSWER_CACHE_PATH") or ROOT / "data" / "answer_cache.db")
SCHEMA = "CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, created REAL NOT NULL, data TEXT NOT NULL);"


def enabled():
    load_dotenv(ROOT / ".env")
    return (os.environ.get("ANSWER_CACHE") or "on").strip().lower() not in ("off", "0", "false", "no")


def ttl_seconds():
    try:
        v = float(os.environ.get("ANSWER_CACHE_DAYS") or 7)
        return (v if v > 0 else 7) * 86400
    except ValueError:
        return 7 * 86400


def normalise(question):
    return re.sub(r"\s+", " ", (question or "").strip().lower())


def sha(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def make_key(*, mode, question, scope, passages, marks, body_type, options, model, grader_model, grader_prompt_version, system_prompt):
    """passages: [(id, text as the model saw it)]; marks: [(kind, id, object)]; options: a dict of the answer options (brief, list mode, ...)."""
    blob = json.dumps({
        "mode": mode, "q": normalise(question), "scope": "all" if scope is None else sorted(scope),
        "passages": sorted((str(i), sha(t)) for i, t in passages),
        "marks": sorted((k, str(i), sha(json.dumps(o, sort_keys=True, default=str))) for k, i, o in marks),
        "body": body_type or "", "options": options, "model": model, "grader": grader_model, "grader_v": grader_prompt_version,
        "system": sha(system_prompt)}, sort_keys=True, ensure_ascii=False)
    return sha(blob)


def _db():
    con = sqlite_util.connect(DB_PATH)
    sqlite_util.ensure_schema(con, DB_PATH, SCHEMA)
    return con


def get(key, now=None):
    now = time.time() if now is None else now
    try:
        con = _db()
        try:
            row = con.execute("SELECT created, data FROM answers WHERE key=?", (key,)).fetchone()
            if row is None:
                return None
            if now - row[0] > ttl_seconds():
                con.execute("DELETE FROM answers WHERE key=?", (key,))
                con.commit()
                return None
            return json.loads(row[1])
        finally:
            con.close()
    except Exception:
        return None


def put(key, data, now=None):
    now = time.time() if now is None else now
    try:
        con = _db()
        try:
            con.execute("INSERT OR REPLACE INTO answers (key, created, data) VALUES (?,?,?)", (key, now, json.dumps(data, ensure_ascii=False)))
            con.execute("DELETE FROM answers WHERE created < ?", (now - ttl_seconds(),))
            con.commit()
        finally:
            con.close()
    except Exception:
        pass


def clear():
    """Forget every cached answer (called when notes are published). Never raises."""
    try:
        con = _db()
        try:
            con.execute("DELETE FROM answers")
            con.commit()
        finally:
            con.close()
    except Exception:
        pass
