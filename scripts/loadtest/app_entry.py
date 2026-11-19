"""The real app (app_api.main:create_app) on a THROW-AWAY data folder, for the load test. Started by scripts/loadtest/run.py:

    LOADTEST_DIR=/tmp/... uvicorn scripts.loadtest.app_entry:app --workers N

Everything the app reads or writes under the repository's data/ and reports/ folders is redirected to $LOADTEST_DIR before create_app() runs: every Path constant of every
src/ and app_api/ module (all of them are imported first, so none is imported later with the real path), the ANATOVISION_* database paths come from the environment. If any
module still computed a path at call time from the repository root, the before/after manifest of data/ in the run would show it.
"""
import importlib
import os
import pkgutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
TMP = Path(os.environ["LOADTEST_DIR"]).resolve()
assert TMP != ROOT and ROOT not in TMP.parents, "LOADTEST_DIR must be outside the repository"
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


def import_everything():
    for pkg in ("src", "app_api"):
        mod = importlib.import_module(pkg)
        for m in pkgutil.walk_packages(mod.__path__, pkg + "."):
            if m.name == "app_api.main":                      # importing it calls create_app(): after the redirect
                continue
            try:
                importlib.import_module(m.name)
            except Exception:                                # an optional module (needs a missing package): nothing of ours depends on it
                pass


def redirect():
    n = 0
    for mod in list(sys.modules.values()):
        if not getattr(mod, "__name__", "").startswith(("src", "app_api")):
            continue
        for k, v in list(vars(mod).items()):
            if not isinstance(v, Path) or k.startswith("__"):
                continue
            for top in ("data", "reports"):
                try:
                    rel = v.relative_to(ROOT / top)
                except ValueError:
                    continue
                setattr(mod, k, TMP / "data" / top / rel if top == "reports" else TMP / "data" / rel)
                n += 1
    return n


import_everything()
redirect()
(TMP / "data" / "reports").mkdir(parents=True, exist_ok=True)
from app_api import main as _main      # noqa: E402  (create_app() runs here, on the redirected paths)

redirect()
app = _main.app
