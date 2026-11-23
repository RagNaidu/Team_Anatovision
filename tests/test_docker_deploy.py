"""Step 9-D: the Docker deployment files and the tools that run inside the container. Nothing here needs Docker, a network or the real data/: the files are read as text, the
tools run against temporary folders, load_data.sh runs on a small fake data folder (its --dry-run and --stage-only modes), and the gateway check uses stubbed sockets."""
import importlib.util
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
DOCKER = ROOT / "deploy" / "docker"


def read(p):
    return (ROOT / p).read_text()


def load_tool(name):
    spec = importlib.util.spec_from_file_location("tool_" + name, DOCKER / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---- docker-compose.yml ------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load(read("docker-compose.yml"))


def test_only_the_frontend_publishes_a_port_and_only_on_the_loopback(compose):
    for name, svc in compose["services"].items():
        if name != "frontend":
            assert "ports" not in svc, name
    ports = compose["services"]["frontend"]["ports"]
    assert ports == ["127.0.0.1:${ANATOVISION_HOST_PORT:-18082}:8080"]                 # never 0.0.0.0, never another port
    assert not re.search(r'^\s*-\s*"?(0\.0\.0\.0|\[::\]|\*)?:?\d+:\d+', read("docker-compose.yml"), re.M)


def test_everything_is_named_anatovision_and_capped(compose):
    assert compose["name"] == "anatovision" and compose["volumes"]["anatovision_data"]["name"] == "anatovision_data"
    for name, svc in compose["services"].items():
        assert svc["container_name"].startswith("anatovision"), name
        assert svc["mem_limit"] and svc["cpus"]
    be, fe = compose["services"]["backend"], compose["services"]["frontend"]
    assert (be["cpus"], be["mem_limit"]) == (2, "4g") and (fe["cpus"], fe["mem_limit"]) == (0.5, "256m")


def test_the_web_network_is_the_external_one_and_the_aliases_are_the_agreed_names(compose):
    assert compose["networks"]["web"] == {"external": True, "name": "web"}
    assert compose["services"]["backend"]["networks"]["web"]["aliases"] == ["anatovision-backend"]
    assert compose["services"]["frontend"]["networks"]["web"]["aliases"] == ["anatovision-frontend"]
    assert "web" not in (compose["services"]["backup"]["networks"] or [])          # the backup container needs no way in or out of the shared network


def test_services_restart_and_use_the_named_volume_and_nothing_from_the_host(compose):
    for name in ("backend", "frontend", "backup"):
        assert compose["services"][name]["restart"] == "unless-stopped"
    assert compose["volumes"]["anatovision_data"]["name"] == "anatovision_data"
    for name, svc in compose["services"].items():
        for v in svc.get("volumes", []):
            assert not v.startswith((".", "/", "~")), f"{name} bind-mounts a host path: {v}"        # a ./path would be a path on the droplet with a remote context
    assert compose["services"]["backend"]["volumes"] == ["anatovision_data:/data"]


def test_backend_has_a_memory_limit_env_file_and_hardening(compose):
    be = compose["services"]["backend"]
    assert be["env_file"] == ".env.production" and re.fullmatch(r"\d+[mg]", be["mem_limit"])
    assert be["cap_drop"] == ["ALL"] and "no-new-privileges:true" in be["security_opt"] and be["init"] is True
    assert "env_file" not in compose["services"]["backup"]                       # the backup container never sees the gateway key


def test_the_backup_service_is_a_sidecar_without_host_cron(compose):
    b = compose["services"]["backup"]
    assert b["command"] == ["python", "/app/tools/backup_loop.py"] and b["volumes"] == ["anatovision_data:/data"] and "healthcheck" in b
    assert "cron" not in read("docker-compose.yml").lower().replace("no host cron", "")


def test_compose_has_no_secret_in_it():
    text = read("docker-compose.yml")
    assert not re.search(r"(?i)(api_key|password|secret|token)\s*[:=]\s*\S{6,}", text)


def test_the_localtest_file_is_marked_and_cannot_be_mistaken_for_the_real_one():
    text = read("docker-compose.localtest.yml")
    assert "NEVER RUN THIS FILE ON THE DROPLET" in text.split("name:")[0]
    c = yaml.safe_load(text)
    assert c["name"] == "anatovision-localtest" and c["volumes"]["anatovision_localtest_data"]["name"] == "anatovision_localtest_data"
    assert c["networks"]["web"].get("external") is not True                        # it creates its own network
    for svc in c["services"].values():
        assert svc["container_name"].startswith("anatovision-lt-")
        for p in svc.get("ports", []):
            assert str(p).startswith("127.0.0.1:")                                 # this computer only
    be = c["services"]["backend"]["environment"]
    assert "host.docker.internal" in be["BULLSAI_BASE_URL"] and be["APP_ENV"] == "development"


# ---- Dockerfiles, ignore lists, nginx ----------------------------------------------------------------------------------------------------------------------------

def test_backend_dockerfile():
    d = read("deploy/docker/backend.Dockerfile")
    assert d.startswith("# AnatoVision backend") and "FROM python:3.12-slim" in d
    assert "USER app" in d and "useradd" in d and "--uid 10001" in d
    assert "HEALTHCHECK" in d and "/api/health" in d
    assert "--workers\", \"1\"" in d and "0.0.0.0" in d and "8000" in d
    assert "BAAI/bge-small-en-v1.5" in d and "HF_HUB_OFFLINE=1" in d and "SentenceTransformer" in d           # model baked in; offline at run time
    assert "requirements.linux.lock" in d and "requirements.lock " not in d
    for bad in ("COPY data", "COPY reports", "COPY .env", "COPY . ", "COPY tests", "COPY eval", "COPY .git", "ADD "):
        assert bad not in d, bad
    assert "ln -s /data /app/data" in d and "ln -s /data/reports /app/reports" in d


def test_frontend_dockerfile_is_multi_stage_and_listens_on_8080():
    d = read("deploy/docker/frontend.Dockerfile")
    assert d.count("FROM ") == 2 and "FROM nginx:" in d and "alpine" in d and "EXPOSE 8080" in d and "npm run build" in d
    assert "VITE_" not in d.replace("`npm run build` with NO VITE_* variable", "")      # nothing is compiled in from the build arguments
    assert "COPY deploy/docker/frontend-nginx.conf" in d


def test_the_backend_image_ignore_list_lets_in_only_what_it_needs():
    lines = [l.strip() for l in read("deploy/docker/backend.Dockerfile.dockerignore").splitlines() if l.strip() and not l.startswith("#")]
    assert lines[0] == "*"
    allowed = {l[1:] for l in lines if l.startswith("!")}
    assert allowed == {"requirements.linux.lock", "app_api", "src", "deploy/docker/tools"}
    for must in ("**/.env", "**/*.db", "**/*.jsonl", "**/*.pptx", "**/users.json"):
        assert must in lines


def test_every_file_a_dockerfile_copies_is_let_in_by_its_ignore_list():
    for dockerfile in ("backend", "frontend"):
        text = read(f"deploy/docker/{dockerfile}.Dockerfile")
        allowed = {l[1:] for l in read(f"deploy/docker/{dockerfile}.Dockerfile.dockerignore").splitlines() if l.startswith("!")}
        for m in re.finditer(r"^COPY (?!--from)(.+) \S+$", text, re.M):
            for src in m.group(1).split():
                top = src.rstrip("/")
                assert any(top == a or top.startswith(a + "/") for a in allowed), f"{dockerfile}: COPY {src} is excluded by its .dockerignore"


def test_the_default_ignore_list_keeps_private_things_out_of_any_build():
    lines = {l.strip() for l in read(".dockerignore").splitlines() if l.strip() and not l.startswith("#")}
    for must in (".git", ".env", "data", "reports", "eval", "tests", "*.db", "*.jsonl", "users.json", "*.zip"):
        assert must in lines, must
    assert "frontend" not in lines                                                  # the front-end build needs it


def test_inner_nginx_config():
    c = read("deploy/docker/frontend-nginx.conf")
    assert "listen 8080" in c and "resolver 127.0.0.11" in c and "anatovision-backend:8000" in c
    assert c.count("proxy_read_timeout 300s") == 1 and c.count("proxy_send_timeout 300s") == 1 and "proxy_buffering off" in c
    assert re.search(r"client_max_body_size\s+\d+m", c) and int(re.search(r"client_max_body_size\s+(\d+)m", c).group(1)) >= 60
    assert "try_files $uri $uri/ /index.html" in c
    assert re.search(r"location ~\* \^/\(api/\)\?\(docs\|redoc\|openapi", c) and "return 404" in c
    assert "set_real_ip_from 172.16.0.0/12" in c and "real_ip_header X-Forwarded-For" in c and "real_ip_recursive on" in c
    assert "server_tokens off" in c and "access_log off" in c
    assert c.count("include /etc/nginx/anatovision-headers.inc") >= 5          # every location that sets a header repeats the security headers (nginx drops inherited ones)
    # nothing in the file may name a host path or a different upstream
    assert "proxy_pass $backend" in c and "localhost" not in c


def test_security_headers_snippet():
    h = read("deploy/docker/frontend-security-headers.inc")
    csp = re.search(r'Content-Security-Policy "([^"]+)"', h).group(1)
    for part in ("default-src 'self'", "script-src 'self'", "object-src 'none'", "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'"):
        assert part in csp
    assert "unsafe-eval" not in csp and "script-src 'self' 'unsafe" not in csp and "http:" not in csp and "*" not in csp
    assert "X-Frame-Options" in h and "nosniff" in h and "Referrer-Policy" in h and "microphone=(self)" in h
    live = "\n".join(l for l in h.splitlines() if not l.lstrip().startswith("#"))
    assert "includeSubDomains" not in live and "preload" not in live              # the droplet is shared: other names under the same domain are not ours
    assert live.count("always;") == live.count("add_header")


def test_instructor_server_block():
    c = read("deploy/docker/nginx_server_block.conf")
    assert c.count("HOSTNAME") >= 4 and "server_name HOSTNAME;" in c and "certbot --nginx -d HOSTNAME" in c
    assert "proxy_pass $anatovision" in c and "anatovision-frontend:8080" in c and "resolver 127.0.0.11" in c
    assert "proxy_read_timeout 300s" in c and "proxy_send_timeout 300s" in c and "client_max_body_size 64m" in c
    assert "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for" in c and "proxy_set_header X-Real-IP $remote_addr" in c and "proxy_set_header Host $host" in c


# ---- requirements.linux.lock -------------------------------------------------------------------------------------------------------------------------------------

def pins(text):
    return {l.split("==")[0].lower(): l.split("==")[1] for l in text.splitlines() if "==" in l and not l.startswith("#")}


def test_linux_lock_matches_the_mac_lock_except_where_it_must_differ():
    mac, lin = pins(read("requirements.lock")), pins(read("requirements.linux.lock"))
    assert lin["torch"] == mac["torch"] + "+cpu"
    differ = {k for k in lin if k in mac and lin[k] != mac[k]}
    assert differ == {"torch"}
    assert set(lin) - set(mac) == {"httptools", "uvloop", "watchfiles", "websockets"}          # what uvicorn[standard] adds on Linux
    assert not (set(mac) - set(lin))
    assert "--extra-index-url https://download.pytorch.org/whl/cpu" in read("requirements.linux.lock")
    for bad in ("ocrmac", "anthropic", "streamlit", "pandas", "pytest", "nvidia"):
        assert not any(k.startswith(bad) for k in lin), bad


def test_every_runtime_requirement_is_in_the_linux_lock():
    lin = pins(read("requirements.linux.lock"))
    for l in read("requirements.txt").splitlines():
        name = l.strip()
        if name and not name.startswith("#"):
            assert name.lower().replace("_", "-") in lin, name


# ---- env.production.template -------------------------------------------------------------------------------------------------------------------------------------

def template_env():
    env = {}
    for l in read("deploy/docker/env.production.template").splitlines():
        if l and not l.startswith("#") and "=" in l:
            k, v = l.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def test_template_sets_the_production_values_the_instructions_ask_for():
    e = template_env()
    assert e["APP_ENV"] == "production" and e["API_COOKIE_SECURE"] == "1" and e["ANATOVISION_DEMO"] == "0" and e["LLM_PROVIDER"] == "bullsai"
    assert e["GATEWAY_MAX_INFLIGHT"] == "8" and e["ASK_MAX_CONCURRENT"] == "8" and e["WEB_FALLBACK"] == "on" and e["WEB_ALLOW_WIKIPEDIA"] == "on" and not e.get("TAVILY_API_KEY")
    assert e["BULLSAI_API_KEY"] == "" and e["BULLSAI_BASE_URL"] == "" and e["BULLSAI_ALLOWED_HOSTS"] == ""              # the three to fill in
    assert "TAVILY_API_KEY" not in e and "API_TIMING_LOG" not in e and "ANTHROPIC_API_KEY" not in e
    assert "BOOTSTRAP_PROFESSOR_PASSWORD" not in e


def test_template_mentions_every_variable_of_env_example_and_the_deploy_table():
    text = read("deploy/docker/env.production.template")
    mentioned = set(re.findall(r"^#?([A-Z][A-Z0-9_]{3,})=", text, re.M))
    wanted = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]{3,})=", read(".env.example"), re.M))
    wanted -= {"INDEX_VERSIONING", "WEB_CONCURRENCY", "UVICORN_WORKERS", "ANATOVISION_APP_STATE_PATH"}        # the container fixes these itself
    wanted = {n for n in wanted if not n.startswith("VITE_")}                          # front-end BUILD settings: the image is built with none
    table = set(re.findall(r"^\| ([A-Z][A-Z0-9_]+)", read("docs/DEPLOY.md"), re.M))
    wanted |= {n for n in table if not n.startswith(("VITE_", "ANATOVISION_", "DEMO_", "LLM_MODEL", "REWRITE_MODEL", "QUIZ_GEN", "QUIZ_VER", "LLM_EFFORT", "JUDGE_MODEL", "QUIZ_LLM", "WEB_CONCURRENCY", "UVICORN",
                                                                         "INDEX_VERSIONING", "EMBED_", "BOOTSTRAP"))}
    missing = sorted(wanted - mentioned - {"TRUSTED_PROXY_CIDRS"} - {m for m in wanted if m in mentioned})
    assert not missing, missing


def test_template_filled_with_dummy_values_passes_the_apps_production_check(monkeypatch, tmp_path):
    from app_api import startup
    for k in list(os.environ):
        if k.startswith(("BULLSAI_", "GATEWAY_", "GRADER_", "TAVILY", "BOOTSTRAP", "ANTHROPIC")):
            monkeypatch.delenv(k, raising=False)
    env = template_env()
    env.update(BULLSAI_API_KEY="dummy-not-a-key", BULLSAI_BASE_URL="https://gateway.example.edu/v1", BULLSAI_ALLOWED_HOSTS="gateway.example.edu")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("BOOTSTRAP_PROFESSOR_USERNAME", "prof1")
    monkeypatch.setenv("BOOTSTRAP_PROFESSOR_PASSWORD", "a-long-enough-password")
    assert startup.problems() == []


# ---- the tools ---------------------------------------------------------------------------------------------------------------------------------------------------

def make_wal_db(path, rows=50):
    con = sqlite3.connect(str(path))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    con.executemany("INSERT INTO t (v) VALUES (?)", [(f"row {i}",) for i in range(rows)])
    con.commit()
    return con                                                                         # left OPEN: the app is "still writing"


def test_backup_copies_every_db_while_it_is_open_and_in_use(tmp_path):
    bl = load_tool("backup_loop")
    data = tmp_path / "data"
    (data / "question_bank").mkdir(parents=True)
    keep_open = [make_wal_db(data / "app_state.db"), make_wal_db(data / "question_bank" / "bank.db", 7)]
    (data / "index").mkdir()
    (data / "index" / "chroma.sqlite3").write_bytes(b"not a *.db file")
    keep_open[0].execute("INSERT INTO t (v) VALUES ('uncommitted-in-wal-but-committed')")
    keep_open[0].commit()
    r = bl.run_backup(data)
    assert sorted(r["ok"]) == ["app_state.db", "question_bank/bank.db"] and r["failed"] == []
    copy = sqlite3.connect(str(Path(r["folder"]) / "app_state.db"))
    assert copy.execute("SELECT count(*) FROM t").fetchone()[0] == 51                 # the WAL content is in the copy
    assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not list((Path(r["folder"])).rglob("chroma*"))
    assert [p.name for p in bl.databases(data)] == ["app_state.db", "bank.db"]       # the backups folder itself is never backed up
    for c in keep_open:
        c.close()


def test_backup_keeps_only_the_newest_n_and_one_bad_file_does_not_stop_the_rest(tmp_path, monkeypatch):
    bl = load_tool("backup_loop")
    data = tmp_path / "data"
    data.mkdir()
    make_wal_db(data / "good.db").close()
    (data / "broken.db").write_bytes(b"this is not sqlite" * 100)
    import datetime
    for day in range(1, 19):
        r = bl.run_backup(data, now=datetime.datetime(2026, 12, day, 7, 0, tzinfo=datetime.timezone.utc))
    assert r["ok"] == ["good.db"] and r["failed"] and r["failed"][0][0] == "broken.db"
    folders = sorted(p.name for p in (data / "backups").iterdir())
    assert len(folders) == 14 and folders[0] == "20261205-070000" and folders[-1] == "20261218-070000"
    monkeypatch.setenv("BACKUP_KEEP", "3")
    bl.prune(data / "backups")
    assert len(list((data / "backups").iterdir())) == 3


def test_backup_schedule_and_heartbeat(tmp_path, monkeypatch):
    bl = load_tool("backup_loop")
    import datetime
    now = datetime.datetime(2026, 12, 1, 6, 30, tzinfo=datetime.timezone.utc)
    assert bl.seconds_until(7, now) == 1800
    assert bl.seconds_until(6, now) == 23.5 * 3600                                     # today's hour has passed: tomorrow
    monkeypatch.setattr(bl, "ALIVE", tmp_path / "alive")
    assert not bl.check()
    bl.beat()
    assert bl.check() and not bl.check(max_age=-1)
    monkeypatch.setenv("BACKUP_HOUR_UTC", "99")
    assert bl.hour_utc() == 23
    monkeypatch.setenv("BACKUP_KEEP", "x")
    assert bl.keep_count() == 14


def stub_network(monkeypatch, cb, dns=True, tcp=True, tls=True, secs=None):
    import socket
    import ssl

    def getaddrinfo(host, port, type=0):
        if not dns:
            raise socket.gaierror(-2, "Name or service not known")
        return [(2, 1, 6, "", ("192.0.2.10", port))]

    class Sock:
        def close(self):
            pass

    class Ctx:
        def wrap_socket(self, sock, server_hostname=None):
            if not tls:
                raise ssl.SSLCertVerificationError("certificate verify failed: unable to get local issuer certificate")
            outer = self

            class S:
                def __enter__(s):
                    return s

                def __exit__(s, *a):
                    return False

                def getpeercert(s):
                    return {"notAfter": "Jan  1 00:00:00 2030 GMT"}

                def version(s):
                    return "TLSv1.3"
            return S()
    monkeypatch.setattr(cb.socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(cb.socket, "create_connection", (lambda addr, timeout=0: Sock()) if tcp else (lambda addr, timeout=0: (_ for _ in ()).throw(TimeoutError("timed out"))))
    monkeypatch.setattr(cb.ssl, "create_default_context", lambda: Ctx())


@pytest.fixture
def gateway_env(monkeypatch):
    monkeypatch.setenv("BULLSAI_BASE_URL", "https://gateway.example.edu/v1")
    monkeypatch.setenv("BULLSAI_API_KEY", "sk-this-key-must-never-be-printed-123456")


def test_check_bullsai_all_good_sends_no_model_request_by_default(monkeypatch, gateway_env, capsys):
    cb = load_tool("check_bullsai")
    stub_network(monkeypatch, cb)
    monkeypatch.setattr(cb, "one_request", lambda: pytest.fail("no model request without --request"))
    assert cb.main([]) == 0
    out = capsys.readouterr().out
    assert "DNS: gateway.example.edu" in out and "TCP: connected" in out and "TLS: handshake ok" in out and "no model request was sent" in out
    assert "sk-this-key" not in out and "/v1" not in out                               # the key and the URL path are never printed


@pytest.mark.parametrize("kw,needle", [({"dns": False}, "cannot look up"), ({"tcp": False}, "allow connections from our server's public IP"), ({"tls": False}, "certificate authority")])
def test_check_bullsai_says_what_to_tell_ubit(monkeypatch, gateway_env, capsys, kw, needle):
    cb = load_tool("check_bullsai")
    stub_network(monkeypatch, cb, **kw)
    assert cb.main([]) == 1
    out = capsys.readouterr().out
    assert "WHAT TO TELL UBIT" in out and "Tell UBIT:" in out and needle in out and "gateway.example.edu" in out
    assert "sk-this-key" not in out


def test_check_bullsai_without_settings(monkeypatch, capsys):
    cb = load_tool("check_bullsai")
    monkeypatch.delenv("BULLSAI_BASE_URL", raising=False)
    monkeypatch.delenv("BULLSAI_API_KEY", raising=False)
    assert cb.main([]) == 1
    assert ".env.production" in capsys.readouterr().out


def test_check_bullsai_request_failures_map_to_plain_advice(monkeypatch, gateway_env, capsys):
    cb = load_tool("check_bullsai")
    stub_network(monkeypatch, cb)
    monkeypatch.setattr(cb, "one_request", lambda: ("auth", "401"))
    assert cb.main(["--request"]) == 1
    out = capsys.readouterr().out
    assert "refused our key (HTTP 401)" in out and "sk-this-key" not in out
    monkeypatch.setattr(cb, "one_request", lambda: ("ok", ""))
    assert cb.main(["--request"]) == 0


def test_bootstrap_professor_never_echoes_the_password(monkeypatch, capsys):
    from src import auth
    bp = load_tool("bootstrap_professor")
    answers = iter(["a-long-enough-password-1", "a-long-enough-password-1"])
    monkeypatch.setattr(bp.getpass, "getpass", lambda prompt="": next(answers))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    assert bp.main(["prof9"]) == 0
    out = capsys.readouterr().out
    assert "Created professor account prof9" in out and "a-long-enough-password-1" not in out
    assert auth.load_users()["prof9"]["role"] == "professor"
    mismatch = iter(["a-long-enough-password-1", "a-long-enough-password-2"])
    monkeypatch.setattr(bp.getpass, "getpass", lambda prompt="": next(mismatch))
    assert bp.main(["prof10"]) == 1 and "prof10" not in auth.load_users()
    short = iter(["short", "short"])
    monkeypatch.setattr(bp.getpass, "getpass", lambda prompt="": next(short))
    assert bp.main(["prof11"]) == 1 and "prof11" not in auth.load_users()


def test_roster_import_creates_nothing_on_a_problem_and_prints_passwords_only_to_stdout(monkeypatch, capsys):
    from app_api import catalog
    from src import auth
    ri = load_tool("roster_import")
    monkeypatch.setattr(catalog, "lecture_title", lambda lid: "Lecture X" if lid == "L01" else None)

    def run(csv_text, *args):
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(csv_text.encode())))
        code = ri.main(list(args))
        return code, capsys.readouterr()

    code, cap = run("username,name,lectures\nstudent01,A One,L01\nstudent02,B Two,NOPE\n")
    assert code == 1 and "Unknown lecture id: NOPE" in cap.err and cap.out == "" and "student01" not in auth.load_users()
    code, cap = run("username,name,lectures\nstudent01,A One,L01\nstudent02,B Two,\n", "--check")
    assert code == 0 and cap.out == "" and "Check only" in cap.err and "student01" not in auth.load_users()
    code, cap = run("username,name,lectures\nstudent01,A One,L01\nstudent02,B Two,\n")
    assert code == 0 and cap.out.startswith("username,temporary_password\nstudent01,") and "Created 2 accounts" in cap.err
    temp = cap.out.splitlines()[1].split(",")[1]
    assert temp not in cap.err and auth.load_users()["student01"]["must_change_password"] is True
    code, cap = run("username,name,lectures\nstudent01,A One,\n")
    assert code == 1 and "already exists" in cap.err


def test_smoke_test_checks_and_exit_code(monkeypatch, capsys):
    st = load_tool("smoke_test")
    st.RESULTS.clear()
    answers = {"/api/health": (200, {"x-request-id": "abc"}, b'{"status":"ok"}'), "/api/ready": (200, {}, b"{}"), "/api/docs": (404, {}, b""), "/api/redoc": (404, {}, b""),
               "/api/openapi.json": (404, {}, b""), "/api/meta": (200, {}, b'{"version": "1.0"}'), "/api/auth/me": (401, {}, b""), "/api/auth/login": (401, {}, b"")}
    monkeypatch.setattr(st, "get", lambda url, **kw: answers[url.replace("http://b", "")])
    assert st.main(["--backend", "http://b", "--no-frontend", "--wait", "1"]) == 0
    st.RESULTS.clear()
    answers["/api/docs"] = (200, {}, b"<html>")
    assert st.main(["--backend", "http://b", "--no-frontend", "--wait", "1"]) == 1
    out = capsys.readouterr().out
    assert "[FAIL] /api/docs is hidden" in out and "1 FAILED" in out


# ---- load_data.sh ------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def fake_data(tmp_path):
    d, r = tmp_path / "data", tmp_path / "reports"
    (d / "index_versions" / "v7" / "chroma").mkdir(parents=True)
    (d / "index_versions" / "v7" / "chunks.jsonl").write_text('{"a": 1}\n')
    (d / "index_versions" / "v7" / "chroma" / "chroma.sqlite3").write_bytes(b"x" * 100)
    os.symlink("index_versions/v7", d / "index")
    (d / "index_versions" / "v6" / "chroma").mkdir(parents=True)                      # an OLD index version: must not be sent
    (d / "index_versions" / "v6" / "chunks.jsonl").write_text("old\n")
    p = d / "processed"
    (p / "guide_images" / "class-02").mkdir(parents=True)
    (p / "guide_images" / "class-02" / "crop_1_1.webp").write_bytes(b"img")
    (p / "guide_cache").mkdir()
    (p / "guide_cache" / "c.json").write_text("{}")
    (p / "text").mkdir()
    (p / "text" / "lecture.txt").write_text("raw text copy: not needed")
    for f in ("sections.jsonl", "openstax_sections.jsonl", "guide_chunks.jsonl", "guide_slides.jsonl"):
        (p / f).write_text("{}\n")
    (p / "openstax_url_check.json").write_text("{}")
    (d / "dissection_guides_map.json").write_text("{}")
    (d / "raw" / "notes").mkdir(parents=True)
    (d / "raw" / "notes" / "Lecture 01.docx").write_bytes(b"original")
    (d / "users.json").write_text("{\"inglis\": 1}")
    (d / "chats.db").write_bytes(b"private chats")
    con = make_wal_db(d / "guide_annotations.db", 5)
    con.close()
    r.mkdir()
    (r / "factcheck_all.json").write_text("{}")
    (r / "secret_notes_quotes.json").write_text("{}")
    return d, r


def load_data(fake, *args):
    d, r = fake
    return subprocess.run([str(DOCKER / "load_data.sh"), "--source", str(d), "--reports", str(r), *args], capture_output=True, text=True, timeout=120)


def test_load_data_dry_run_lists_the_minimum_and_builds_nothing(fake_data):
    res = load_data(fake_data, "--dry-run")
    assert res.returncode == 0, res.stderr
    assert "index_versions/v7/" in res.stdout and "index_versions/v6" not in res.stdout and "Not copied: raw/" in res.stdout and "dry run" in res.stdout


def test_load_data_stage_only_has_the_right_layout_and_matching_checksums(fake_data, tmp_path):
    stage = tmp_path / "stage"
    res = load_data(fake_data, "--stage-only", str(stage))
    assert res.returncode == 0, res.stdout + res.stderr
    names = {str(p.relative_to(stage)) for p in stage.rglob("*")}
    assert os.path.islink(stage / "index") and os.readlink(stage / "index") == "index_versions/v7"       # the link survives, relative
    assert "index_versions/v7/chunks.jsonl" in names and "reports/factcheck_all.json" in names and "processed/guide_images/class-02/crop_1_1.webp" in names
    assert "guide_annotations.db" in names and "dissection_guides_map.json" in names
    for never in ("index_versions/v6", "raw", "users.json", "chats.db", "app_state.db", "processed/text", "reports/secret_notes_quotes.json"):
        assert not any(n == never or n.startswith(never + "/") for n in names), never
    assert not [n for n in names if n.endswith(("-wal", "-shm")) or "/._" in n or n.startswith("._")]
    marks = sqlite3.connect(str(stage / "guide_annotations.db"))
    assert marks.execute("SELECT count(*) FROM t").fetchone()[0] == 5 and marks.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    sums = (tmp_path / "stage.sha256").read_text().splitlines()
    import hashlib
    for line in sums:
        digest, path = line.split("  ", 1)
        assert hashlib.sha256((stage / path).read_bytes()).hexdigest() == digest


def test_load_data_does_not_change_the_source(fake_data, tmp_path):
    def snapshot(d):
        import hashlib
        return {str(p.relative_to(d)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.rglob("*")) if p.is_file() and not p.is_symlink()}
    before = snapshot(fake_data[0]), snapshot(fake_data[1])
    assert load_data(fake_data, "--stage-only", str(tmp_path / "s")).returncode == 0
    assert (snapshot(fake_data[0]), snapshot(fake_data[1])) == before                 # no -wal, -shm or any new file in the source folder


def test_load_data_names_what_is_missing(fake_data):
    (fake_data[0] / "processed" / "guide_slides.jsonl").unlink()
    res = load_data(fake_data, "--dry-run")
    assert res.returncode == 1 and "processed/guide_slides.jsonl" in res.stderr


def test_load_data_refuses_an_index_link_that_points_outside(fake_data):
    (fake_data[0] / "index").unlink()
    os.symlink("../elsewhere", fake_data[0] / "index")
    res = load_data(fake_data, "--dry-run")
    assert res.returncode == 1 and "outside" in res.stderr


def test_load_data_script_never_ships_secrets_by_name():
    body = read("deploy/docker/load_data.sh").split("set -euo", 1)[1]
    for item in ("app_state.db", "users.json", "chats.db", "quizzes.db", "question_log", "raw/"):
        assert f"$SRC/{item}" not in body and f'"$SRC/{item}' not in body, item


# ---- the benchmark helpers ---------------------------------------------------------------------------------------------------------------------------------------

def test_docker_stats_memory_parser():
    from scripts.loadtest import run_docker as D
    assert D.parse_mem("123.4MiB / 3GiB") == int(123.4 * (1 << 20))
    assert D.parse_mem("1.5GiB / 3GiB") == int(1.5 * (1 << 30))
    assert D.parse_mem("512B / 1GiB") == 512
    assert D.parse_mem("garbage") == 0


def test_log_privacy_finds_leaks_but_reports_only_counts(tmp_path):
    from scripts.loadtest import log_privacy as LP
    leak = tmp_path / "backend.log"
    question = "How do I find the femoral nerve in the lab?"
    password = "Temp-pass-1234567"
    token = "tok_" + "a1b2c3d4" * 4
    course = "The sartorius muscle arises from the anterior superior iliac spine and inserts on the upper medial tibia."
    leak.write_text("\n".join(['{"event": "request", "path": "/api/ask", "status": 200}', f"asked: {question.upper()}", f"login with {password}", f"Set-Cookie: session={token}",
                               f"passage: {course}", "Authorization: Bearer abcdefghijklmnop12345", 'body {"password": "hunter2hunter2"}']))
    res = LP.scan([leak], questions=[question], course_texts=[course], passwords=[password], tokens=[token], keys=["loadtest-fake-key"])
    assert not res["clean"]
    kinds = set(res["findings"])
    assert {"question text", "course text (an answer or a passage)", "password", "session cookie value"} <= kinds
    assert "Authorization or Bearer header value" in kinds and "a field called password with a value" in kinds
    dumped = json.dumps(res)
    for secret in (question, password, token, course, "hunter2hunter2", "abcdefghijklmnop12345"):
        assert secret.lower() not in dumped.lower()                                   # counts only: the report cannot leak what it looks for


def test_log_privacy_clean_log(tmp_path):
    from scripts.loadtest import log_privacy as LP
    ok = tmp_path / "backend.log"
    ok.write_text('{"event": "request", "request_id": "ab12", "method": "POST", "path": "/api/ask", "status": 200, "duration_ms": 812, "role": "student"}\n' * 50)
    res = LP.scan([ok], questions=["How do I find the femoral nerve in the lab?"], course_texts=["x" * 80], passwords=["Temp-pass-1234567"], tokens=["tok_" + "a" * 32], keys=["loadtest-fake-key"])
    assert res["clean"] and res["files"] == {"backend.log": 50}


def test_the_new_load_profile_exists_and_has_a_shape():
    from scripts.loadtest import run as R
    assert R.PROFILES["A10"]["scenario"] == "A10" and R.PROFILES["A10"]["seconds"] == 780
    src = (ROOT / "scripts" / "loadtest" / "locustfile.py").read_text()
    assert '"A10": [(180, 100, 100 / 180), (780, 100, 5)]' in src


def test_the_docs_exist_and_cover_the_required_parts():
    d = read("docs/DEPLOY_DOCKER.md")
    for needle in ("sudo ss -tlnp", "rollback", "Class-day checklist", "docker context create", "load_data.sh", "tools/bootstrap_professor.py", "tools/roster_import.py", "tools/check_bullsai.py",
                   "tools/smoke_test.py", "nginx_server_block.conf", "certbot", "UBIT"):
        assert needle in d, needle


# ---- the droplet files (host nginx, pre-flight, docs) -----------------------------------------------------------------------------------------------------------

def test_host_nginx_file_is_a_snippet_for_the_existing_block_not_a_second_server_block():
    c = read("deploy/docker/host_nginx_drstuart.conf")
    live = "\n".join(l for l in c.splitlines() if not l.lstrip().startswith("#"))
    assert "proxy_pass http://127.0.0.1:18082;" in live
    assert live.count("proxy_read_timeout 300s") == 1 and "proxy_send_timeout 300s" in live and "client_max_body_size 64m" in live and "proxy_buffering off" in live
    assert "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for" in live
    assert not re.search(r"^\s*server\s*\{", live, re.M) and "server_name" not in live and "listen" not in live       # a second block with this name would be ignored by nginx
    assert "conflicting server name" in c and "ALREADY has a server block" in c and "ask_inglis_professor" in c
    for step in ("sudo grep -rln drstuart /etc/nginx/", "server_name.*drstuart", "sudo ss -tlnp | grep 18082", "sudo cp -a /etc/nginx", "sudo nginx -t", "sudo systemctl reload nginx", "ROLLBACK",
                 "sudo certbot certificates", "instructor's OK", "ssl_certificate"):
        assert step in c, step
    assert "systemctl restart" not in c and "inglis.gansonstreet.com" in c            # it names the other site only to say it is never touched
    assert c.index("sudo grep -rln drstuart") < c.index("sudo cp -a /etc/nginx") < c.index("sudo nginx -t") < c.index("sudo systemctl reload nginx")


def test_the_guide_edits_the_existing_block_and_checks_for_the_warning():
    d = read("docs/DEPLOY_DOCKER.md")
    part = d.split("### 7A.")[1].split("### 7B.")[0]
    for needle in ("sudo grep -rln drstuart /etc/nginx/", "server_name.*drstuart", "already has", "conflicting server name", "ask_inglis_professor", "instructor's OK", "sudo certbot certificates",
                   "skip certbot", "systemctl reload nginx", "never restart", "127.0.0.1:18082", "Rollback"):
        assert needle in part, needle
    assert "sudo cp deploy/docker/host_nginx_drstuart.conf /etc/nginx" not in d and "ln -s /etc/nginx/sites-available" not in d       # no second server block is installed
    assert part.index("sudo grep -rln") < part.index("sudo cp -a /etc/nginx") < part.index("sudo nginx -t") < part.index("systemctl reload nginx")


def test_preflight_script_is_read_only():
    text = read("deploy/docker/preflight_droplet.sh")
    code = "\n".join(l.split("#")[0] for l in text.splitlines() if not l.lstrip().startswith("#"))
    code = re.sub(r"(say|echo|printf)\s+(\"[^\"]*\"|'[^']*')", "", code)             # text that is only printed
    for bad in (r"\brm\b", r"\bmv\b", r"\bcp\b", r"\bchmod\b", r"\bchown\b", r"\bkill\b", r"systemctl", r"\bdocker (run|rm|stop|start|restart|kill|exec|create|pull|build|compose (up|down)|network (create|rm)|volume (create|rm)|system prune|image prune)",
                r"\bapt\b", r"\btee\b", r"[^-=2]>\s*[^&/ ]", r">>", r"nginx -s", r"\bsed -i"):
        assert not re.search(bad, code), bad
    assert "nginx -t" in code and "ss -tln" in code and "18082" in code and "docker network ls" in code
    assert "conflicting server name" in text and "grep -rln drstuart /etc/nginx/" in code and "server_name.*drstuart" in code and "sudo -n" in code
    assert subprocess.run(["bash", "-n", str(DOCKER / "preflight_droplet.sh")]).returncode == 0


def test_the_guide_has_the_never_box_and_the_safe_habits():
    d = read("docs/DEPLOY_DOCKER.md")
    box = d.split("## Part 0.")[0]
    for needle in ("NEVER ON THE SHARED DROPLET", "docker system prune", "docker volume prune", "docker network prune", "docker image prune", "docker rm -f", "outside this folder", "nginx -t",
                   "ports 80 or 443", "docker context show", "-p anatovision"):
        assert needle in box, needle
    assert "dc() { echo" in d and "docker compose -p anatovision --env-file .env.production" in d
    assert "sudo ss -tlnp | grep 18082" in d and "docker network create web" in d and "only if it is missing" in d.lower() and "preflight_droplet.sh" in d
    assert not re.search(r"docker compose (up|down|build|stop|restart|start|exec|logs|ps|run)\b", d.split("## Part 0.")[1])       # every compose command in the guide goes through dc (project name + context line)


# ---- class day on the laptop: the tunnel and the replacement nginx block --------------------------------------------------------------------------------------------

def test_tunnel_script_has_the_agreed_ssh_options_and_stops_on_ctrl_c():
    t = read("deploy/docker/tunnel_to_droplet.sh")
    code = "\n".join(l for l in t.splitlines() if not l.lstrip().startswith("#"))
    for needle in ("caffeinate -dimsu", "ssh -N", "ServerAliveInterval=30", "ServerAliveCountMax=3", "ExitOnForwardFailure=yes", "127.0.0.1:$REMOTE_PORT:127.0.0.1:$LOCAL_PORT",
                   "REMOTE_PORT:-18083", "LOCAL_PORT:-18082", "trap stop INT TERM", "reconnecting"):
        assert needle in code, needle
    assert "0.0.0.0" not in code and "-L " not in code and "GatewayPorts" not in code           # loopback on both ends, nothing opened to the internet
    assert subprocess.run(["bash", "-n", str(DOCKER / "tunnel_to_droplet.sh")]).returncode == 0
    assert (DOCKER / "tunnel_to_droplet.sh").stat().st_mode & 0o111


def test_tunnel_nginx_block_proxies_to_18083_and_keeps_the_certificate_lines():
    c = read("deploy/docker/host_nginx_drstuart_tunnel.conf")
    live = "\n".join(l for l in c.splitlines() if not l.lstrip().startswith("#"))
    assert "proxy_pass http://127.0.0.1:18083;" in live and "client_max_body_size 64m" in live and "proxy_read_timeout 300s" in live and "proxy_buffering off" in live
    assert "listen 443 ssl;" in live and "ssl_certificate /etc/letsencrypt/live/drstuart.gansonstreet.com/fullchain.pem;" in live and "ssl_certificate_key" in live
    assert "return 302" not in live and "ask_inglis_professor" not in live and "18081" not in live          # the old redirect and the old upstream are gone
    assert "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for" in live and "proxy_set_header X-Real-IP $remote_addr" in live
    assert "systemctl restart" not in c and c.index("sudo nginx -t") < c.index("sudo systemctl reload nginx")
    guide = read("docs/CLASS_DAY_LAPTOP.md")
    assert "tunnel_to_droplet.sh" in guide and "colima start" in guide and "18083" in guide and "18082" in guide
