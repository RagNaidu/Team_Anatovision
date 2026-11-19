"""Thumbs up / down on an answer: one row per (message, student) in app_state.db (table message_feedback). Setting a value again replaces it ("upsert");
"none" removes it. No text is stored here (a written comment goes through "Report a mistake", the student_report flag).

    set_value(user, message_id, value)     value "up" | "down" | "none"
    values_for(user, message_ids)          {message_id: "up" | "down"} for one student
    counts(days=None)                      {"up": n, "down": n} over all students (the last `days` days when given)
"""
from datetime import datetime, timedelta, timezone

from src import appstate

VALUES = ("up", "down", "none")


def set_value(user, message_id, value):
    if value not in VALUES:
        raise ValueError("value must be up, down or none")
    with appstate.txn() as con:
        if value == "none":
            con.execute("DELETE FROM message_feedback WHERE message_id = ? AND user_id = ?", (message_id, user))
        else:
            con.execute("INSERT INTO message_feedback (message_id, user_id, value, created_at) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT(message_id, user_id) DO UPDATE SET value = excluded.value, created_at = excluded.created_at",
                        (message_id, user, value, appstate.now_iso()))


def values_for(user, message_ids):
    ids = list(message_ids)
    if not ids:
        return {}
    with appstate.read() as con:
        marks = ",".join("?" * len(ids))
        rows = con.execute(f"SELECT message_id, value FROM message_feedback WHERE user_id = ? AND message_id IN ({marks})", [user, *ids]).fetchall()
    return {r["message_id"]: r["value"] for r in rows}


def counts(days=None):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds") if days else ""
    with appstate.read() as con:
        rows = con.execute("SELECT value, count(*) AS n FROM message_feedback WHERE created_at >= ? GROUP BY value", (since,)).fetchall()
    out = {"up": 0, "down": 0}
    out.update({r["value"]: r["n"] for r in rows})
    return out
