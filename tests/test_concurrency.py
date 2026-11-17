"""50 students ask at once against a fake BullsAI that takes time per call, through a REAL uvicorn server (a TestClient makes a new event loop per request
and so cannot show thread starvation). While they ask, /api/health and /api/auth/me must stay fast; when the gateway is capped, a student must get a
503 "busy" in bounded time, never a hang. No real network or gateway: the fake lives in this process."""
import socket
import statistics
import threading
import time

import httpx
import pytest
import uvicorn

from app_api import config
from app_api.main import create_app
from app_api.sessions import SessionStore
from src import auth, gateway, service
from tests.grader_fakes import ANSWER_MODEL, Gateway
from tests.test_api import HAND, NOTE_TEXT, NotesSearcher
from tests.test_service import CLOSING, chunk, reply

N = 50
PW = "correct-horse-battery"


class Slow(Gateway):
    """Each model call takes `delay` seconds; more than `cap` calls at once are refused (a gateway with its own limit)."""

    def __init__(self, delay, cap=0, **kw):
        super().__init__(**kw)
        self.delay, self.cap, self.cur, self.max_cur, self.lock = delay, cap, 0, 0, threading.Lock()

    def create(self, **kw):
        with self.lock:
            self.cur += 1
            self.max_cur = max(self.max_cur, self.cur)
            over = self.cap and self.cur > self.cap
        try:
            if over:
                raise RuntimeError("the gateway refused: over capacity")
            time.sleep(self.delay)
            return super().create(**kw)
        finally:
            with self.lock:
                self.cur -= 1


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setenv("RATE_ASK_PER_MIN", "0")
    monkeypatch.setenv("RATE_ASK_PER_HOUR", "0")
    monkeypatch.setattr(service.qa, "load_context", lambda: {"confirmed": [], "doubtful": [], "fixes": []})
    auth.save_users({f"s{i}": auth.new_record(f"S{i}", "student", PW, [HAND]) for i in range(N)})
    made = {}

    def start(delay, cap=0, max_inflight=8, queue_timeout=15):
        monkeypatch.setenv("GATEWAY_MAX_INFLIGHT", str(max_inflight))
        monkeypatch.setenv("GATEWAY_QUEUE_TIMEOUT_S", str(queue_timeout))
        monkeypatch.setenv("GRADER_MODE", "off")
        gateway.reset()
        gw = Slow(delay, cap, answers=[reply(f"The median nerve passes through the carpal tunnel. [{HAND} > Walls]\n{CLOSING}")])
        app = create_app(warm_runtime=False)
        app.state.runtime = service.Runtime(searcher=NotesSearcher([chunk(NOTE_TEXT, lecture=HAND)]), next_of={}, client=gw, model=ANSWER_MODEL)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        threading.Thread(target=srv.run, daemon=True).start()
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                if httpx.get(base + "/api/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.05)
        store = SessionStore(tmp_path / "sessions.db")
        made.update(srv=srv, base=base, gw=gw, store=store)
        return made

    yield start
    if "srv" in made:
        made["srv"].should_exit = True
        time.sleep(0.3)


def storm(srv, n=N):
    """n students ask at once; one more client polls /api/auth/me and /api/health. -> (asks, light-endpoint latencies in ms, total seconds)."""
    base, store = srv["base"], srv["store"]
    clients = []
    for i in range(n):
        c = httpx.Client(base_url=base, timeout=60, cookies={config.COOKIE_NAME: store.create(f"s{i}")})
        clients.append((c, c.post("/api/chats").json()["id"]))
    probe = httpx.Client(base_url=base, timeout=60, cookies={config.COOKIE_NAME: store.create("s0")})
    asks, light, stop = [], [], threading.Event()

    def ask(c, cid):
        t0 = time.perf_counter()
        r = c.post("/api/ask", json={"chat_id": cid, "question": "carpal tunnel?", "length": "brief"})
        asks.append((r.status_code, r.json().get("error", "") if r.status_code != 200 else "", r.headers.get("retry-after"), time.perf_counter() - t0))

    def poll():
        while not stop.is_set():
            for path in ("/api/health", "/api/auth/me"):
                t0 = time.perf_counter()
                r = probe.get(path)
                light.append((path, r.status_code, (time.perf_counter() - t0) * 1000))
            time.sleep(0.05)
    poller = threading.Thread(target=poll)
    poller.start()
    time.sleep(0.3)
    t0 = time.perf_counter()
    ts = [threading.Thread(target=ask, args=cc) for cc in clients]
    [t.start() for t in ts]
    [t.join(timeout=60) for t in ts]
    total = time.perf_counter() - t0
    stop.set()
    poller.join()
    return asks, light, total


def test_fifty_asks_never_starve_the_light_endpoints(server):
    srv = server(delay=0.6, max_inflight=8)
    asks, light, total = storm(srv)
    assert len(asks) == N and {a[0] for a in asks} == {200}
    assert srv["gw"].max_cur <= 8                                            # the gateway limiter held
    me = [ms for p, st, ms in light if p == "/api/auth/me"]
    health = [ms for p, st, ms in light if p == "/api/health"]
    assert all(st == 200 for p, st, ms in light)
    assert len(me) >= 5 and max(me) < 300 and max(health) < 300, (statistics.median(me), max(me), max(health))


def test_a_gateway_capped_at_four_gives_503_busy_in_bounded_time_not_a_hang(server):
    srv = server(delay=1.0, cap=4, max_inflight=4, queue_timeout=1)
    asks, light, total = storm(srv)
    codes = {}
    for st, err, _ra, _t in asks:
        codes[(st, err)] = codes.get((st, err), 0) + 1
    assert len(asks) == N, codes                                              # everyone got an answer of some kind
    assert set(codes) <= {(200, ""), (503, "busy")}, codes
    assert codes.get((200, ""), 0) >= 4 and codes.get((503, "busy"), 0) >= 20, codes
    assert all(ra == "10" for st, err, ra, _t in asks if st == 503)
    assert max(t for *_x, t in asks) < 12 and total < 15                      # bounded: queue limit 1 s + 1 s of work, nowhere near a hang
    assert srv["gw"].max_cur <= 4                                              # the fake gateway was never over its own cap, so nothing was refused by it
    assert max(ms for p, st, ms in light if p == "/api/auth/me") < 300
