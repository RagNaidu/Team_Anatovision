"""Step 9-D container checks that are not load: the client-address tests through the real nginx + backend containers, and a production-mode start. LOCAL ONLY
(docker-compose.localtest.yml, a throw-away volume of the SYNTHETIC course, no real gateway, never the real data/). Run through scripts/loadtest/run_docker.py."""
import json
import os
import tempfile
import time
import urllib.request
from pathlib import Path

from scripts.loadtest import log_privacy, run as R
from scripts.loadtest import run_docker as D

RESULTS = D.ROOT / "eval" / "loadtests"


def post_login(base, username, password, **headers):
    req = urllib.request.Request(base + "/api/auth/login", method="POST", data=json.dumps({"username": username, "password": password}).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    try:
        return urllib.request.urlopen(req, timeout=15).status
    except urllib.error.HTTPError as e:
        return e.code


def _status(url):
    """The port is published before the app is up: a refused or cut connection just means "not yet"."""
    try:
        return R.http("GET", url, timeout=3)[0]
    except OSError as exc:
        return type(exc).__name__
    except Exception as exc:                       # http.client.RemoteDisconnected and friends
        return type(exc).__name__


def _stack(extra_env, fake_port):
    """Throw-away synthetic data in the local volume, the test professor, the stack up with the extra environment. -> (compose args prefix, env, override path)."""
    base = R.BASE / "base"
    if not (base / "data" / "index" / "chunks.jsonl").exists():
        import subprocess
        subprocess.run([R.PY, "-m", "scripts.loadtest.dataset", str(base)], cwd=D.ROOT, check=True, env={**os.environ, "HF_HUB_OFFLINE": "1"})
    work = Path(tempfile.mkdtemp(prefix="anatovision-lt-spoof-"))
    import shutil
    shutil.copytree(base, work / "base")
    D.stream_into_volume(work / "base" / "data")
    shutil.rmtree(work, ignore_errors=True)
    override = Path(tempfile.mkdtemp(prefix="anatovision-lt-override-")) / "override.yml"
    lines = ["services:", "  backend:", "    environment:"] + [f'      {k}: "{v}"' for k, v in extra_env.items()]
    override.write_text("\n".join(lines) + "\n")
    env = {**os.environ, "LT_FAKE_PORT": str(fake_port), "LT_PORT": str(D.PORT)}
    return override, env


def _compose(override, env, *args):
    return D.sh(["docker", "compose", "-f", str(D.COMPOSE_FILE), "-f", str(override), *args], cwd=D.ROOT, env=env)


def _run_with(extra_env):
    pw = "Lt-prof-" + os.urandom(6).hex()
    override, env = _stack(extra_env, 9101)
    pre = _compose(override, {**env, "LT_PW": pw}, "run", "--rm", "-T", "--no-deps", "-e", "LT_PW", "backend", "python", "-m", "src.auth", "create-professor", "loadprof", "--password-env", "LT_PW")
    if pre.returncode:
        raise RuntimeError(pre.stderr[-300:])
    up = _compose(override, env, "up", "-d")
    if up.returncode:
        raise RuntimeError(up.stderr[-400:])
    base = f"http://127.0.0.1:{D.PORT}"
    t0 = time.time()
    while time.time() - t0 < 300 and _status(base + "/api/ready") != 200:
        time.sleep(2)
    return base, pw, override, env


def spoof():
    """The client address through the two nginx hops and the backend. The host plays the instructor's proxy (it connects from a private Docker address, so the inner nginx believes the
    X-Forwarded-For it sends)."""
    out = {}
    wrong = "wrong-password-x"
    # (1) default trust: two real clients behind the proxy have separate login counters
    base, pw, override, env = _run_with({"LOGIN_IP_MAX": "3"})
    try:
        a, b = {"X-Forwarded-For": "203.0.113.5"}, {"X-Forwarded-For": "198.51.100.9"}
        res_a = [post_login(base, f"nobody{i}", wrong, **a) for i in range(4)]
        out["default_trust"] = {"client_A_four_wrong_logins": res_a, "client_B_after_A_is_blocked": post_login(base, "nobody-b", wrong, **b),
                                "client_A_again": post_login(base, "nobody-a2", wrong, **a), "client_B_correct_login": post_login(base, "loadprof", pw, **b)}
        out["default_trust"]["pass"] = (res_a == [401, 401, 401, 429] and out["default_trust"]["client_B_after_A_is_blocked"] == 401 and out["default_trust"]["client_A_again"] == 429
                                        and out["default_trust"]["client_B_correct_login"] == 200)
    finally:
        _compose(override, env, "down")
    # (2) nobody trusted (TRUSTED_PROXY_CIDRS does not match any container): the headers are ignored, so changing them cannot evade the limit
    base, pw, override, env = _run_with({"LOGIN_IP_MAX": "3", "TRUSTED_PROXY_CIDRS": "203.0.113.0/24"})
    try:
        res = [post_login(base, f"nobody{i}", wrong, **{"X-Forwarded-For": f"198.51.100.{i + 1}", "X-Real-IP": f"198.51.100.{i + 1}"}) for i in range(4)]
        later = post_login(base, "loadprof", pw, **{"X-Forwarded-For": "192.0.2.77"})
        out["untrusted_peer"] = {"four_wrong_logins_each_claiming_another_address": res, "correct_login_claiming_a_fresh_address": later, "pass": res == [401, 401, 401, 429] and later == 429}
    finally:
        _compose(override, env, "down")
        D.sh(["docker", "volume", "rm", "-f", D.VOLUME])
    out["pass"] = out["default_trust"]["pass"] and out["untrusted_peer"]["pass"]
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "docker_spoof.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))
    return out


def production_start():
    """APP_ENV=production in the container with a dummy https gateway: it must start, become ready, pass the smoke test, and its log must hold no secret."""
    name = "anatovision-lt-prod"
    base = R.BASE / "base"
    import shutil
    work = Path(tempfile.mkdtemp(prefix="anatovision-lt-prod-"))
    shutil.copytree(base, work / "base")
    D.stream_into_volume(work / "base" / "data")
    shutil.rmtree(work, ignore_errors=True)
    secret_key, secret_pw = "dummy-key-" + os.urandom(8).hex(), "Boot-" + os.urandom(8).hex()
    D.sh(["docker", "rm", "-f", name])
    r = D.sh(["docker", "run", "-d", "--name", name, "-v", f"{D.VOLUME}:/data", "-e", "APP_ENV=production", "-e", "API_COOKIE_SECURE=1", "-e", "ANATOVISION_DEMO=0", "-e", "LLM_PROVIDER=bullsai",
              "-e", f"BULLSAI_API_KEY={secret_key}", "-e", "BULLSAI_BASE_URL=https://gateway.invalid/v1", "-e", "BULLSAI_ALLOWED_HOSTS=gateway.invalid", "-e", "BOOTSTRAP_PROFESSOR_USERNAME=prof1",
              "-e", f"BOOTSTRAP_PROFESSOR_PASSWORD={secret_pw}", "-e", "WEB_FALLBACK=off", "-e", "GATEWAY_MAX_INFLIGHT=8", "-e", "ASK_MAX_CONCURRENT=8", "anatovision-backend:localtest"])
    out = {"started": r.returncode == 0}
    try:
        t0 = time.time()
        health = ""
        while time.time() - t0 < 240:
            health = D.sh(["docker", "inspect", "--format", "{{.State.Health.Status}}", name]).stdout.strip()
            if health == "healthy":
                break
            time.sleep(3)
        out["healthcheck"] = health
        out["seconds_to_healthy"] = round(time.time() - t0, 1)
        smoke = D.sh(["docker", "exec", name, "python", "/app/tools/smoke_test.py", "--no-frontend", "--wait", "60"])
        out["smoke_test_tail"] = smoke.stdout.strip().splitlines()[-1] if smoke.stdout.strip() else smoke.stderr[-200:]
        out["smoke_test_exit"] = smoke.returncode
        who = D.sh(["docker", "exec", name, "id", "-u"]).stdout.strip()
        out["runs_as_uid"] = who
        net = D.sh(["docker", "exec", name, "python", "/app/tools/check_bullsai.py"])
        out["check_bullsai_exit"] = net.returncode
        out["check_bullsai_says"] = [l for l in net.stdout.splitlines() if "DNS" in l or "TELL" in l or "Tell UBIT" in l][:3]
        logs = D.sh(["docker", "logs", name])
        (RESULTS / "docker_production_start.log").write_text(logs.stdout + logs.stderr)
        priv = log_privacy.scan([RESULTS / "docker_production_start.log"], passwords=[secret_pw], keys=[secret_key])
        out["log_has_no_key_or_bootstrap_password"] = priv["clean"]
    finally:
        D.sh(["docker", "rm", "-f", name])
        D.sh(["docker", "volume", "rm", "-f", D.VOLUME])
    out["pass"] = bool(out["started"] and out.get("healthcheck") == "healthy" and out.get("smoke_test_exit") == 0 and out.get("log_has_no_key_or_bootstrap_password") and out.get("runs_as_uid") == "10001")
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "docker_production_start.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))
    return out
