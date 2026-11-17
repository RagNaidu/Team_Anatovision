"""Small shared files for the UI: settings (spending cap, defaults) and the question/usage log.

  data/settings.json       {"spending_cap_usd": 2.0, "default_brief": true}
  data/question_log.jsonl  one line per question or guide step: who, what, how it was answered, cost, and a `kind`:
                             chat_answer       a student's Q&A question
                             guide_step        a student's Guide description check
                             guide_peek        a student pressed "Show the notes" before describing (no model call)
                             professor_preview a question or Guide step a professor ran while previewing as a student
                             factcheck         a paid fact-check run by the professor
                           Preview and fact-check lines are never counted as student usage.
                           Questions the notes could not answer (answered_from_notes == false) show the gaps in the notes.
Both are in the database data/app_state.db (src/appstate.py); the old JSON files are only read by scripts/migrate_to_sqlite.py. Student questions are stored here
(pruned after QUESTION_LOG_RETENTION_DAYS): see README for the privacy note.
"""
import json
from collections import Counter

from src import appstate
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS_PATH = ROOT / "data" / "settings.json"                # the OLD files: only scripts/migrate_to_sqlite.py reads them
QUESTION_LOG_PATH = ROOT / "data" / "question_log.jsonl"
DEFAULT_SETTINGS = {"spending_cap_usd": 2.0, "default_brief": True}


def load_settings():
    with appstate.read() as con:
        saved = appstate.settings_all(con)
    return {**DEFAULT_SETTINGS, **{k: v for k, v in saved.items() if k in DEFAULT_SETTINGS}}


def save_settings(**changes):
    with appstate.txn() as con:                       # read-modify-write in one transaction: two professors saving different settings keep both
        saved = appstate.settings_all(con)
        settings = {**DEFAULT_SETTINGS, **{k: v for k, v in saved.items() if k in DEFAULT_SETTINGS}, **{k: v for k, v in changes.items() if k in DEFAULT_SETTINGS}}
        if not (isinstance(settings["spending_cap_usd"], (int, float)) and settings["spending_cap_usd"] >= 0):
            raise ValueError("the spending cap must be a number of dollars, 0 or more")
        for k in DEFAULT_SETTINGS:
            appstate.settings_put(con, k, settings[k])
    return settings


def log_event(entry):
    """Append one row to the question log (never raises: logging must not break an answer)."""
    entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}
    try:
        with appstate.txn() as con:
            appstate.log_insert(con, entry)
    except Exception:
        pass


def read_log(since=None):
    """Every logged entry, oldest first (`since`: an ISO timestamp, only entries from then on)."""
    with appstate.read() as con:
        return appstate.log_all(con, since)


def prune_log(days, now=None):
    """Delete log rows older than `days` days. -> how many were deleted. days <= 0 keeps everything."""
    if not days or days <= 0:
        return 0
    cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=days)).isoformat(timespec="seconds")
    with appstate.txn() as con:
        return con.execute("DELETE FROM question_log WHERE ts < ?", (cutoff,)).rowcount


KINDS = ("chat_answer", "guide_step", "guide_peek", "professor_preview", "factcheck")


def kind_of(entry):
    """The kind of a log line. Lines written before `kind` existed are classified from `mode`; a preview used to be logged
    with the user name 'preview'."""
    if entry.get("kind") in KINDS:
        return entry["kind"]
    if entry.get("mode") == "factcheck":
        return "factcheck"
    if entry.get("user") == "preview":
        return "professor_preview"
    return "guide_step" if entry.get("mode") == "guide" else "chat_answer"


def summary(entries=None):
    """-> counts and costs split by kind, so chat answers, Guide steps and professor previews are never mixed:
      chat       {questions, cost, top_lectures, unanswered, web (answers from the trusted web), term (term lookups)}   students' Q&A
      guide      {steps, cost}                                    students' Guide checks
      preview    {questions, guide_steps, cost}                   professor previews (not student usage)
      factcheck  {runs, cost}
      cost_total, cost_by_day (all kinds), cost_today helper keys
    """
    entries = read_log() if entries is None else entries
    by_kind = {k: [e for e in entries if kind_of(e) == k] for k in KINDS}
    cost = lambda es: sum(e.get("cost") or 0.0 for e in es)
    by_day = Counter()
    for e in entries:
        by_day[e["ts"][:10]] += e.get("cost") or 0.0
    by_day_kind = {}
    for e in entries:
        k = {"chat_answer": "Student chat", "guide_step": "Student Guide", "guide_peek": "Student Guide", "professor_preview": "Professor preview",
             "factcheck": "Fact-check"}[kind_of(e)]
        day = by_day_kind.setdefault(e["ts"][:10], {})
        day[k] = day.get(k, 0.0) + (e.get("cost") or 0.0)
    chat, preview = by_kind["chat_answer"], by_kind["professor_preview"]
    return {
        "chat": {"questions": len(chat), "cost": cost(chat),
                 "web": [e for e in chat if e.get("web")], "term": sum(e.get("answer_mode") == "term" for e in chat),
                 "top_lectures": Counter(lec for e in chat for lec in e.get("lectures", [])).most_common(10),
                 "unanswered": [e for e in chat if not e.get("answered_from_notes")]},
        "guide": {"steps": len(by_kind["guide_step"]), "cost": cost(by_kind["guide_step"]), "peeks": len(by_kind["guide_peek"])},
        "preview": {"questions": sum(e.get("mode") == "qa" for e in preview),
                    "guide_steps": sum(e.get("mode") == "guide" for e in preview), "cost": cost(preview)},
        "factcheck": {"runs": len(by_kind["factcheck"]), "cost": cost(by_kind["factcheck"])},
        "cost_total": cost(entries), "cost_by_day": dict(sorted(by_day.items())), "cost_by_day_kind": dict(sorted(by_day_kind.items())),
    }
