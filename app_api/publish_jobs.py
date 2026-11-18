"""Publishing notes as a background job (like an upload): POST .../publish answers 202 {"job_id"} at once and the front end polls GET .../jobs/{job_id}.

State is in app_state.db (table publish_jobs), so any worker can answer a poll and a restart does not lose track: a job still "running" whose process is gone is
marked failed at startup. The work runs in a thread of the worker that accepted the request. Only one publish of a document runs at a time (409).
"""
import json
import os
import threading
import time
import uuid

from app_api.errors import ApiError
from src import appstate
from src import notes_manager as NM

KEEP_SECONDS = 24 * 3600
RESTART_MESSAGE = ("The server restarted while this was publishing. Check the document's versions and the notes list, then publish again if it is not live.")


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def start(user, doc_id, access, students):
    now, jid = time.time(), uuid.uuid4().hex[:16]
    with appstate.txn() as con:
        con.execute("DELETE FROM publish_jobs WHERE created < ?", (now - KEEP_SECONDS,))
        if con.execute("SELECT 1 FROM publish_jobs WHERE doc_id = ? AND status = 'running'", (doc_id,)).fetchone():
            raise ApiError(409, "This document is already being published. Wait for it to finish.")
        con.execute("INSERT INTO publish_jobs (job_id, doc_id, user, created, updated, status, step, pid) VALUES (?,?,?,?,?,'running','Starting',?)",
                    (jid, doc_id, user, now, now, os.getpid()))
    threading.Thread(target=_run, args=(jid, user, doc_id, access, students), daemon=True, name=f"publish-{jid}").start()
    return jid


def _step(jid):
    def on_step(text):
        try:
            with appstate.txn() as con:
                con.execute("UPDATE publish_jobs SET step = ?, updated = ? WHERE job_id = ?", (text, time.time(), jid))
        except Exception:
            pass
    return on_step


def _run(jid, user, doc_id, access, students):
    try:
        result = NM.publish(user, doc_id, access=access, students=students, on_step=_step(jid))
        outcome = ("done", json.dumps(result), None)
    except NM.ManagerError as exc:
        outcome = ("failed", None, json.dumps({"status": exc.status, "message": str(exc)}))
    except Exception:
        outcome = ("failed", None, json.dumps({"status": 500, "message": "Publishing hit an unexpected problem. Nothing was shown to students that was not already live. Try again."}))
    with appstate.txn() as con:
        con.execute("UPDATE publish_jobs SET status = ?, result = ?, error = ?, updated = ? WHERE job_id = ?", (*outcome, time.time(), jid))


def status(jid, user=None):
    with appstate.read() as con:
        row = con.execute("SELECT * FROM publish_jobs WHERE job_id = ?", (jid,)).fetchone()
    if row is None:
        raise ApiError(404, "That publish job was not found.")
    return {"done": row["status"] != "running", "step": row["step"], "result": json.loads(row["result"]) if row["result"] else None,
            "error": json.loads(row["error"]) if row["error"] else None}


def fail_interrupted():
    """At startup: running jobs whose process is gone become failed with a clear message. -> how many."""
    n = 0
    with appstate.txn() as con:
        for row in con.execute("SELECT job_id, pid FROM publish_jobs WHERE status = 'running'").fetchall():
            if row["pid"] and row["pid"] != os.getpid() and _alive(row["pid"]):
                continue
            if row["pid"] == os.getpid() and any(t.name == f"publish-{row['job_id']}" and t.is_alive() for t in threading.enumerate()):
                continue
            con.execute("UPDATE publish_jobs SET status = 'failed', error = ?, updated = ? WHERE job_id = ?",
                        (json.dumps({"status": 500, "message": RESTART_MESSAGE}), time.time(), row["job_id"]))
            n += 1
    return n
