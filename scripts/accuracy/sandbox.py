"""A throw-away copy of the data the app reads, with every path redirected, so a real-gateway evaluation never touches the real data/ folder.

    box = sandbox.enter(tmp_dir)          # env + copy + redirect, BEFORE anything builds a runtime
    rt = box.runtime()                    # service.build_runtime() on the copy

What is copied: the resolved search index (Chroma writes to its sqlite file even on a read), data/processed (sections, OpenStax, guide chunks; not the slide images),
the guide map, flags and verified fixes, the fact-check reports and the question bank database (only to check an answer for exam-secure text). What is NOT copied: accounts,
chats, the question log, caches. The real data/ is only read; the run is checked with a SHA-256 manifest before and after (scripts/loadtest/manifest.py).
"""
import importlib
import os
import pkgutil
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# The configuration of every evaluation run. Caches OFF (an eval must measure the model, not a cache); web OFF (the production default, see docs/DEPLOY.md);
# low concurrency. The rest is the app's own default (reranker on, grader mode label, answer prompt a2, grader prompt g1).
RUN_ENV = {
    "ANSWER_CACHE": "off", "GRADER_CACHE_DAYS": "0", "HELPER_CACHE_SECONDS": "0",
    "GATEWAY_MAX_INFLIGHT": "4", "GATEWAY_DAILY_CALL_HARD_CAP": "2000",
    "WEB_FALLBACK": "off", "WEB_ALLOW_WIKIPEDIA": "off", "TAVILY_API_KEY": "",
    "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "ANATOVISION_DEMO": "0",
}
COPY_PROCESSED = ("sections.jsonl", "openstax_sections.jsonl", "openstax_url_check.json", "guide_chunks.jsonl", "guide_slides.jsonl", "guide_map_cache.json")
COPY_DATA = ("dissection_guides_map.json", "flags.jsonl", "verified_fixes.jsonl")


def set_env(tmp, extra=None):
    tmp = Path(tmp)
    env = dict(RUN_ENV)
    env.update({
        "ANATOVISION_APP_STATE_PATH": str(tmp / "data" / "app_state.db"), "ANATOVISION_USERS_PATH": str(tmp / "data" / "users.json"),
        "ANATOVISION_API_SESSIONS_PATH": str(tmp / "data" / "api_sessions.db"), "ANATOVISION_GATEWAY_USAGE_PATH": str(tmp / "data" / "gateway_usage.db"),
        "ANATOVISION_RATELIMIT_PATH": str(tmp / "data" / "ratelimit.db"), "ANATOVISION_ANSWER_CACHE_PATH": str(tmp / "data" / "answer_cache.db"),
        "ANATOVISION_CHATS_PATH": str(tmp / "data" / "chats.db"), "ANATOVISION_GUIDE_SESSIONS_PATH": str(tmp / "data" / "guide_sessions.db"),
        "ANATOVISION_MARKS_PATH": str(tmp / "data" / "guide_annotations.db"), "ANATOVISION_QUIZ_PATH": str(tmp / "data" / "quizzes.db"),
        "ANATOVISION_BANK_PATH": str(tmp / "data" / "question_bank" / "bank.db"),
    })
    env.update(extra or {})
    for k, v in env.items():
        os.environ[k] = v
    return env


def copy_data(tmp):
    """Copy what the pipeline reads into tmp/data (and the fact-check reports into tmp/data/reports). Returns the copy of the resolved index folder."""
    tmp = Path(tmp)
    data = ROOT / "data"
    live_index = (data / "index").resolve()
    dst_index = tmp / "data" / "index"
    if not dst_index.exists():
        shutil.copytree(live_index, dst_index)
    (tmp / "data" / "processed").mkdir(parents=True, exist_ok=True)
    for name in COPY_PROCESSED:
        if (data / "processed" / name).exists():
            shutil.copy2(data / "processed" / name, tmp / "data" / "processed" / name)
    for name in COPY_DATA:
        if (data / name).exists():
            shutil.copy2(data / name, tmp / "data" / name)
    (tmp / "data" / "reports").mkdir(parents=True, exist_ok=True)
    for p in (ROOT / "reports").glob("factcheck_*.json"):
        shutil.copy2(p, tmp / "data" / "reports" / p.name)
    bank = data / "question_bank" / "bank.db"
    if bank.exists():
        (tmp / "data" / "question_bank").mkdir(parents=True, exist_ok=True)
        shutil.copy2(bank, tmp / "data" / "question_bank" / "bank.db")
    return dst_index


def import_everything():
    mod = importlib.import_module("src")
    for m in pkgutil.walk_packages(mod.__path__, "src."):
        try:
            importlib.import_module(m.name)
        except Exception:
            pass


def redirect(tmp):
    """Point every Path constant of every src module that lives under the repository's data/ or reports/ at the copy. -> how many were changed."""
    tmp, n = Path(tmp), 0
    for mod in list(sys.modules.values()):
        if not getattr(mod, "__name__", "").startswith("src"):
            continue
        for k, v in list(vars(mod).items()):
            if not isinstance(v, Path) or k.startswith("__"):
                continue
            for top in ("data", "reports"):
                try:
                    rel = v.relative_to(ROOT / top)
                except ValueError:
                    continue
                setattr(mod, k, tmp / "data" / "reports" / rel if top == "reports" else tmp / "data" / rel)
                n += 1
    return n


class Box:
    def __init__(self, tmp):
        self.tmp = Path(tmp)

    def runtime(self):
        from src import service
        return service.build_runtime()


def enter(tmp, extra_env=None):
    tmp = Path(tmp).resolve()
    assert tmp != ROOT and ROOT not in tmp.parents, "the sandbox must live outside the repository"
    sys.path.insert(0, str(ROOT))
    tmp.mkdir(parents=True, exist_ok=True)
    set_env(tmp, extra_env)
    copy_data(tmp)
    import_everything()
    redirect(tmp)
    (tmp / "data" / "reports").mkdir(parents=True, exist_ok=True)
    return Box(tmp)


def git_sha():
    try:
        return subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def config_stamp(extra=None):
    """The configuration every run stores with its results (numbers and names only)."""
    import hashlib
    from datetime import date
    from src import grader, llm
    from src.modes import qa
    from src.retrieval import search
    live = ROOT / "data" / "index"
    h = hashlib.sha256()
    chunks = live.resolve() / "chunks.jsonl"
    with chunks.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    n_chunks = sum(1 for _ in chunks.open("rb"))
    stamp = {"git_sha": git_sha(), "index_version": os.readlink(live) if live.is_symlink() else "unversioned", "index_chunks": n_chunks,
             "index_chunks_sha256": h.hexdigest()[:16], "answer_model": llm.default_model(), "rewrite_model": llm.rewrite_model(),
             "grader_model": grader.model(), "answer_prompt_version": qa.ANSWER_PROMPT_VERSION, "grader_prompt_version": grader.prompt_version(),
             "min_cosine": search.MIN_COSINE, "top_k": search.TOP_K, "grader_mode": grader.mode(), "rerank": llm.rerank_enabled(),
             "answer_cache": os.environ.get("ANSWER_CACHE"), "grader_cache_days": os.environ.get("GRADER_CACHE_DAYS"),
             "helper_cache_seconds": os.environ.get("HELPER_CACHE_SECONDS"), "gateway_max_inflight": os.environ.get("GATEWAY_MAX_INFLIGHT"),
             "web_fallback": os.environ.get("WEB_FALLBACK"), "date": date.today().isoformat()}
    stamp.update(extra or {})
    return stamp
