"""Step 9-D: the load test against the CONTAINERS, with the fake BullsAI.   LOCAL ONLY: this starts docker-compose.localtest.yml (never the real compose file).

    .venv/bin/python -m scripts.loadtest.run_docker build                       build both images from scratch (--no-cache), time it, record the image sizes
    .venv/bin/python -m scripts.loadtest.run_docker run A10 --set GATEWAY_MAX_INFLIGHT=8  --set ASK_MAX_CONCURRENT=8  --fake-set key_cap=8  --label d8
    .venv/bin/python -m scripts.loadtest.run_docker run A10 --set GATEWAY_MAX_INFLIGHT=24 --set ASK_MAX_CONCURRENT=24 --fake-set key_cap=24 --label d24
    .venv/bin/python -m scripts.loadtest.run_docker run B   (the same two settings)                                      100 students, 3 lab-start bursts
    .venv/bin/python -m scripts.loadtest.run_docker spoof                       the client-address tests, through the real nginx + backend containers
    .venv/bin/python -m scripts.loadtest.run_docker production-start            a production-mode container start with a dummy https gateway: starts, is ready, logs hold no secret

What it does for `run`: starts the fake gateway on 0.0.0.0 (so the container reaches it as host.docker.internal), builds a THROW-AWAY copy of the synthetic course (never the
real data/), streams it into the local volume anatovision_localtest_data (the same tar pipe as deploy/docker/load_data.sh), creates the test professor with a one-off container
BEFORE the app starts (so no demo account is seeded and no password is printed), starts the stack, creates 120 accounts through the real roster import, runs Locust against
127.0.0.1:8088 (through the frontend container's nginx), samples `docker stats` every 5 s, then collects the container logs, the cgroup memory peak, the databases (integrity_check)
and runs the log-privacy scan. Results land in eval/loadtests/<name>/ like the other runs. The stack and the volume are removed at the end.
Nothing here touches the repository's data/ (the SHA-256 manifest of data/ before and after must be IDENTICAL) and no real gateway is called.
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.loadtest import log_privacy, run as R   # noqa: E402

COMPOSE_FILE = ROOT / "docker-compose.localtest.yml"
VOLUME = "anatovision_localtest_data"
BACKEND, FRONTEND = "anatovision-lt-backend", "anatovision-lt-frontend"
PORT = 8088
UID_APP = 10001
ALPINE = "alpine:3.20"


def sh(args, **kw):
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    return subprocess.run(args, **kw)


def compose(*args, env=None, **kw):
    return sh(["docker", "compose", "-f", str(COMPOSE_FILE), *args], cwd=ROOT, env=env or os.environ, **kw)


def parse_mem(text):
    """'123.4MiB / 3GiB' -> bytes of the first number."""
    m = re.match(r"\s*([\d.]+)\s*([KMG]i?B|B)", text or "")
    if not m:
        return 0
    return int(float(m.group(1)) * {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "KIB": 1 << 10, "MIB": 1 << 20, "GIB": 1 << 30}[m.group(2).upper()])


def stream_into_volume(folder, volume=VOLUME):
    """The same pipe deploy/docker/load_data.sh uses: tar on this side, `tar x` in an alpine container that mounts the volume."""
    sh(["docker", "volume", "rm", "-f", volume])
    sh(["docker", "volume", "create", volume], check=True)
    tar = subprocess.Popen(["tar", "-cf", "-", "-C", str(folder), "."], stdout=subprocess.PIPE, env={**os.environ, "COPYFILE_DISABLE": "1"})
    r = subprocess.run(["docker", "run", "--rm", "-i", "-v", f"{volume}:/data", ALPINE, "sh", "-c",
                        f"tar -xf - -o -C /data && mkdir -p /data/reports /data/backups && chown -R {UID_APP}:{UID_APP} /data"], stdin=tar.stdout, capture_output=True, text=True)
    tar.stdout.close()
    if tar.wait() or r.returncode:
        raise RuntimeError("could not load the data into the volume: " + r.stderr[-300:])


def extract_from_volume(dest, volume=VOLUME, pattern="*.db"):
    dest = Path(dest)
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    pipe = subprocess.Popen(["docker", "run", "--rm", "-v", f"{volume}:/data:ro", ALPINE, "sh", "-c", f"cd /data && find . -name '{pattern}' | tar -cf - -T -"], stdout=subprocess.PIPE)
    subprocess.run(["tar", "-xf", "-", "-C", str(dest)], stdin=pipe.stdout)
    pipe.wait()


class DockerSession(R.Session):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.url = f"http://127.0.0.1:{PORT}"
        self.cold_start_s = None

    def compose_env(self):
        e = dict(os.environ)
        unknown = set(self.env_over) - {"GATEWAY_MAX_INFLIGHT", "ASK_MAX_CONCURRENT"}
        if unknown:
            raise SystemExit(f"run_docker only passes GATEWAY_MAX_INFLIGHT and ASK_MAX_CONCURRENT through to the containers; not {sorted(unknown)}")
        e.update(LT_FAKE_PORT=str(self.fake_port), LT_PORT=str(PORT), LT_GATEWAY_MAX_INFLIGHT=str(self.env_over.get("GATEWAY_MAX_INFLIGHT", 8)),
                 LT_ASK_MAX_CONCURRENT=str(self.env_over.get("ASK_MAX_CONCURRENT", 8)))
        return e

    def app_env(self):                                              # only for meta.json (what the containers were given); nothing is started with it
        e = self.compose_env()
        return {"APP_ENV": "development (local test)", "GATEWAY_MAX_INFLIGHT": e["LT_GATEWAY_MAX_INFLIGHT"], "ASK_MAX_CONCURRENT": e["LT_ASK_MAX_CONCURRENT"], "ANSWER_CACHE": "off",
                "GRADER_CACHE_DAYS": "0", "HELPER_CACHE_SECONDS": "0", "GRADER_MODE": "label", "WEB_FALLBACK": "off", "RERANK": "on"}

    def prepare(self):
        super().prepare()                                            # the throw-away synthetic course in self.work (a copy; never the real data/)
        stream_into_volume(self.work / "data")

    def start_fake(self):
        args = [R.PY, str(ROOT / "scripts/loadtest/fake_bullsai.py"), "--host", "0.0.0.0", "--port", str(self.fake_port), "--profile", self.spec.get("fake_profile", "default")]
        for k, v in self.fake_over.items():
            args += ["--" + k.replace("_", "-"), str(v)]
        self.procs["fake"] = subprocess.Popen(args, cwd=ROOT, stdout=open(self.out / "fake.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
        self.wait(lambda: R.http("GET", f"http://127.0.0.1:{self.fake_port}/__config")[0] == 200, 20, "the fake")

    def start_app(self, tag="app"):
        env = self.compose_env()
        self.pw_prof = "Lt-prof-" + os.urandom(6).hex()
        pre = compose("run", "--rm", "-T", "--no-deps", "-e", "LT_PW", "backend", "python", "-m", "src.auth", "create-professor", "loadprof", "--password-env", "LT_PW",
                      env={**env, "LT_PW": self.pw_prof})
        if pre.returncode:
            raise RuntimeError("could not create the professor in the container: " + (pre.stdout + pre.stderr)[-300:])
        t0 = time.time()
        up = compose("up", "-d", env=env)
        if up.returncode:
            raise RuntimeError("compose up failed: " + (up.stdout + up.stderr)[-400:])
        self.wait(lambda: R.http("GET", self.url + "/api/ready", timeout=3)[0] == 200, 300, "the app through nginx")
        self.cold_start_s = round(time.time() - t0, 1)

    def create_professor(self, pw):                                  # already done in start_app
        pass

    def start_threads(self):
        def health():
            f = open(self.out / "health.jsonl", "w", buffering=1)
            while not self.stop_event.is_set():
                for path in ("/api/health", "/api/ready"):
                    t0 = time.time()
                    try:
                        code = R.http("GET", self.url + path, timeout=5)[0]
                    except Exception as exc:
                        code = type(exc).__name__
                    f.write(json.dumps({"t": round(time.time() - self.t0, 2), "path": path, "ms": round((time.time() - t0) * 1000, 1), "status": code}) + "\n")
                self.stop_event.wait(1.0)

        def resources():
            f = open(self.out / "resources.jsonl", "w", buffering=1)
            while not self.stop_event.is_set():
                row = {"t": round(time.time() - self.t0, 1), "rss": 0, "uss": 0, "fds": 0, "threads": 0, "procs": 1}
                r = sh(["docker", "stats", "--no-stream", "--format", "{{json .}}", BACKEND, FRONTEND])
                for line in r.stdout.splitlines():
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if d.get("Name") == BACKEND:
                        row["rss"] = row["uss"] = parse_mem(d.get("MemUsage", ""))
                        row["threads"] = int(d.get("PIDs") or 0)
                        row["cpu_pct"] = d.get("CPUPerc")
                    elif d.get("Name") == FRONTEND:
                        row["frontend_mem"] = parse_mem(d.get("MemUsage", ""))
                try:
                    row["fake"] = json.loads(R.http("GET", f"http://127.0.0.1:{self.fake_port}/__stats", timeout=3)[1])
                except Exception:
                    pass
                f.write(json.dumps(row) + "\n")
                self.stop_event.wait(4.0)
        for fn in (health, resources):
            th = threading.Thread(target=fn, daemon=True)
            th.start()
            self.threads.append(th)

    def container_facts(self):
        out = {"cold_start_to_ready_s": self.cold_start_s}
        for name in ("memory.peak", "memory.max_usage_in_bytes"):
            r = sh(["docker", "exec", BACKEND, "cat", f"/sys/fs/cgroup/{name}"])
            if r.returncode == 0 and r.stdout.strip().isdigit():
                out["backend_memory_peak_bytes"] = int(r.stdout.strip())
                break
        r = sh(["docker", "inspect", "--format", "{{.State.OOMKilled}} {{.RestartCount}}", BACKEND])
        out["oom_killed_restarts"] = r.stdout.strip()
        return out

    def stop_all(self):
        self.stop_event.set()
        time.sleep(1)
        self.facts = self.container_facts()
        for name, f in ((BACKEND, "backend.log"), (FRONTEND, "frontend.log")):
            r = sh(["docker", "logs", name])
            (self.out / f).write_text(r.stdout + r.stderr)
        compose("down", env=self.compose_env())
        stats = {}
        try:
            stats = json.loads(R.http("GET", f"http://127.0.0.1:{self.fake_port}/__stats", timeout=3)[1])
        except Exception:
            pass
        (self.out / "fake_stats.json").write_text(json.dumps(stats, indent=1))
        p = self.procs.get("fake")
        if p and p.poll() is None:
            os.killpg(p.pid, 15)

    def privacy(self):
        creds = list(csv.DictReader(open(self.creds))) if getattr(self, "creds", None) and Path(self.creds).exists() else []
        questions = [q for q in json.loads((R.BASE / "base" / "questions.json").read_text())["answerable_and_not"] if isinstance(q, str)]
        sections = self.work / "data" / "processed" / "sections.jsonl"
        texts = [json.loads(l).get("text", "") for l in sections.read_text().splitlines() if l.strip()] if sections.exists() else []
        res = log_privacy.scan([self.out / "backend.log", self.out / "frontend.log"], questions=questions, course_texts=texts,
                               passwords=[c["password"] for c in creds], keys=["loadtest-fake-key"])
        res["questions_checked"] = len([q for q in questions if len(q) >= 12])
        res["course_sentences_checked"] = len(log_privacy.sentences(texts))
        return res

    def integrity_from_volume(self):
        # The databases are in WAL mode: committed rows can still sit in the -wal file, and copying only *.db would show STALE rows (the first Docker runs of Step 9-D did exactly that and
        # reported ask_progress rows as "not done"). So every database is checkpointed inside a one-off container first, then copied.
        script = ("import glob, sqlite3\nfor f in glob.glob('/data/**/*.db', recursive=True):\n    c = sqlite3.connect(f)\n    c.execute('PRAGMA wal_checkpoint(TRUNCATE)')\n    c.close()\n")
        sh(["docker", "run", "--rm", "-v", f"{VOLUME}:/data", "anatovision-backend:localtest", "python", "-c", script])
        extract_from_volume(self.work / "data")
        return self.integrity()

    def go(self):
        try:
            self.prepare()
            self.start_fake()
            self.start_app()
            self.make_accounts()
            print(f"[{self.name}] running {self.spec['scenario']} for {self.spec['seconds']} s against the containers -> {self.out}", flush=True)
            self.run_locust()
        finally:
            self.stop_all()
        (self.out / "events.json").write_text(json.dumps(self.events, indent=1))
        priv = self.privacy()
        (self.out / "log_privacy.json").write_text(json.dumps(priv, indent=1))
        (self.out / "integrity.json").write_text(json.dumps(self.integrity_from_volume(), indent=1))
        (self.out / "container.json").write_text(json.dumps(self.facts, indent=1))
        sh(["docker", "volume", "rm", "-f", VOLUME])
        (self.out / "meta.json").write_text(json.dumps({"profile": self.profile, "target": "containers (docker-compose.localtest.yml)", "env_overrides": self.env_over, "fake_overrides": self.fake_over,
                                                         "spec": self.spec, "app_env_shown": self.app_env(), "platform": sh(["uname", "-m"]).stdout.strip()}, indent=1))
        from scripts.loadtest import analyze
        summary = analyze.summarize(self.out, self.spec["scenario"], [])
        summary["container"] = self.facts
        summary["log_privacy"] = {"clean": priv["clean"], "findings": priv["findings"]}
        (self.out / "summary.json").write_text(json.dumps(summary, indent=1))
        print(json.dumps({**summary["headline"], "container": self.facts, "log_privacy_clean": priv["clean"]}, indent=1), flush=True)
        shutil.rmtree(self.work, ignore_errors=True)
        return summary


# ---- build timing and sizes ---------------------------------------------------------------------------------------------------------------------------------------
def build():
    out = {}
    t = time.time()
    r = compose("build", "--no-cache", env={**os.environ, "LT_FAKE_PORT": "9101"})
    out["build_seconds_no_cache"] = round(time.time() - t, 1)
    out["build_ok"] = r.returncode == 0
    if r.returncode:
        out["error_tail"] = (r.stdout + r.stderr)[-800:]
    for tag in ("anatovision-backend:localtest", "anatovision-frontend:localtest"):
        r = sh(["docker", "image", "inspect", "--format", "{{.Size}}", tag])
        out[tag] = round(int(r.stdout.strip()) / 1e6, 1) if r.returncode == 0 and r.stdout.strip().isdigit() else None
    out["platform"] = sh(["docker", "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}"]).stdout.strip()
    folder = ROOT / "eval" / "loadtests"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "docker_build.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "run", "spoof", "production-start"])
    ap.add_argument("profile", nargs="?")
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("--fake-set", action="append", default=[])
    ap.add_argument("--label", default="")
    a = ap.parse_args(argv)
    kv = lambda items: dict(x.split("=", 1) for x in items)
    if a.cmd == "build":
        return build()
    if a.cmd == "run":
        if a.profile not in R.PROFILES:
            raise SystemExit("profile: " + ", ".join(sorted(R.PROFILES)))
        return DockerSession(a.profile, a.profile, 1, kv(a.set), kv(a.fake_set), a.label or "docker").go()
    from scripts.loadtest import docker_checks
    return docker_checks.spoof() if a.cmd == "spoof" else docker_checks.production_start()


if __name__ == "__main__":
    main()
