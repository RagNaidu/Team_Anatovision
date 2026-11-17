"""Concurrency probe (no network, no real gateway): N students ask at once against a fake gateway that takes DELAY seconds per call, while one
client polls GET /api/auth/me and GET /api/health. Prints how long the light endpoints took and what the asks returned.

    .venv/bin/python scripts/concurrency_probe.py [--n 50] [--delay 2.0] [--seconds-limit 120]

It uses only create_app, the users file and the public API, so it runs unchanged against older commits (compare light-endpoint latency before and after)."""
import argparse
import json
import os
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--delay", type=float, default=2.0)
    ap.add_argument("--cap", type=int, default=0, help="the fake gateway refuses calls beyond this many in flight (0 = no cap)")
    ap.add_argument("--show", action="store_true", help="print the first ask response")
    args = ap.parse_args()
    shown = []
    tmp = Path(tempfile.mkdtemp(prefix="probe_"))
    os.environ.update({"ANATOVISION_API_SESSIONS_PATH": str(tmp / "sessions.db"), "ANATOVISION_USERS_PATH": str(tmp / "users.json"),
                       "GRADER_MODE": "off", "RERANK": "off", "WEB_FALLBACK": "off", "REQUEST_LOG": "off",
                       "BULLSAI_API_KEY": "probe-key", "BULLSAI_BASE_URL": "http://127.0.0.1:9/v1", "ANATOVISION_DEMO": "0"})
    import httpx
    import socket
    import uvicorn
    from src import auth, chat_store, guide_store, service, usage
    from src.modes import qa
    from src.quiz import store as quiz_store
    from tests.grader_fakes import Gateway
    from tests.test_service import CLOSING, FakeSearcher, chunk, reply
    HAND = "Lecture 09 - The Hand"
    CITE = f"[{HAND} > Walls]"

    class NotesSearcher(FakeSearcher):
        note_lectures = frozenset({HAND})
    from src import answer_cache, appstate, gateway, grader, ratelimit
    appstate.DB_PATH, appstate.LEGACY_DIR = tmp / "app_state.db", tmp
    gateway.DB_PATH, ratelimit.DB_PATH = tmp / "gateway_usage.db", tmp / "ratelimit.db"            # nothing of this probe is written to the real data/ folder
    answer_cache.DB_PATH, grader.DB_PATH = tmp / "answer_cache.db", tmp / "grader_cache.db"
    chat_store.DB_PATH, guide_store.DB_PATH, quiz_store.DB_PATH = tmp / "chats.db", tmp / "g.db", tmp / "q.db"
    qa.load_context = lambda: {"confirmed": [], "doubtful": [], "fixes": []}
    pw = "correct-horse-battery"
    auth.save_users({f"s{i}": auth.new_record(f"S{i}", "student", pw, [HAND]) for i in range(args.n)})

    state = {"cur": 0, "max": 0, "lock": threading.Lock()}

    class Slow(Gateway):
        def create(self, **kw):
            with state["lock"]:
                state["cur"] += 1
                state["max"] = max(state["max"], state["cur"])
                over = args.cap and state["cur"] > args.cap
            try:
                if over:
                    raise RuntimeError("gateway over capacity")
                time.sleep(args.delay)
                return super().create(**kw)
            finally:
                with state["lock"]:
                    state["cur"] -= 1

    gw = Slow(answers=[reply(f"The walls are six. {CITE}\n{CLOSING}")], grades=[])
    from app_api.main import create_app
    app = create_app(warm_runtime=False)
    app.state.runtime = service.Runtime(searcher=NotesSearcher([chunk("- The median nerve passes through the carpal tunnel.", lecture=HAND)]), next_of={}, client=gw, model="m")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()          # a REAL server: one event loop, one worker thread pool (a TestClient makes a new loop per request)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(base + "/api/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    if True:
        sessions = []
        for i in range(args.n):
            cl = httpx.Client(base_url=base, timeout=300)
            assert cl.post("/api/auth/login", json={"username": f"s{i}", "password": pw}).status_code == 200
            cid = cl.post("/api/chats").json()["id"]
            sessions.append((cl, cid))
        probe = httpx.Client(base_url=base, timeout=300)
        probe.post("/api/auth/login", json={"username": "s0", "password": pw})
        results, light, stop = [], [], threading.Event()

        def ask(cl, cid):
            t0 = time.perf_counter()
            r = cl.post("/api/ask", json={"chat_id": cid, "question": "walls?", "length": "brief"})
            body = {}
            try:
                body = r.json()
            except ValueError:
                pass
            results.append((r.status_code, body.get("error", "") or (body.get("kind", "") if body.get("kind") != "answer" else ""), time.perf_counter() - t0))
            if args.show and not shown:
                shown.append(body)

        def poll():
            while not stop.is_set():
                for path in ("/api/auth/me", "/api/health"):
                    t0 = time.perf_counter()
                    r = probe.get(path)
                    light.append((path, r.status_code, (time.perf_counter() - t0) * 1000))
                time.sleep(0.1)

        poller = threading.Thread(target=poll)
        poller.start()
        time.sleep(0.5)
        t0 = time.perf_counter()
        threads = [threading.Thread(target=ask, args=s) for s in sessions]
        [t.start() for t in threads]
        [t.join() for t in threads]
        total = time.perf_counter() - t0
        time.sleep(0.3)
        stop.set()
        poller.join()
    if shown:
        print(json.dumps(shown[0])[:600])
    server.should_exit = True
    me = sorted(ms for p, st, ms in light if p == "/api/auth/me")
    hp = sorted(ms for p, st, ms in light if p == "/api/health")
    q = lambda xs, f: xs[min(len(xs) - 1, int(len(xs) * f))] if xs else None
    codes = {}
    for st, err, _ in results:
        key = f"{st}{(' ' + err) if err else ''}"
        codes[key] = codes.get(key, 0) + 1
    print(json.dumps({"asks": args.n, "delay_s": args.delay, "total_s": round(total, 1), "ask_results": codes,
                      "slowest_ask_s": round(max(r[2] for r in results), 1), "max_gateway_in_flight": state["max"],
                      "auth_me_ms": {"n": len(me), "median": round(statistics.median(me), 1) if me else None, "p95": round(q(me, 0.95), 1) if me else None, "max": round(me[-1], 1) if me else None},
                      "health_ms": {"n": len(hp), "median": round(statistics.median(hp), 1) if hp else None, "max": round(hp[-1], 1) if hp else None}}, indent=1))


if __name__ == "__main__":
    main()
