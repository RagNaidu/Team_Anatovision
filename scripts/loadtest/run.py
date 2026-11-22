"""One-command load test runner.   .venv/bin/python -m scripts.loadtest.run <profile> [--workers N] [--set KEY=VALUE ...] [--name label] [--fake-set key=value ...]

Starts the fake BullsAI, builds a throw-away data folder (the synthetic course + a real index), starts the REAL app with uvicorn on it (1 or N workers), creates ~120 student
accounts through the real roster-import endpoints, runs Locust (students + 2 professors), polls /api/health and /api/ready every second, samples memory / file descriptors /
threads every 30 s, injects failures on a timetable, stops everything, and writes the raw results under eval/loadtests/<profile>_<time>/ plus summary.json (analyze.py).

Profiles: smoke A B C D E1 E2 E3 E4 E5 F cache   (see PROFILES below and docs/LOAD_TEST.md). Nothing here touches the repository's data/: the SHA-256 manifest is checked by
scripts/loadtest/manifest.py before and after a whole session.
"""
import argparse
import csv
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
PY = str(ROOT / ".venv" / "bin" / "python")
BASE = Path("/tmp/anatovision-loadtest")
RESULTS = ROOT / "eval" / "loadtests"
N_STUDENTS = 120

# profile -> dict(scenario letter, seconds, workers, env overrides for the app, fake settings, timeline [(offset_s, action, arg)])
PROFILES = {
    "smoke": dict(scenario="smoke", seconds=70),
    "A": dict(scenario="A", seconds=1080),
    "A10": dict(scenario="A10", seconds=780),                                    # Step 9-D: 100 students, ramp 3 min + 10 min steady (the Docker benchmark)
    "B": dict(scenario="B", seconds=1000),
    "C": dict(scenario="C", seconds=600, students=240),
    "C400": dict(scenario="C400", seconds=720, students=440),                   # 4x the class: where does the recommended setting degrade, and how
    "D": dict(scenario="D", seconds=1980),
    "E1": dict(scenario="E", seconds=480, timeline=[(180, "fake", {"force_429_for": 60})]),
    "E2": dict(scenario="E", seconds=480, timeline=[(180, "fake", {"grader_down": True}), (300, "fake", {"grader_down": False})]),
    "E3": dict(scenario="E", seconds=540, timeline=[(180, "fake", {"answer_p95": 40.0}), (360, "fake", {"answer_p95": 15.0})]),
    "E4": dict(scenario="E", seconds=480, timeline=[(180, "fake", {"down_for": 60})]),
    "E5": dict(scenario="E", seconds=480, timeline=[(180, "sigterm", None), (190, "restart", None)]),
    "F": dict(scenario="F", seconds=720, fake_profile="pessimistic"),
    "cache": dict(scenario="cache", seconds=240, env={"ANSWER_CACHE": "on", "GRADER_CACHE_DAYS": "7", "HELPER_CACHE_SECONDS": "120"}),
    "S": dict(scenario="S", seconds=240),                       # a short steady run (60 students) for comparing settings: cache off, caps, workers
}


def footprint_bytes(pid):
    """The process's physical footprint (compressed pages included) from macOS `footprint`; on Linux the USS from /proc via psutil. None if neither is available.
    (RSS alone is not usable on macOS: compressed pages drop out of it, so it swings by hundreds of MB without any leak.)"""
    import re
    try:
        out = subprocess.run(["footprint", str(pid)], capture_output=True, text=True, timeout=10).stdout
        m = re.search(r"Footprint:\s+([\d.]+)\s*(B|KB|MB|GB)", out)
        if m:
            return int(float(m.group(1)) * {"B": 1, "KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30}[m.group(2)])
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        import psutil
        return psutil.Process(pid).memory_full_info().uss
    except Exception:
        return None


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def http(method, url, body=None, headers=None, timeout=10):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


class Session:
    def __init__(self, name, profile, workers, env_over, fake_over, label=""):
        spec = PROFILES[profile]
        self.profile, self.spec, self.workers = profile, spec, workers
        self.stamp = time.strftime("%Y%m%d_%H%M%S")
        self.name = f"{profile}{('_' + label) if label else ''}_{workers}w_{self.stamp}"
        self.work = BASE / f"run_{self.name}"
        self.out = RESULTS / self.name
        self.out.mkdir(parents=True, exist_ok=True)
        self.fake_port, self.app_port = free_port(), free_port()
        self.url = f"http://127.0.0.1:{self.app_port}"
        self.procs, self.stop_event, self.threads = {}, threading.Event(), []
        self.env_over, self.fake_over = {**spec.get("env", {}), **env_over}, fake_over
        self.events = []

    # ---- environment of the app: nothing points at the repository's data/
    def app_env(self):
        w = self.work / "data"
        e = dict(os.environ)
        for k in [k for k in e if k.startswith(("GATEWAY_", "ASK_", "ANSWER_", "GRADER_", "BULLSAI_", "RATE_"))]:
            del e[k]
        e.update(LOADTEST_DIR=str(self.work), APP_ENV="development", LLM_PROVIDER="bullsai", BULLSAI_API_KEY="loadtest-fake-key", BULLSAI_BASE_URL=f"http://127.0.0.1:{self.fake_port}/v1",
                 BULLSAI_MODEL="google/gemma-4-31B-it", BULLSAI_GRADER_MODEL="openai/gpt-oss-120b", GRADER_MODE="label", ANSWER_CACHE="off", WEB_FALLBACK="off", RERANK="on",
                 ANATOVISION_DEMO="0", INDEX_VERSIONING="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", REQUEST_LOG="on", LOGIN_IP_MAX="1000",
                 GATEWAY_MAX_INFLIGHT="8", ASK_MAX_CONCURRENT="8", GRADER_CACHE_DAYS="0", HELPER_CACHE_SECONDS="0",       # cold caches: the planning numbers (the "cache" profile turns them on)
                  GATEWAY_QUEUE_TIMEOUT_S="15", LLM_READ_TIMEOUT_S="60",
                 ANATOVISION_APP_STATE_PATH=str(w / "app_state.db"), ANATOVISION_USERS_PATH=str(w / "users.json"), ANATOVISION_API_SESSIONS_PATH=str(w / "api_sessions.db"),
                 ANATOVISION_GATEWAY_USAGE_PATH=str(w / "gateway_usage.db"), ANATOVISION_RATELIMIT_PATH=str(w / "ratelimit.db"), ANATOVISION_ANSWER_CACHE_PATH=str(w / "answer_cache.db"),
                 ANATOVISION_CHATS_PATH=str(w / "chats.db"), ANATOVISION_GUIDE_SESSIONS_PATH=str(w / "guide_sessions.db"), ANATOVISION_MARKS_PATH=str(w / "guide_annotations.db"),
                 ANATOVISION_QUIZ_PATH=str(w / "quizzes.db"), ANATOVISION_BANK_PATH=str(w / "question_bank" / "bank.db"), PYTHONUNBUFFERED="1")
        e.update({k: str(v) for k, v in self.env_over.items()})
        return e

    def prepare(self):
        base = BASE / "base"
        if not (base / "data" / "index" / "chunks.jsonl").exists():
            subprocess.run([PY, "-m", "scripts.loadtest.dataset", str(base)], cwd=ROOT, check=True, env={**os.environ, "HF_HUB_OFFLINE": "1"})
        shutil.copytree(base, self.work)
        (self.work / "data" / "question_bank").mkdir(exist_ok=True)

    def start_fake(self):
        args = [PY, str(ROOT / "scripts/loadtest/fake_bullsai.py"), "--port", str(self.fake_port), "--profile", self.spec.get("fake_profile", "default")]
        for k, v in self.fake_over.items():
            args += ["--" + k.replace("_", "-"), str(v)]
        self.procs["fake"] = subprocess.Popen(args, cwd=ROOT, stdout=open(self.out / "fake.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
        self.wait(lambda: http("GET", f"http://127.0.0.1:{self.fake_port}/__config")[0] == 200, 20, "the fake")

    def start_app(self, tag="app"):
        cmd = [str(ROOT / ".venv/bin/uvicorn"), "scripts.loadtest.app_entry:app", "--host", "127.0.0.1", "--port", str(self.app_port), "--log-level", "warning"]
        if self.workers > 1:
            cmd += ["--workers", str(self.workers)]
        self.procs[tag] = subprocess.Popen(cmd, cwd=ROOT, env=self.app_env(), stdout=open(self.out / f"{tag}.log", "a"), stderr=subprocess.STDOUT, start_new_session=True)
        self.wait(lambda: http("GET", self.url + "/api/ready", timeout=3)[0] == 200, 240, "the app")

    def wait(self, fn, seconds, what):
        t0 = time.time()
        while time.time() - t0 < seconds:
            try:
                if fn():
                    return
            except Exception:
                pass
            time.sleep(0.5)
        raise RuntimeError(f"{what} did not become ready in {seconds} s (see the logs in {self.out})")

    # ---- accounts through the real roster import
    def create_professor(self, pw_prof):
        proc = subprocess.run([PY, "-c", "from src import auth; auth.create_professor('loadprof', __import__('os').environ['LT_PW'], 'Load Prof')"], cwd=ROOT,
                              env={**self.app_env(), "LT_PW": pw_prof}, capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError("could not create the professor: " + proc.stderr[-300:])

    def make_accounts(self):
        pw_prof = getattr(self, "pw_prof", None)                         # run_docker.py creates the professor before the container starts and sets this
        if pw_prof is None:
            pw_prof = "Lt-prof-" + os.urandom(6).hex()
            self.create_professor(pw_prof)
        s, body, h = http("POST", self.url + "/api/auth/login", {"username": "loadprof", "password": pw_prof})
        cookie = h.get("Set-Cookie", "").split(";")[0]
        lectures = json.load(open(BASE / "base" / "questions.json"))["lecture_ids"]
        n_students = self.spec.get("students", N_STUDENTS)               # one account per simulated student: a second user on the same account would fail its login
        accounts = []
        for first in range(1, n_students + 1, 250):                      # the roster import takes at most 300 rows: several imports, each through the real endpoints
            last = min(first + 249, n_students)
            rows = "username,name,lectures\n" + "".join(f"student{i:03d},Student {i:03d},{';'.join(lectures)}\n" for i in range(first, last + 1))
            boundary = "----lt" + os.urandom(4).hex()
            payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"class.csv\"\r\nContent-Type: text/csv\r\n\r\n{rows}\r\n--{boundary}--\r\n").encode()
            req = urllib.request.Request(self.url + "/api/admin/students/import", data=payload, method="POST", headers={"Cookie": cookie, "Content-Type": f"multipart/form-data; boundary={boundary}"})
            preview = json.load(urllib.request.urlopen(req, timeout=120))
            assert preview["invalid"] == 0 and preview["valid"] == last - first + 1, preview
            s, csv_text, _ = http("POST", self.url + "/api/admin/students/import/confirm", {"import_id": preview["import_id"]}, headers={"Cookie": cookie}, timeout=300)
            assert s == 200, s
            accounts += csv_text.decode().strip().splitlines()[1:]
        path = self.work / "creds.csv"
        with open(path, "w", newline="") as f:
            w = csv.writer(f); w.writerow(["username", "password", "role"])
            for ln in accounts:
                u, p = ln.split(",")
                w.writerow([u, p, "student"])
            w.writerow(["loadprof", pw_prof, "professor"])
        os.chmod(path, 0o600)
        self.creds = path

    # ---- monitors
    def start_threads(self):
        def health():
            f = open(self.out / "health.jsonl", "w", buffering=1)
            while not self.stop_event.is_set():
                for path in ("/api/health", "/api/ready"):
                    t0 = time.time()
                    try:
                        code = http("GET", self.url + path, timeout=5)[0]
                    except Exception as exc:
                        code = type(exc).__name__
                    f.write(json.dumps({"t": round(time.time() - self.t0, 2), "path": path, "ms": round((time.time() - t0) * 1000, 1), "status": code}) + "\n")
                self.stop_event.wait(1.0)
        def resources():
            import psutil
            f = open(self.out / "resources.jsonl", "w", buffering=1)
            while not self.stop_event.is_set():
                row = {"t": round(time.time() - self.t0, 1), "rss": 0, "uss": 0, "fds": 0, "threads": 0, "procs": 0}
                for tag in ("app", "app2"):
                    p = self.procs.get(tag)
                    if p and p.poll() is None:
                        try:
                            root = psutil.Process(p.pid)
                            for q in [root] + root.children(recursive=True):
                                row["rss"] += q.memory_info().rss; row["fds"] += q.num_fds(); row["threads"] += q.num_threads(); row["procs"] += 1
                                row["uss"] += footprint_bytes(q.pid) or q.memory_info().rss
                        except psutil.Error:
                            pass
                try:
                    row["fake"] = json.loads(http("GET", f"http://127.0.0.1:{self.fake_port}/__stats", timeout=3)[1])
                except Exception:
                    pass
                f.write(json.dumps(row) + "\n")
                self.stop_event.wait(30.0)
        def timeline():
            for off, action, arg in sorted(self.spec.get("timeline", []), key=lambda x: x[0]):
                while time.time() - self.t0 < off and not self.stop_event.is_set():
                    time.sleep(0.2)
                if self.stop_event.is_set():
                    return
                self.events.append({"t": round(time.time() - self.t0, 1), "action": action, "arg": arg})
                try:
                    if action == "fake":
                        http("POST", f"http://127.0.0.1:{self.fake_port}/__config", arg)
                    elif action == "sigterm":
                        os.killpg(self.procs["app"].pid, signal.SIGTERM)
                        self.procs["app"].wait(timeout=60)
                        self.events.append({"t": round(time.time() - self.t0, 1), "action": "app exited", "arg": self.procs["app"].returncode})
                    elif action == "restart":
                        self.start_app("app2")
                        self.events.append({"t": round(time.time() - self.t0, 1), "action": "app ready again"})
                except Exception as exc:
                    self.events.append({"t": round(time.time() - self.t0, 1), "action": "timeline error", "arg": f"{type(exc).__name__}: {exc}"})
        for fn in (health, resources, timeline):
            th = threading.Thread(target=fn, daemon=True); th.start(); self.threads.append(th)

    def run_locust(self):
        env = {**os.environ, "LT_CREDS": str(self.creds), "LT_QUESTIONS": str(BASE / "base" / "questions.json"), "LT_SCENARIO": self.spec["scenario"], "LT_OUT": str(self.out)}
        secs = self.spec["seconds"]
        base = [str(ROOT / ".venv/bin/locust"), "-f", str(ROOT / "scripts/loadtest/locustfile.py"), "--headless", "--host", self.url, "--run-time", f"{secs}s", "--only-summary"]
        stud = subprocess.Popen(base + ["--csv", str(self.out / "locust_students"), "StudentUser"], cwd=ROOT, env={**env, "LT_ROLE": "student"},
                                stdout=open(self.out / "locust_students.log", "w"), stderr=subprocess.STDOUT)
        prof = subprocess.Popen(base + ["-u", "2", "-r", "2", "ProfessorUser"], cwd=ROOT, env={**env, "LT_ROLE": "professor"}, stdout=open(self.out / "locust_prof.log", "w"), stderr=subprocess.STDOUT)
        self.t0 = time.time()
        self.start_threads()
        stud.wait(timeout=secs + 300)
        prof.terminate()

    def stop_all(self):
        self.stop_event.set()
        for tag in ("app", "app2"):
            p = self.procs.get(tag)
            if p and p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM); p.wait(timeout=60)
                except Exception:
                    os.killpg(p.pid, signal.SIGKILL)
        stats = {}
        try:
            stats = json.loads(http("GET", f"http://127.0.0.1:{self.fake_port}/__stats", timeout=3)[1])
        except Exception:
            pass
        (self.out / "fake_stats.json").write_text(json.dumps(stats, indent=1))
        p = self.procs.get("fake")
        if p and p.poll() is None:
            os.killpg(p.pid, signal.SIGTERM)

    def integrity(self):
        """After the run: every SQLite file passes integrity_check, no leftover ask_progress rows that are not done, no duplicate flags."""
        import sqlite3
        out = {}
        for db in sorted((self.work / "data").glob("*.db")):
            try:
                c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
                out[db.name] = c.execute("PRAGMA integrity_check").fetchone()[0]
                if db.name == "app_state.db":
                    out["ask_progress_rows"] = c.execute("SELECT count(*) FROM ask_progress").fetchone()[0]
                    out["ask_progress_not_done"] = c.execute("SELECT count(*) FROM ask_progress WHERE stage != 'done'").fetchone()[0]
                    out["quiz_jobs_running"] = c.execute("SELECT count(*) FROM quiz_jobs WHERE done = 0").fetchone()[0]
                    keys = c.execute("SELECT key, count(*) n FROM flags WHERE key IS NOT NULL GROUP BY key HAVING n > 1").fetchall()
                    out["duplicate_flag_keys"] = len(keys)
                    out["flags"] = c.execute("SELECT count(*) FROM flags").fetchone()[0]
                    out["users"] = c.execute("SELECT count(*) FROM users").fetchone()[0]
                c.close()
            except Exception as exc:
                out[db.name] = f"{type(exc).__name__}: {exc}"
        return out

    def go(self):
        try:
            self.prepare(); self.start_fake(); self.start_app(); self.make_accounts()
            print(f"[{self.name}] running {self.spec['scenario']} for {self.spec['seconds']} s, {self.workers} worker(s) -> {self.out}", flush=True)
            self.run_locust()
        finally:
            self.stop_all()
        (self.out / "events.json").write_text(json.dumps(self.events, indent=1))
        (self.out / "integrity.json").write_text(json.dumps(self.integrity(), indent=1))
        (self.out / "meta.json").write_text(json.dumps({"profile": self.profile, "workers": self.workers, "env_overrides": self.env_over, "fake_overrides": self.fake_over, "spec": {k: v for k, v in self.spec.items() if k != "timeline"},
                                                         "app_env_shown": {k: v for k, v in self.app_env().items() if k.startswith(("GATEWAY_", "ASK_", "ANSWER_", "GRADER_", "RERANK", "WEB_", "APP_ENV"))}}, indent=1))
        from scripts.loadtest import analyze
        summary = analyze.summarize(self.out, self.spec["scenario"], self.spec.get("timeline", []))
        (self.out / "summary.json").write_text(json.dumps(summary, indent=1))
        print(json.dumps(summary["headline"], indent=1), flush=True)
        shutil.rmtree(self.work, ignore_errors=True)
        return summary


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("profile", choices=sorted(PROFILES))
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--set", action="append", default=[], help="app environment override KEY=VALUE (e.g. GATEWAY_MAX_INFLIGHT=12)")
    ap.add_argument("--fake-set", action="append", default=[], help="fake setting key=value (e.g. key_cap=8)")
    ap.add_argument("--label", default="")
    a = ap.parse_args(argv)
    kv = lambda items: dict(x.split("=", 1) for x in items)
    Session(a.profile, a.profile, a.workers, kv(a.set), kv(a.fake_set), a.label).go()


if __name__ == "__main__":
    main()
