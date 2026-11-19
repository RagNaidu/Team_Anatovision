"""Liveness, readiness and a tiny public meta document. None of them needs a session and none returns a secret.

GET /api/health  process is up (no database, no model, no file)
GET /api/ready   the search is loaded, every SQLite database opens, the index exists and there is at least one account. 503 otherwise.
                 READY_CHECK_GATEWAY=1 also asks the BullsAI gateway (2 s, result cached 60 s).
GET /api/meta    {"ask_status": true, "version": "...", "grader_mode": "off|label|block", "publish_window": null | {"window", "tz", "open"}}: what the front end may rely on (replaces probing /api/openapi.json)
"""
import os
import sqlite3
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app_api import config

router = APIRouter(tags=["system"])
GATEWAY_TIMEOUT = 2.0
GATEWAY_CACHE_SECONDS = 60
_gateway = {"at": 0.0, "ok": None}
_gateway_lock = threading.Lock()


def database_paths():
    """The SQLite files the API uses, read from the modules at call time (tests and the Notes manager may point them elsewhere)."""
    from src import appstate, chat_store, guide_marks, guide_store, notes_manager
    from src.qbank import store as bank
    from src.quiz import store as quiz
    return {"sessions": config.sessions_path(), "chats": chat_store.DB_PATH, "guide_sessions": guide_store.DB_PATH, "quizzes": quiz.DB_PATH,
            "guide_annotations": guide_marks.DB_PATH, "question_bank": bank.DB_PATH, "notes_manager": notes_manager.DB_PATH,
            "app_state": appstate.DB_PATH}


def _db_ok(path):
    """An existing file must open and answer a query; a missing one is fine (created on first use) if its folder can be written."""
    path = Path(path)
    try:
        if path.exists():
            con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
            try:
                con.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            finally:
                con.close()
            return True
        folder = path.parent
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        return os.access(folder, os.W_OK)
    except (sqlite3.Error, OSError):
        return False


def gateway_ok(runtime, now=None):
    """True/False/None (None = cannot be asked). One tiny request, at most once per 60 s; the model name is never returned."""
    now = time.time() if now is None else now
    with _gateway_lock:
        if _gateway["ok"] is not None and now - _gateway["at"] < GATEWAY_CACHE_SECONDS:
            return _gateway["ok"]
    client, model = getattr(runtime, "client", None), getattr(runtime, "model", "")
    if client is None:
        return None
    from src import llm
    try:
        ok = all(r["ok"] for r in llm.probe(client, [model], timeout=GATEWAY_TIMEOUT))
    except Exception:
        ok = False
    with _gateway_lock:
        _gateway.update(at=now, ok=ok)
    return ok


def readiness(app):
    from src import auth
    from src.retrieval import search
    rt = getattr(app.state, "runtime", None)
    checks = {"searcher": rt is not None and getattr(rt, "searcher", None) is not None,
              "databases": all(_db_ok(p) for p in database_paths().values()),
              "index": Path(search.CHUNKS_PATH).exists() and Path(search.CHROMA_DIR).exists(),
              "users": auth.has_users()}
    if os.environ.get("READY_CHECK_GATEWAY", "").strip().lower() in ("1", "true", "yes", "on") and checks["searcher"]:
        checks["gateway"] = bool(gateway_ok(rt))
    return checks


@router.get("/health")
async def health():
    """Process up. async def on purpose: it must answer even when the worker threads are all busy; it touches nothing."""
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request):
    checks = readiness(request.app)
    if all(checks.values()):
        return {"ready": True, "checks": checks}
    failed = ", ".join(k for k, v in checks.items() if not v)
    return JSONResponse({"error": f"Not ready: {failed}.", "ready": False, "checks": checks}, status_code=503)


VOICE_NOTE = ("Voice input uses your browser's own speech service (Chrome, Edge or Safari). Your browser's maker may process the audio; "
              "AnatoVision never receives or stores it, only the text you choose to send.")


@router.get("/meta")
async def meta():
    """What the backend offers and its public settings. No secrets (never a key, a host or a path)."""
    from src import chat_store, grader, maintenance, publish_window, web_sources
    w = publish_window.status()
    return {"ask_status": True, "version": config.VERSION, "grader_mode": grader.mode(),
            "publish_window": {"window": w["window"], "tz": w["tz"], "open": w["open"]} if w["window"] else None,
            "chat_retention_days": chat_store.retention_days(), "question_log_retention_days": int(maintenance.question_log_days()),
            "web_fallback": bool(web_sources.web_fallback_on()), "voice_note": VOICE_NOTE}
