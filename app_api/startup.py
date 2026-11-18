"""Production startup checks and the one-time, secret-free configuration log.

APP_ENV=production refuses to start (ProductionConfigError) when a setting is unsafe. Nothing here ever prints or logs a key, a
password or a full URL: secrets are reported only as "set" or "unset", the gateway only as its host name.
"""
import json
import logging
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

from app_api import config

ROOT = Path(__file__).resolve().parents[1]
log = logging.getLogger("anatovision.startup")


class ProductionConfigError(RuntimeError):
    """str(exc) lists every unsafe setting by variable NAME, with what to change. It never contains a value that could be a secret."""


def _env(name, default=""):
    return (os.environ.get(name) or default).strip()


def _truthy(name, default="0"):
    return _env(name, default).lower() in ("1", "true", "yes", "on")


def legacy_problem():
    """The old JSON state files exist and scripts/migrate_to_sqlite.py has not been run (marker missing). Startup never migrates by itself."""
    from src import appstate
    return appstate.legacy_problem()


def warn_legacy():
    """Development: a log WARNING (not a refusal) for the same condition. -> the sentence or None."""
    problem = legacy_problem()
    if problem and not config.production():
        configure_logging()
        log.warning(json.dumps({"event": "legacy_state_not_migrated", "detail": problem}))
    return problem


def demo_accounts():
    """The demo usernames (src/auth.DEMO_USERNAMES) that data/users.json still holds. Names only."""
    from src import auth
    users = auth.load_users()
    return [u for u in auth.DEMO_USERNAMES if u in users]


def gateway_host_problems():
    """BULLSAI_BASE_URL must be https and its host must be listed EXACTLY in BULLSAI_ALLOWED_HOSTS (comma separated host names, no scheme, no
    path). Nothing else is ever a gateway: a wrong URL in .env cannot send student questions to another server."""
    allowed = [h.strip().lower() for h in _env("BULLSAI_ALLOWED_HOSTS").split(",") if h.strip()]
    url = _env("BULLSAI_BASE_URL")
    if not allowed:
        return ["BULLSAI_ALLOWED_HOSTS must be set (comma-separated host names of the BullsAI gateway, for example gateway.example.edu)."]
    if not url:
        return []                                         # reported as "must be set" above
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return ["BULLSAI_BASE_URL is not a valid URL."]
    found = []
    if parsed.scheme != "https":
        found.append("BULLSAI_BASE_URL must use https.")
    if host not in allowed:
        found.append(f"The host of BULLSAI_BASE_URL ({host or 'none'}) is not in BULLSAI_ALLOWED_HOSTS (exact host match).")
    return found


def grader_problems():
    """The grading settings (src/grader.py): a model name must be a BullsAI model, and the mode words must be spelled right (a typo must not
    quietly switch grading off)."""
    from src import grader
    found = []
    for name, value in (("BULLSAI_GRADER_MODEL", grader.model()), ("BULLSAI_VERIFIER_MODEL", _env("BULLSAI_VERIFIER_MODEL", grader.DEFAULT_MODEL)),
                        ("GUIDE_JUDGE_MODEL", grader.guide_judge_model())):
        why = grader.model_problem(value)
        if why:
            found.append(f"{name} {why}. Only BullsAI models are allowed in production (no OpenAI, Anthropic or other API hosts).")
    for name, allowed in (("GRADER_MODE", grader.MODES), ("GRADER_ON_ERROR", grader.ON_ERRORS)):
        value = _env(name)
        if value and value.lower() not in allowed:
            found.append(f"{name} must be one of: {', '.join(allowed)} (or unset).")
    return found


def problems():
    """-> list of plain sentences, empty when the settings are fit for production. Only meaningful when APP_ENV=production."""
    load_dotenv(ROOT / ".env")
    found = []
    if _env("LLM_PROVIDER", "bullsai").lower() != "bullsai":
        found.append("LLM_PROVIDER must be bullsai (or unset). Only BullsAI is allowed in production.")
    if _env("QUIZ_LLM_PROVIDER", "bullsai").lower() != "bullsai":
        found.append("QUIZ_LLM_PROVIDER must be bullsai or unset. Only BullsAI is allowed in production.")
    if not _truthy("API_COOKIE_SECURE"):
        found.append("API_COOKIE_SECURE must be 1 (the session cookie must be Secure behind HTTPS).")
    if _env("ANATOVISION_DEMO", "1").lower() not in ("0", "false", "no", "off"):
        found.append("ANATOVISION_DEMO must be 0 (it defaults to 1, which shows the demo-login notice).")
    for name in ("BULLSAI_API_KEY", "BULLSAI_BASE_URL"):
        if not _env(name):
            found.append(f"{name} must be set.")
    found += gateway_host_problems()
    if _env("TAVILY_API_KEY") and not _truthy("WEB_FALLBACK_TAVILY_OK"):
        found.append("TAVILY_API_KEY must be unset (a new outside service). If it is approved, set WEB_FALLBACK_TAVILY_OK=1.")
    found += grader_problems()
    from src import publish_window
    found += publish_window.problems()
    legacy = legacy_problem()
    if legacy:
        found.append(legacy)
    demo = demo_accounts()
    if demo:
        found.append(f"the accounts still include the demo account(s): {', '.join(demo)}. Create the real professor first "
                     "(`NEW_PW=... python -m src.auth create-professor <username> --password-env NEW_PW`), then run "
                     "`python -m src.auth remove-demo` (see docs/DEPLOY.md).")
    return found


def check_production():
    """Raise ProductionConfigError when APP_ENV=production and a setting is unsafe. Does nothing in development."""
    if not config.production():
        return
    found = problems()
    if found:
        raise ProductionConfigError("Refusing to start with APP_ENV=production:\n  - " + "\n  - ".join(found)
                                    + "\nFix these environment variables (see docs/DEPLOY.md) and start again.")


def _host(url):
    try:
        return urlparse(url).hostname or "invalid"
    except ValueError:
        return "invalid"


def effective_config():
    """The settings in effect, safe to log: names and non-secret values; keys only as "set"/"unset"; the gateway only as its host."""
    from src import grader, llm, web_sources
    load_dotenv(ROOT / ".env")
    return {
        "app_env": _env("APP_ENV", "development").lower(),
        "llm_provider": llm.provider(),
        "quiz_llm_provider": _env("QUIZ_LLM_PROVIDER", "bullsai").lower(),
        "model": llm.default_model(),
        "rewrite_model": llm.rewrite_model(),
        "verifier_model": _env("BULLSAI_VERIFIER_MODEL", "openai/gpt-oss-120b"),
        "grader_mode": grader.mode(),
        "grader_model": grader.model(),
        "grader_on_error": grader.on_error(),
        "grader_timeout_s": grader.timeout_s(),
        "grader_max_regen": grader.max_regen(),
        "grader_prompt_version": grader.prompt_version(),
        "guide_judge_model": grader.guide_judge_model(),
        "gateway_host": _host(_env("BULLSAI_BASE_URL")),
        "gateway_allowed_hosts": [h.strip().lower() for h in _env("BULLSAI_ALLOWED_HOSTS").split(",") if h.strip()],
        "bullsai_api_key": "set" if _env("BULLSAI_API_KEY") else "unset",
        "tavily_api_key": "set" if _env("TAVILY_API_KEY") else "unset",
        "cookie_secure": _truthy("API_COOKIE_SECURE"),
        "demo": _env("ANATOVISION_DEMO", "1").lower() not in ("0", "false", "no", "off"),
        "login_ip_max": config.login_ip_limit(),
        "chat_retention_days": _env("CHAT_RETENTION_DAYS", "90"),
        "helper_cache_seconds": _env("HELPER_CACHE_SECONDS", "120"),
        "rerank": _env("RERANK", "on").lower(),
        "web_fallback": "on" if web_sources.web_fallback_on() else "off",
        "web_allow_wikipedia": _env("WEB_ALLOW_WIKIPEDIA", "on").lower(),
        "ready_check_gateway": _truthy("READY_CHECK_GATEWAY"),
        "api_timing_log": "on (records question text)" if _env("API_TIMING_LOG") else "off",
        "request_log": _env("REQUEST_LOG", "on").lower(),
    }


def configure_logging():
    """JSON lines on stdout for the anatovision.* loggers (once). uvicorn keeps its own access log."""
    base = logging.getLogger("anatovision")
    if getattr(base, "_configured", False):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    base.addHandler(handler)
    base.setLevel(logging.INFO)
    base.propagate = False
    base._configured = True


def log_config():
    """One line at startup with the effective, non-secret configuration."""
    configure_logging()
    log.info(json.dumps({"event": "startup_config", **effective_config()}, sort_keys=True))


def warn_workers():
    """More than one uvicorn worker is supported since Step 5B (ask progress, quiz and publish jobs, login throttles, rate limits, sessions and the index version are in
    SQLite), but two things are still PER WORKER, so a WARNING says so when WEB_CONCURRENCY (or UVICORN_WORKERS) asks for more than one. Returns the number asked for."""
    n = 1
    for name in ("WEB_CONCURRENCY", "UVICORN_WORKERS"):
        try:
            n = max(n, int(_env(name) or 1))
        except ValueError:
            pass
    if n > 1:
        configure_logging()
        log.warning(json.dumps({"event": "multiple_workers", "workers": n,
                                "per_worker": ["the gateway limiter and the ask gate: GATEWAY_MAX_INFLIGHT, QUIZ_MAX_INFLIGHT and ASK_MAX_CONCURRENT apply to EACH worker, so the "
                                               "totals are multiplied by the number of workers (divide them by it)",
                                               "the search index and the embedding model in memory: every worker loads its own copy (about one copy of RAM per worker) and "
                                               "reloads it within INDEX_CHECK_SECONDS of a publish"]}))
    return n
