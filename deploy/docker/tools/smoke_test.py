"""A quick "is it working" check of the running stack, from inside the backend container (standard library only).

  docker compose exec backend python tools/smoke_test.py                       # backend + the front-end container, no model call
  docker compose exec backend python tools/smoke_test.py --real-ask            # also signs in and asks ONE real question (one real gateway call: about 3 BullsAI requests)
  options: --backend URL (default http://127.0.0.1:8000)  --frontend URL (default http://anatovision-frontend:8080, or --no-frontend)  --wait SECONDS (default 120)
  --real-ask reads SMOKE_USERNAME / SMOKE_PASSWORD from the environment, or asks for them (the password is not shown).

Prints one line per check and exits 0 only if all passed. Never prints a cookie, password or answer text.
"""
import getpass
import json
import os
import sys
import time
import urllib.error
import urllib.request

RESULTS = []


def get(url, method="GET", body=None, headers=None, timeout=15):
    """-> (status, headers dict (lower-case keys), body bytes). A connection problem is status 0."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={**({"Content-Type": "application/json"} if data else {}), **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()
    except (urllib.error.URLError, OSError):
        return 0, {}, b""


def check(name, ok, detail=""):
    RESULTS.append(ok)
    print(("  [ok]   " if ok else "  [FAIL] ") + name + (f"  ({detail})" if detail else ""))
    return ok


def wait_ready(base, seconds):
    t0 = time.time()
    while time.time() - t0 < seconds:
        s, _, _ = get(base + "/api/ready", timeout=5)
        if s == 200:
            return True, time.time() - t0
        time.sleep(2)
    return False, time.time() - t0


def backend_checks(base, wait):
    print(f"Backend {base}")
    s, h, b = get(base + "/api/health")
    check("health answers 200", s == 200 and b'"ok"' in b, f"status {s}")
    ok, secs = wait_ready(base, wait)
    check("ready (search index, embedding model, databases, an account)", ok, f"{secs:.0f} s" if ok else "still 503 after the wait: docker compose logs backend")
    check("every response carries X-Request-ID", bool(h.get("x-request-id")))
    for path in ("/api/docs", "/api/redoc", "/api/openapi.json"):
        s, _, _ = get(base + path)
        check(f"{path} is hidden", s == 404, f"status {s}")
    s, _, b = get(base + "/api/meta")
    try:
        meta = json.loads(b)
    except ValueError:
        meta = {}
    check("meta is served and holds no secret", s == 200 and "version" in meta and "key" not in json.dumps(meta).lower(), f"status {s}")
    s, _, _ = get(base + "/api/auth/me")
    check("anonymous /auth/me is 401", s == 401, f"status {s}")
    s, h, _ = get(base + "/api/auth/login", method="POST", body={"username": "smoke-no-such-user", "password": "wrong-wrong-wrong"})
    check("a wrong sign-in is 401 (not 5xx)", s in (401, 429), f"status {s}")


def frontend_checks(base):
    print(f"Front end {base}")
    s, h, b = get(base + "/")
    check("the page is served", s == 200 and b'id="root"' in b, f"status {s}")
    if s == 0:
        print("         the front-end container is not reachable from here: is it running (docker compose ps) and on the same network?")
        return
    check("/healthz answers", get(base + "/healthz")[0] == 200)
    s, _, b = get(base + "/guide/some/deep/link")
    check("a deep link falls back to the app page", s == 200 and b'id="root"' in b, f"status {s}")
    for path in ("/docs", "/redoc", "/openapi.json", "/api/docs", "/api/redoc", "/api/openapi.json"):
        check(f"{path} is 404", get(base + path)[0] == 404)
    check("a missing built file is 404, not the app page", get(base + "/assets/does-not-exist.js")[0] == 404)
    check("a dotfile is 404", get(base + "/.env")[0] == 404)
    _, h, _ = get(base + "/")
    check("strict Content-Security-Policy", "default-src 'self'" in h.get("content-security-policy", "") and "frame-ancestors 'none'" in h.get("content-security-policy", ""))
    check("X-Frame-Options, nosniff, Referrer-Policy", h.get("x-frame-options") == "DENY" and h.get("x-content-type-options") == "nosniff" and bool(h.get("referrer-policy")))
    check("no nginx version in the Server header", "/" not in h.get("server", ""), h.get("server", ""))
    s, h, b = get(base + "/api/health")
    check("/api/health through nginx", s == 200 and b'"ok"' in b, f"status {s}")
    s, h, _ = get(base + "/api/auth/me")
    check("/api/ through nginx reaches the backend (401, X-Request-ID)", s == 401 and bool(h.get("x-request-id")), f"status {s}")


def real_ask(base):
    print("One real question (this IS a real BullsAI call)")
    user = os.environ.get("SMOKE_USERNAME") or input("  username: ").strip()
    password = os.environ.get("SMOKE_PASSWORD") or getpass.getpass("  password (not shown): ")
    s, h, b = get(base + "/api/auth/login", method="POST", body={"username": user, "password": password})
    if not check("sign in", s == 200, f"status {s}"):
        return
    cookie = h.get("set-cookie", "").split(";")[0]
    hdr = {"Cookie": cookie}
    s, _, b = get(base + "/api/chats", method="POST", body={}, headers=hdr)
    chat = json.loads(b).get("id") if s in (200, 201) else None
    if not check("new chat", bool(chat), f"status {s}"):
        return
    t = time.time()
    s, _, b = get(base + "/api/ask", method="POST", body={"chat_id": chat, "question": "What is the carpal tunnel?", "length": "brief"}, headers=hdr, timeout=100)
    took = time.time() - t
    try:
        msg = json.loads(b)
    except ValueError:
        msg = {}
    kind = msg.get("kind") or msg.get("type") or "?"
    check("the question got an answer message", s == 200 and bool(msg), f"status {s}, kind {kind}, {took:.1f} s")
    if s == 503:
        print("         503 busy or timed out: the gateway may be slow or limited: run tools/check_bullsai.py --request")
    get(base + "/api/auth/logout", method="POST", body={}, headers=hdr)


def main(argv):
    def opt(name, default):
        return argv[argv.index(name) + 1] if name in argv else default
    backend = opt("--backend", "http://127.0.0.1:8000").rstrip("/")
    frontend = opt("--frontend", "http://anatovision-frontend:8080").rstrip("/")
    wait = int(opt("--wait", "120"))
    backend_checks(backend, wait)
    if "--no-frontend" not in argv:
        frontend_checks(frontend)
    if "--real-ask" in argv:
        real_ask(backend)
    bad = RESULTS.count(False)
    print(f"\n{len(RESULTS) - bad} of {len(RESULTS)} checks passed." + ("" if not bad else f" {bad} FAILED: docker compose logs backend frontend"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
