"""Locust scenarios for AnatoVision (run by scripts/loadtest/run.py; see docs/LOAD_TEST.md).

Env (set by the runner): LT_CREDS (csv username,password of the students; a professor row has role professor), LT_QUESTIONS (json), LT_SCENARIO (A B C D E F cache smoke),
LT_OUT (results dir), LT_ROLE (student|professor: which user class this process runs).

A StudentUser behaves like the front end: sign in (and change the temporary password, as a new account must), load the chat list, then every 20 to 60 seconds does ONE action:
ask (60%: a new chat or a follow-up in the open chat, polling GET /api/ask/status/<id> every 1.5 s while it waits, the 85 s browser limit, ONE automatic retry after a 503 busy
like the real client), thumbs, open the chat history, open the Guide list, rarely build a quiz. Every request is written to $LT_OUT/requests.jsonl.
"""
import csv
import json
import os
import random
import time
import uuid

import gevent
from locust import HttpUser, LoadTestShape, between, events, task

OUT = os.environ.get("LT_OUT", "/tmp/lt_out")
SCENARIO = os.environ.get("LT_SCENARIO", "smoke")
ROLE = os.environ.get("LT_ROLE", "student")
_q = json.load(open(os.environ["LT_QUESTIONS"])) if os.environ.get("LT_QUESTIONS") else {"answerable_and_not": ["What does the sartorius do?"], "lecture_ids": []}
QUESTIONS, LECTURES = _q["answerable_and_not"], _q["lecture_ids"]
ASK_TIMEOUT = 85.0
POLL_S = 1.5
_creds = []
_next = [0]
os.makedirs(OUT, exist_ok=True)
_log = open(os.path.join(OUT, f"requests_{ROLE}.jsonl"), "a", buffering=1)
START = time.time()


def creds(role):
    if not _creds:
        with open(os.environ["LT_CREDS"]) as f:
            _creds.extend(r for r in csv.DictReader(f))
    rows = [r for r in _creds if r["role"] == role]
    i = _next[0] % len(rows)
    _next[0] += 1
    return rows[i]


@events.request.add_listener
def on_request(request_type, name, response_time, response_length, response, context, exception, **kw):
    code = getattr(response, "status_code", 0) if response is not None else 0
    err = ""
    try:
        if response is not None and code >= 400:
            err = (response.json() or {}).get("error", "")[:40]
    except Exception:
        pass
    _log.write(json.dumps({"t": round(time.time() - START, 2), "name": name, "ms": round(response_time, 1), "status": code, "error": err or (type(exception).__name__ if exception else ""),
                           "rid": (response.headers.get("X-Request-ID") if response is not None and getattr(response, "headers", None) else ""),
                           **({"extra": context} if isinstance(context, dict) else {})}) + "\n")


class Base(HttpUser):
    abstract = True
    wait_time = between(20, 60)
    role = "student"

    def on_start(self):
        c = creds(self.role)
        self.username, self.password = c["username"], c["password"]
        self.chat = None
        self.sign_in()

    def sign_in(self):
        with self.client.post("/api/auth/login", json={"username": self.username, "password": self.password}, name="POST /api/auth/login", catch_response=True) as r:
            if r.status_code != 200:
                r.failure(f"login {r.status_code}")
                return
            user = r.json().get("user", {})
        if user.get("must_change_password"):
            new = "Lt-" + uuid.uuid4().hex[:16]
            self.client.post("/api/auth/change-password", json={"current_password": self.password, "new_password": new}, name="POST /api/auth/change-password")
            self.password = new                                  # (kept in memory only)

    def get(self, path, name=None):
        with self.client.get(path, name=name or "GET " + path, catch_response=True) as r:
            if r.status_code == 401:
                self.sign_in()
            elif r.status_code >= 500:
                r.failure(f"{r.status_code}")
            return r


class StudentUser(Base):
    role = "student"
    weight = 1

    def on_start(self):
        super().on_start()
        self.get("/api/scope")
        self.get("/api/chats", "GET /api/chats")

    # -- the poll of the stage, like hooks/useAskProgress.ts
    def poll(self, rid, stop):
        while not stop["done"]:
            gevent.sleep(POLL_S)
            if stop["done"]:
                break
            self.client.get(f"/api/ask/status/{rid}", name="GET /api/ask/status/[id]")

    def ask(self, question=None):
        q = question or random.choice(QUESTIONS)
        if self.chat is None or random.random() < 0.5:
            r = self.client.post("/api/chats", name="POST /api/chats")
            if r.status_code == 401:
                self.sign_in(); return
            if r.status_code != 200:
                return
            self.chat = r.json()["id"]
        rid = uuid.uuid4().hex
        stop = {"done": False}
        poller = gevent.spawn(self.poll, rid, stop)
        t0 = time.time()
        outcome = {"first": None, "final": None, "grade": "", "kind": ""}
        try:
            for attempt in (1, 2):                              # ONE automatic retry after a 503 busy, as the real client does
                with self.client.post("/api/ask", json={"chat_id": self.chat, "question": q, "length": "brief", "request_id": rid}, name="POST /api/ask", timeout=ASK_TIMEOUT,
                                      catch_response=True) as r:
                    code = r.status_code
                    body = {}
                    try:
                        body = r.json()
                    except Exception:
                        pass
                    label = "ok" if code == 200 else ("busy" if code == 503 and body.get("error") == "busy" else "quota" if code == 503 and body.get("error") == "quota"
                                                      else "rate_limited" if code == 429 else f"http_{code}")
                    outcome["first" if attempt == 1 else "final"] = label
                    if code == 200:
                        outcome["grade"], outcome["kind"] = body.get("grade", ""), body.get("kind", "")
                    elif label in ("busy", "quota", "rate_limited"):
                        r.success()                              # a clean, retryable answer is not a failure of the server
                    else:
                        r.failure(label)
                    ra = r.headers.get("Retry-After") if hasattr(r, "headers") else None
                if label != "busy" or attempt == 2:
                    break
                gevent.sleep(min(float(ra or 10), 30.0))
        finally:
            stop["done"] = True
            poller.kill(block=False)
        outcome["final"] = outcome["final"] or outcome["first"]
        self.environment.events.request.fire(request_type="ASK", name="ASK end-to-end", response_time=(time.time() - t0) * 1000, response_length=0,
                                             response=None, context=dict(outcome), exception=None if outcome["final"] in ("ok", "quota", "rate_limited") else Exception(outcome["final"]))
        if outcome["final"] == "ok" and random.random() < 0.4:
            self.chat_last_thumb()

    def chat_last_thumb(self):
        r = self.client.get(f"/api/chats/{self.chat}", name="GET /api/chats/[id]")
        if r.status_code == 200:
            ids = [m["id"] for m in r.json().get("messages", []) if m["role"] == "assistant"]
            if ids:
                self.client.post(f"/api/messages/{ids[-1]}/feedback", json={"value": random.choice(["up", "down"])}, name="POST /api/messages/[id]/feedback")

    def guide(self):
        self.get("/api/guides"); self.get("/api/guide-history")

    def history(self):
        self.get("/api/chats", "GET /api/chats")
        if self.chat:
            self.get(f"/api/chats/{self.chat}", "GET /api/chats/[id]")

    def quiz(self):
        r = self.client.post("/api/quiz/build", json={"mode": "materials", "n": 5, "lecture_ids": random.sample(LECTURES, 2)}, name="POST /api/quiz/build")
        if r.status_code == 200 and "job_id" in r.json():
            job = r.json()["job_id"]
            for _ in range(8):
                gevent.sleep(3.0)
                s = self.client.get(f"/api/quiz/jobs/{job}", name="GET /api/quiz/jobs/[id]")
                if s.status_code == 200 and s.json().get("done"):
                    break

    @task
    def act(self):
        if SCENARIO == "B":
            return self.burst()
        x = random.random()
        if x < 0.60:
            self.ask()
        elif x < 0.72:
            self.history()
        elif x < 0.80:
            self.guide()
        elif x < 0.98:
            self.history() if self.chat else self.ask()
        else:
            self.quiz()

    def burst(self):
        """Lab-start burst: wait for the next burst (every 5 minutes from 120 s), then ask within 60 s; between bursts do nothing."""
        for start in (120, 420, 720):
            if time.time() - START < start + 60:
                delay = start - (time.time() - START) + random.uniform(0, 60)
                if delay > 0:
                    gevent.sleep(delay)
                self.ask()
                gevent.sleep(random.uniform(1, 5))
                if start == 720:
                    break
        gevent.sleep(3600)

    def on_stop(self):
        pass


class ProfessorUser(Base):
    role = "professor"
    wait_time = between(10, 30)

    @task
    def look(self):
        self.get("/api/admin/stats"); self.get("/api/admin/review?status=open", "GET /api/admin/review"); self.get("/api/admin/questions", "GET /api/admin/questions")


# ---- the shapes: (users, spawn rate) over time ------------------------------------------------------------------------------------------------
SHAPES = {   # name: [(until_second, users, spawn_rate)]
    "A": [(180, 100, 100 / 180), (1080, 100, 5)],
    "A10": [(180, 100, 100 / 180), (780, 100, 5)],       # Step 9-D (Docker): ramp 3 min, then 10 minutes steady
    "B": [(60, 100, 100 / 60), (1000, 100, 5)],
    "C": [(120, 200, 200 / 120), (420, 200, 5), (600, 50, 5)],
    "C400": [(240, 400, 400 / 240), (540, 400, 5), (720, 50, 5)],
    "D": [(180, 100, 100 / 180), (1980, 100, 5)],
    "E": [(90, 100, 100 / 90), (480, 100, 5)],
    "F": [(120, 100, 100 / 120), (720, 100, 5)],
    "cache": [(60, 60, 1), (240, 60, 5)],
    "S": [(60, 60, 1), (240, 60, 5)],
    "smoke": [(20, 5, 1), (60, 5, 1)],
}

if ROLE == "student":
    class Shape(LoadTestShape):
        def tick(self):
            t = self.get_run_time()
            for until, users, rate in SHAPES[SCENARIO.split("-")[0]]:
                if t < until:
                    return users, rate
            return None
