"""AnatoVision JSON API.   Run:  .venv/bin/uvicorn app_api.main:app --port 8000      (docs/api_dev.md)

The contract is docs/api_contract.md; docs/openapi.json is exported from this app by scripts/export_openapi.py.
"""
import asyncio
import json
import logging
import os
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from app_api import config, errors, requestlog, startup  # noqa: E402
from app_api.routers import admin, ask, auth, bank, chats, guide, guide_admin, notes, quiz, system  # noqa: E402

UNSAFE = ("POST", "PUT", "PATCH", "DELETE")


def warm(app):
    """Load the index and the embedding model in the background so the first question is not slow. Failure is left for the first request."""
    try:
        from app_api import deps
        from src import service
        if getattr(app.state, "runtime", None) is None:
            with deps._runtime_lock:
                if getattr(app.state, "runtime", None) is None:
                    app.state.runtime = service.build_runtime()
    except Exception:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    from src import auth as users, chat_store, guide_store
    from src.quiz import store as quiz_store
    from src import ttlcache
    try:
        ttlcache.configure(int(os.environ.get("HELPER_CACHE_SECONDS", "120")))       # identical rewrite/rerank calls within 2 minutes are not repeated
    except ValueError:
        ttlcache.configure(120)
    startup.log_config()
    startup.warn_workers()
    startup.warn_legacy()
    from app_api import admission
    app.state.thread_tokens = admission.configure_threads()      # ASK_MAX_CONCURRENT + 32 worker threads: light endpoints always have threads
    users.ensure_seed()                                    # development: demo accounts, passwords printed once. production: see src/auth.ensure_seed
    if config.production() or (os.environ.get("INDEX_VERSIONING") or "").strip().lower() in ("1", "on", "true", "yes"):
        try:                                               # data/index becomes v1 + the pointer once, while nothing is being served (see src/index_versions.py)
            from src import index_versions
            from src.retrieval import index as IDX
            index_versions.ensure_layout(IDX.INDEX_DIR)
        except Exception as exc:
            logging.getLogger("anatovision.startup").warning(json.dumps({"event": "index_layout_failed", "error": type(exc).__name__}))
    try:
        from src import notes_manager
        with notes_manager.db():                           # the notes manager's schema is created here once, not on every connection
            pass
    except Exception as exc:
        logging.getLogger("anatovision.startup").warning(json.dumps({"event": "notes_schema_failed", "error": type(exc).__name__}))
    try:                                                   # a quiz build that a restart cut off is marked failed (with a clear message), not left "running"
        from app_api.routers import quiz as quiz_router
        quiz_router.Jobs().fail_interrupted()
        from app_api import publish_jobs
        publish_jobs.fail_interrupted()
    except Exception as exc:
        logging.getLogger("anatovision.startup").warning(json.dumps({"event": "quiz_jobs_cleanup_failed", "error": type(exc).__name__}))
    cleaner = asyncio.create_task(_session_cleanup(app))
    from src import maintenance
    from starlette.concurrency import run_in_threadpool
    await run_in_threadpool(maintenance.run_cleanup)       # chats, guide sessions, quizzes, question log, web cache, timing log: once now ...
    daily = asyncio.create_task(_daily_cleanup())          # ... and then every 24 hours   # expired sessions are deleted at startup and then once an hour, not on every login
    if getattr(app.state, "warm_runtime", True):
        threading.Thread(target=warm, args=(app,), daemon=True, name="warm-runtime").start()
    yield
    cleaner.cancel()
    daily.cancel()
    from src import gateway
    gateway.flush()                                        # the daily call counter's last few seconds
    ttlcache.configure(0)


SESSION_CLEANUP_SECONDS = 3600


DAILY_CLEANUP_SECONDS = 24 * 3600


async def _daily_cleanup():
    from src import maintenance
    from starlette.concurrency import run_in_threadpool
    while True:
        await asyncio.sleep(DAILY_CLEANUP_SECONDS)
        await run_in_threadpool(maintenance.run_cleanup)


async def _session_cleanup(app):
    from app_api import deps
    from starlette.concurrency import run_in_threadpool
    while True:
        try:
            store = getattr(app.state, "sessions", None)
            if store is None:
                store = app.state.sessions = deps.SessionStore()
            await run_in_threadpool(store.purge_expired)
        except Exception as exc:
            logging.getLogger("anatovision.startup").warning(json.dumps({"event": "session_cleanup_failed", "error": type(exc).__name__}))
        await asyncio.sleep(SESSION_CLEANUP_SECONDS)


def _hook_reload(app):
    """After a Notes-manager swap the running search must read the new index; it keeps the loaded embedding model."""
    from src import notes_manager as NM
    from src.modes import qa
    from src.retrieval.search import Searcher

    def reload():
        rt = getattr(app.state, "runtime", None)
        old = getattr(rt, "searcher", None)
        if old is None or not hasattr(old, "_model"):
            return
        from src import service
        service.reload_searcher(rt)                      # this worker reloads at once; the others notice the new index version within INDEX_CHECK_SECONDS
        try:
            from src import appstate
            rt.index_seen = appstate.counter("index")
        except Exception:
            pass

    NM.RELOAD = [reload]
    NM.MODEL_PROVIDER = lambda: getattr(getattr(getattr(app.state, "runtime", None), "searcher", None), "_model", None)


def create_app(warm_runtime=True):
    startup.check_production()                             # APP_ENV=production: refuse to start on an unsafe setting (raises with a clear message)
    hidden = config.production()                           # no /api/docs or /api/openapi.json in production
    app = FastAPI(title="AnatoVision API", version=config.VERSION, lifespan=lifespan,
                  docs_url=None if hidden else "/api/docs", openapi_url=None if hidden else "/api/openapi.json",
                  redoc_url=None, description="See docs/api_contract.md. Errors are always {\"error\": string}.")
    app.state.warm_runtime = warm_runtime
    errors.install(app)

    allowed_origins = [config.DEV_ORIGIN] if config.development() else []
    if allowed_origins:
        app.add_middleware(CORSMiddleware, allow_origins=allowed_origins, allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                           allow_headers=["Content-Type"])

    @app.middleware("http")
    async def same_site_only(request: Request, call_next):
        """Writes must come from this site (or the dev server): a browser sends Origin on cross-site requests, and the cookie is SameSite=Lax too."""
        origin = request.headers.get("origin")
        if request.method in UNSAFE and origin and origin not in allowed_origins and urlparse(origin).netloc != request.headers.get("host"):
            return errors.respond(403, "That request came from another site, so it was not accepted.", request)
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    app.add_middleware(requestlog.RequestLogMiddleware)       # added last = outermost of ours: it times everything and tags every response
    _hook_reload(app)
    for module in (system, auth, chats, ask, guide, quiz, admin, notes, bank, guide_admin):
        app.include_router(module.router, prefix="/api")
    return app


app = create_app()
