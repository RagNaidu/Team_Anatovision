"""Step 4: one gateway limiter, a whole-question deadline, an async ask gate, one retry policy, per-user limits, WAL everywhere, mtime caches,
the answer cache, CPU settings, worker warning. BullsAI is faked; nothing here reaches the network."""
import json
import sqlite3
import threading
import time

import pytest

from src import sqlite_util


# ---- item 6: SQLite -----------------------------------------------------------------------------------------------------------
def pragmas(con):
    return (con.execute("PRAGMA journal_mode").fetchone()[0].lower(), con.execute("PRAGMA synchronous").fetchone()[0],
            con.execute("PRAGMA busy_timeout").fetchone()[0], con.execute("PRAGMA foreign_keys").fetchone()[0])


WANT = ("wal", 1, 5000, 1)             # WAL, synchronous NORMAL, busy timeout 5000 ms, foreign keys ON


def test_the_helper_sets_the_four_pragmas(tmp_path):
    con = sqlite_util.connect(tmp_path / "x.db")
    try:
        assert pragmas(con) == WANT
    finally:
        con.close()


def stores(tmp_path):
    from app_api.sessions import SessionStore
    from src import chat_store, grader, guide_marks, guide_store, notes_manager
    from src.qbank import store as bank
    from src.quiz import store as quiz
    notes_manager.DB_PATH = tmp_path / "nm.db"
    grader.DB_PATH = tmp_path / "gc.db"
    return {"sessions": lambda: SessionStore(tmp_path / "s.db")._db(), "chats": lambda: chat_store.ChatStore(tmp_path / "c.db")._db(),
            "guide_sessions": lambda: guide_store.GuideStore(tmp_path / "g.db")._db(), "quizzes": lambda: quiz.QuizStore(tmp_path / "q.db")._db(),
            "guide_marks": lambda: guide_marks.MarkStore(tmp_path / "m.db")._db(), "question_bank": lambda: bank.BankStore(tmp_path / "b.db")._db(),
            "notes_manager": lambda: notes_manager.db(), "grader_cache": lambda: _closing(grader._db())}


class _closing:
    def __init__(self, con):
        self.con = con

    def __enter__(self):
        return self.con

    def __exit__(self, *a):
        self.con.close()


@pytest.mark.parametrize("name", ["sessions", "chats", "guide_sessions", "quizzes", "guide_marks", "question_bank", "notes_manager", "grader_cache"])
def test_every_database_is_opened_with_wal_normal_busy_timeout_and_foreign_keys(tmp_path, monkeypatch, name):
    from src import grader, notes_manager
    monkeypatch.setattr(notes_manager, "DB_PATH", tmp_path / "nm.db")
    monkeypatch.setattr(grader, "DB_PATH", tmp_path / "gc.db")
    with stores(tmp_path)[name]() as con:
        assert pragmas(con) == WANT


def test_no_module_opens_sqlite_without_the_helper():
    import pathlib
    offenders = []
    for p in list(pathlib.Path("src").rglob("*.py")) + list(pathlib.Path("app_api").rglob("*.py")):
        if p.name == "sqlite_util.py":
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if "sqlite3.connect(" in line and "mode=ro" not in line and not line.strip().startswith("#"):
                offenders.append(f"{p}:{n}")
    assert offenders == []


def test_the_notes_manager_schema_runs_once_not_on_every_connection(tmp_path, monkeypatch):
    from src import notes_manager as NM
    monkeypatch.setattr(NM, "DB_PATH", tmp_path / "nm.db")
    sqlite_util.forget_all()
    runs = []
    real = sqlite3.Connection.executescript
    monkeypatch.setattr(sqlite_util, "ensure_schema", (lambda orig: lambda con, path, script: (runs.append(1) if orig(con, path, script) else None))(sqlite_util.ensure_schema))
    for _ in range(5):
        with NM.db():
            pass
    assert len(runs) == 1


def test_a_deleted_database_gets_its_schema_again(tmp_path, monkeypatch):
    from src import notes_manager as NM
    monkeypatch.setattr(NM, "DB_PATH", tmp_path / "nm.db")
    with NM.db() as con:
        con.execute("SELECT count(*) FROM sqlite_master").fetchone()
    for f in tmp_path.glob("nm.db*"):
        f.unlink()
    with NM.db() as con:
        assert con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()


def test_the_app_creates_the_notes_manager_schema_at_startup(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app_api.main import create_app
    from src import auth, notes_manager as NM
    monkeypatch.setattr(NM, "DB_PATH", tmp_path / "nm.db")
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    with TestClient(create_app(warm_runtime=False)):
        pass
    con = sqlite3.connect(tmp_path / "nm.db")
    try:
        assert con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    finally:
        con.close()


# ---- sessions: a lookup does not write ------------------------------------------------------------------------------------------
def test_a_session_lookup_writes_nothing_until_last_seen_is_five_minutes_old(tmp_path, monkeypatch):
    from app_api.sessions import SessionStore
    store = SessionStore(tmp_path / "s.db")
    token = store.create("stud", now=1000.0)
    writes = []
    real = store._db
    monkeypatch.setattr(store, "_db", lambda write=True: (writes.append(write), real(write))[1])
    for t in (1001.0, 1100.0, 1299.0):
        assert store.get(token, now=t)["username"] == "stud"
    assert True not in writes                                          # only reads so far
    assert store.get(token, now=1000.0 + 301)["username"] == "stud"
    assert writes.count(True) == 1                                     # one refresh of last_seen
    store.get(token, now=1000.0 + 400)
    assert writes.count(True) == 1                                     # and not again within five minutes of it


def test_last_seen_is_stored_and_an_old_sessions_file_gets_the_column(tmp_path):
    from app_api.sessions import SessionStore
    con = sqlite3.connect(tmp_path / "s.db")
    con.execute("CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL, preview TEXT, cost REAL NOT NULL DEFAULT 0)")
    con.commit()
    con.close()
    store = SessionStore(tmp_path / "s.db")
    token = store.create("stud", now=50.0)
    store.get(token, now=50.0 + 400)
    con = sqlite3.connect(tmp_path / "s.db")
    try:
        assert con.execute("SELECT last_seen FROM sessions").fetchone()[0] == 450.0
    finally:
        con.close()


def test_expired_sessions_are_removed_by_the_cleanup_not_by_a_login_or_a_lookup(tmp_path):
    from app_api.sessions import SessionStore
    store = SessionStore(tmp_path / "s.db")
    old = store.create("a", now=1.0)
    assert store.get(old, now=1.0 + 13 * 3600) is None               # expired: not served ...
    new = store.create("b", now=1.0 + 14 * 3600)
    con = sqlite3.connect(tmp_path / "s.db")
    try:
        assert con.execute("SELECT count(*) FROM sessions").fetchone()[0] == 2          # ... but still there: no DELETE on login or lookup
    finally:
        con.close()
    assert store.purge_expired(now=1.0 + 14 * 3600) == 1
    assert store.get(new, now=1.0 + 14 * 3600)["username"] == "b"


# ---- item 1: the gateway limiter ----------------------------------------------------------------------------------------------
from src import gateway                                                                          # noqa: E402


def run_threads(n, fn):
    ts = [threading.Thread(target=fn, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join(timeout=30) for t in ts]


def test_the_limiter_never_lets_more_than_the_total_through():
    gateway.reset(total=3, background=2)
    state = {"cur": 0, "max": 0, "lock": threading.Lock()}

    def work(i):
        with gateway.slot("ask"):
            with state["lock"]:
                state["cur"] += 1
                state["max"] = max(state["max"], state["cur"])
            time.sleep(0.03)
            with state["lock"]:
                state["cur"] -= 1
    run_threads(12, work)
    assert state["max"] == 3 and gateway.limiter().stats()["inflight"] == 0


def test_quiz_work_can_hold_only_its_share_and_ask_still_gets_through():
    gateway.reset(total=6, background=2)
    held = {"bg": 0, "max_bg": 0, "lock": threading.Lock()}
    release = threading.Event()

    def quiz(i):
        with gateway.slot("quiz"):
            with held["lock"]:
                held["bg"] += 1
                held["max_bg"] = max(held["max_bg"], held["bg"])
            release.wait(2)
            with held["lock"]:
                held["bg"] -= 1
    ts = [threading.Thread(target=quiz, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    time.sleep(0.2)
    assert gateway.limiter().stats()["background_inflight"] == 2
    t0 = time.monotonic()
    with gateway.slot("ask"):                                       # four slots are still free for questions
        assert time.monotonic() - t0 < 0.2
    release.set()
    [t.join(timeout=10) for t in ts]
    assert held["max_bg"] == 2


def test_under_contention_ask_is_served_before_guide_before_quiz():
    gateway.reset(total=1, background=1)
    started = threading.Event()
    hold = threading.Event()

    def holder():
        with gateway.slot("ask"):
            started.set()
            hold.wait(5)
    h = threading.Thread(target=holder)
    h.start()
    started.wait(2)
    waiters = []
    for kind in ("quiz", "guide", "ask"):                            # arrival order: the LOWEST priority arrives first
        def go(k=kind):
            with gateway.slot(k):
                time.sleep(0.02)
        t = threading.Thread(target=go)
        t.start()
        waiters.append(t)
        time.sleep(0.1)
    hold.set()
    [t.join(timeout=10) for t in [h, *waiters]]
    assert gateway.limiter().granted_order[1:] == ["ask", "guide", "quiz"]


def test_a_call_that_waits_longer_than_the_queue_limit_raises_gateway_busy(monkeypatch):
    monkeypatch.setenv("GATEWAY_QUEUE_TIMEOUT_S", "0.2")
    gateway.reset(total=1)
    with gateway.slot("ask"):
        t0 = time.monotonic()
        with pytest.raises(gateway.GatewayBusy):
            with gateway.slot("ask"):
                pass
        assert 0.15 < time.monotonic() - t0 < 1.0
    with gateway.slot("ask"):                                       # nothing was left behind
        pass
    assert gateway.limiter().stats()["waiting"] == 0


def test_a_slot_is_released_when_the_call_fails():
    gateway.reset(total=1)
    with pytest.raises(RuntimeError):
        with gateway.slot("ask"):
            raise RuntimeError("boom")
    assert gateway.limiter().stats()["inflight"] == 0


def test_limits_come_from_the_environment(monkeypatch):
    assert (gateway.max_inflight(), gateway.quiz_max_inflight(), gateway.queue_timeout(), gateway.total_deadline_seconds()) == (8, 2, 15.0, 45.0)
    monkeypatch.setenv("GATEWAY_MAX_INFLIGHT", "12")
    monkeypatch.setenv("QUIZ_MAX_INFLIGHT", "3")
    monkeypatch.setenv("GATEWAY_QUEUE_TIMEOUT_S", "5")
    monkeypatch.setenv("ASK_TOTAL_DEADLINE_S", "30")
    assert (gateway.max_inflight(), gateway.quiz_max_inflight(), gateway.queue_timeout(), gateway.total_deadline_seconds()) == (12, 3, 5.0, 30.0)
    monkeypatch.setenv("GATEWAY_MAX_INFLIGHT", "banana")
    assert gateway.max_inflight() == 8


def test_the_rerank_request_and_the_llm_request_both_take_a_slot(monkeypatch):
    from src import llm
    gateway.reset(total=1)
    seen = []
    real = gateway.slot
    monkeypatch.setattr(llm.gateway, "slot", lambda *a, **k: (seen.append(1), real(*a, **k))[1])

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [{"index": 0, "relevance_score": 0.5}]}
    monkeypatch.setattr(llm, "_session", lambda: type("S", (), {"post": staticmethod(lambda *a, **k: Resp())})())
    monkeypatch.setenv("BULLSAI_API_KEY", "k")
    monkeypatch.setenv("BULLSAI_BASE_URL", "http://x.test/v1")
    llm.rerank("q", ["d"])
    from tests.grader_fakes import Gateway, verdict
    llm.complete_json(Gateway(grades=[verdict()]), "s", [{"role": "user", "content": "u"}], 100, {}, "test/grader-1")
    assert len(seen) == 2


def test_a_busy_gateway_makes_rerank_fall_back_instead_of_failing_the_question(monkeypatch):
    from src import llm
    monkeypatch.setenv("GATEWAY_QUEUE_TIMEOUT_S", "0.1")
    gateway.reset(total=1)
    monkeypatch.setenv("BULLSAI_API_KEY", "k")
    monkeypatch.setenv("BULLSAI_BASE_URL", "http://x.test/v1")
    with gateway.slot("ask"):
        with pytest.raises(llm.LLMError):                          # the search catches LLMError and keeps its own order
            llm.rerank("q", ["d"])


# ---- the daily call counter ------------------------------------------------------------------------------------------------------
def test_calls_are_counted_per_user_and_survive_a_restart():
    with gateway.use_user("alice"):
        for _ in range(3):
            with gateway.slot("ask"):
                pass
    with gateway.use_user("bob"):
        with gateway.slot("guide"):
            pass
    gateway.flush()
    assert gateway.calls_today(by_user=True) == {"alice": 3, "bob": 1}
    gateway.reset()                                                  # a new process: the memory is gone, the database is not
    assert gateway.calls_today() == 4


def test_the_soft_cap_logs_one_warning_and_the_hard_cap_stops_quiz_before_ask(monkeypatch, caplog):
    monkeypatch.setenv("GATEWAY_DAILY_CALL_SOFT_CAP", "2")
    monkeypatch.setenv("GATEWAY_DAILY_CALL_HARD_CAP", "3")
    with caplog.at_level("WARNING", logger="anatovision.gateway"):
        for _ in range(3):
            with gateway.slot("ask"):
                pass
    assert sum("gateway_daily_soft_cap_reached" in r.getMessage() for r in caplog.records) == 1
    with pytest.raises(gateway.DailyLimit):
        with gateway.slot("quiz"):
            pass
    with pytest.raises(gateway.DailyLimit):
        with gateway.slot("notes"):
            pass
    with gateway.slot("ask"), gateway.slot("guide"):                  # Ask and Guide keep working
        pass
    assert gateway.usage_summary()["soft_cap"] == 2 and gateway.usage_summary()["hard_cap"] == 3


def test_the_hard_cap_is_off_by_default():
    for _ in range(5):
        with gateway.slot("quiz"):
            pass
    assert not gateway.hard_cap_reached()


def test_a_quiz_build_stops_when_the_hard_cap_is_reached(monkeypatch):
    from src.quiz import generate
    from src import llm
    monkeypatch.setenv("GATEWAY_DAILY_CALL_HARD_CAP", "1")
    with gateway.slot("ask"):
        pass
    budget = generate.Budget()
    with pytest.raises(llm.LLMError):
        generate.call(object(), "s", "u", {}, "m", budget)
    assert budget.stopped


# ---- item 4: one retry policy ---------------------------------------------------------------------------------------------------
from types import SimpleNamespace                                                                # noqa: E402
from src import llm                                                                              # noqa: E402


class HTTPErr(Exception):
    def __init__(self, status, text="", retry_after=None):
        super().__init__(text or f"Error code: {status}")
        self.status_code = status
        self.response = SimpleNamespace(status_code=status, headers={"retry-after": str(retry_after)} if retry_after is not None else {})


class APIConnectionError(Exception):
    pass


class ConnectTimeout(Exception):
    pass


class ReadTimeout(Exception):
    pass


class APITimeoutError(Exception):
    pass


def timeout_error(cause):
    err = APITimeoutError("Request timed out.")
    err.__cause__ = cause("x")
    return err


class Scripted:
    """An OpenAI-shaped client whose calls follow a script: an Exception is raised, a str is the reply text."""

    def __init__(self, *script):
        self.script, self.n = list(script), 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.n += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=item))],
                               usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1), model="m")


@pytest.fixture
def sleeps(monkeypatch):
    seen = []
    monkeypatch.setattr(llm.time, "sleep", lambda s: seen.append(s))
    monkeypatch.setenv("LLM_RETRY_BASE_S", "0.5")
    return seen


def call(client):
    return llm.complete(client, "s", [{"role": "user", "content": "u"}], 100, "m").text


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_these_statuses_are_retried_once_then_succeed(status, sleeps):
    c = Scripted(HTTPErr(status), "ok")
    assert call(c) == "ok" and c.n == 2 and len(sleeps) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422, 500])
def test_other_statuses_are_never_retried(status, sleeps):
    c = Scripted(HTTPErr(status), "ok")
    with pytest.raises(llm.LLMError):
        call(c)
    assert c.n == 1 and sleeps == []


def test_at_most_two_attempts_whatever_the_error(sleeps):
    c = Scripted(HTTPErr(503), HTTPErr(503), "ok")
    with pytest.raises(llm.LLMError):
        call(c)
    assert c.n == 2


def test_a_dropped_connection_is_retried_and_a_connect_timeout_too(sleeps):
    assert call(Scripted(APIConnectionError("Connection error."), "ok")) == "ok"
    assert call(Scripted(timeout_error(ConnectTimeout), "ok")) == "ok"


def test_a_read_timeout_is_not_retried(sleeps):
    c = Scripted(timeout_error(ReadTimeout), "ok")
    with pytest.raises(llm.LLMError):
        call(c)
    assert c.n == 1


def test_retry_after_is_honoured_and_the_backoff_is_jittered(sleeps):
    call(Scripted(HTTPErr(429, retry_after=3), "ok"))
    assert sleeps == [3.0]
    sleeps.clear()
    for _ in range(20):
        call(Scripted(HTTPErr(503), "ok"))
    assert all(0.25 <= s <= 0.5 for s in sleeps) and len(set(sleeps)) > 1
    sleeps.clear()
    call(Scripted(HTTPErr(429, retry_after=500), "ok"))
    assert sleeps == [llm.MAX_BACKOFF_S]                               # a huge Retry-After is capped


def test_the_slot_is_not_held_while_backing_off(monkeypatch):
    gateway.reset(total=1)
    seen = []
    monkeypatch.setattr(llm.time, "sleep", lambda s: seen.append(gateway.limiter().stats()["inflight"]))
    call(Scripted(HTTPErr(503), "ok"))
    assert seen == [0]


def test_budget_exceeded_is_fatal_logs_an_error_without_a_key_and_is_not_retried(sleeps, caplog, monkeypatch):
    monkeypatch.setenv("BULLSAI_API_KEY", "sk-secret-value")
    c = Scripted(HTTPErr(429, "Error code: 429 - budget exceeded for key sk-secret-value"), "ok")
    with caplog.at_level("ERROR", logger="anatovision.gateway"):
        with pytest.raises(llm.QuotaExceeded) as exc:
            call(c)
    assert c.n == 1 and exc.value.fatal and "sk-secret" not in str(exc.value)
    assert any(r.levelname == "ERROR" and "gateway_quota_exceeded" in r.getMessage() for r in caplog.records)
    assert "sk-secret" not in "".join(r.getMessage() for r in caplog.records)


def test_the_sdk_client_does_not_retry_and_has_a_pool_for_the_limiter(monkeypatch):
    monkeypatch.setenv("BULLSAI_API_KEY", "k")
    monkeypatch.setenv("BULLSAI_BASE_URL", "https://gateway.example.test/v1")
    monkeypatch.setenv("GATEWAY_MAX_INFLIGHT", "8")
    monkeypatch.setenv("LLM_READ_TIMEOUT_S", "")
    monkeypatch.setenv("LLM_PROVIDER", "bullsai")
    client = llm.make_client()
    assert client.max_retries == 0
    assert client.timeout.read == 60.0 and client.timeout.connect == 10.0
    pool = client._client._transport._pool
    assert pool._max_connections >= 8 + 4
    monkeypatch.setenv("LLM_READ_TIMEOUT_S", "30")
    assert llm.make_client().timeout.read == 30.0


def test_complete_json_still_retries_bad_json_once_on_top(sleeps):
    c = Scripted("not json", '{"a": 1}')
    data, _ = llm.complete_json(c, "s", [{"role": "user", "content": "u"}], 100, {})
    assert data == {"a": 1} and c.n == 2


def test_worst_case_attempts_per_logical_call_is_four(sleeps):
    c = Scripted(HTTPErr(503), "not json", HTTPErr(503), "still not json")
    with pytest.raises(llm.LLMError):
        llm.complete_json(c, "s", [{"role": "user", "content": "u"}], 100, {})
    assert c.n == 4                                                    # 2 reply attempts x 2 HTTP attempts


def test_one_client_is_shared_by_every_ask(monkeypatch):
    from src import service
    built = []
    monkeypatch.setattr(llm, "make_client", lambda: built.append(1) or object())
    monkeypatch.setattr(service, "Searcher", lambda: SimpleNamespace(search=lambda *a, **k: None, chunks=[]))
    monkeypatch.setattr(service.qa, "next_sections", lambda s: {})
    rt = service.build_runtime(warm=False)
    assert built == [1] and rt.client is not None
    # every later use reads rt.client: nothing in the request path builds another one
    import pathlib
    offenders = [str(p) for p in pathlib.Path("app_api").rglob("*.py") if "make_client(" in p.read_text(encoding="utf-8")]
    assert offenders == []


# ---- item 2: the whole-question deadline ---------------------------------------------------------------------------------------
from src import grader, service                                                                  # noqa: E402
from src.modes import qa                                                                         # noqa: E402
from src import verified                                                                         # noqa: E402
from tests.grader_fakes import ANSWER_MODEL, BAD_CLAIM, GRADER_MODEL, Gateway, verdict         # noqa: E402
from tests.test_service import CITE, CLOSING, EMPTY, FakeSearcher, chunk, reply                  # noqa: E402

ANSWER = f"The walls are six. {CITE}\n{CLOSING}"


@pytest.fixture
def graded(monkeypatch):
    monkeypatch.setenv("BULLSAI_GRADER_MODEL", GRADER_MODEL)
    monkeypatch.setenv("BULLSAI_VERIFIER_MODEL", "")
    monkeypatch.setenv("GRADER_MODE", "label")
    for k in ("GRADER_ON_ERROR", "GRADER_MAX_REGEN", "GRADER_TIMEOUT_S", "GRADER_PROMPT_VERSION", "ASK_TOTAL_DEADLINE_S", "ANSWER_CACHE"):
        monkeypatch.setenv(k, "")


def ask(gw, question="walls?", **kw):
    rt = service.Runtime(searcher=FakeSearcher([chunk()]), next_of={}, client=gw, model=ANSWER_MODEL)
    return service.ask(question, "", True, None, runtime=rt, ctx=EMPTY, **kw)


def flags():
    return [f for f in verified.read_jsonl(qa.FLAGS_PATH) if f.get("type") == "answer_check"]


def test_no_grading_call_starts_when_the_question_has_no_time_left(graded, monkeypatch):
    monkeypatch.setenv("ASK_TOTAL_DEADLINE_S", "2")                      # less than GRADE_MIN_S (3 s)
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    res = ask(gw)
    assert res["status"] == "answered" and res["grade"] == "unverified" and gw.of("grader") == []
    assert flags()[0]["reason"] == "error" and flags()[0]["grader"][0]["error"] == "deadline"


def test_a_slow_answer_leaves_no_time_to_grade_and_falls_back_by_grader_on_error(graded, monkeypatch):
    monkeypatch.setenv("ASK_TOTAL_DEADLINE_S", "4")

    class Slow(Gateway):
        def create(self, **kw):
            if kw["model"] == ANSWER_MODEL:
                time.sleep(1.5)                                          # leaves 2.5 s: under the 3 s a grade needs
            return super().create(**kw)
    gw = Slow(answers=[reply(ANSWER)], grades=[verdict()])
    res = ask(gw)
    assert res["grade"] == "unverified" and res["status"] == "answered" and gw.of("grader") == []
    monkeypatch.setenv("GRADER_MODE", "block")
    monkeypatch.setenv("GRADER_ON_ERROR", "block")
    gw = Slow(answers=[reply(ANSWER)], grades=[verdict()])
    assert ask(gw)["status"] == "not_found"                              # block + on_error=block: the answer is replaced


def test_no_rewrite_starts_when_less_than_twenty_seconds_are_left(graded, monkeypatch):
    monkeypatch.setenv("ASK_TOTAL_DEADLINE_S", "10")                     # enough to grade (>= 3 s), not to rewrite (< 20 s)
    gw = Gateway(answers=[reply(ANSWER), reply(ANSWER)], grades=[verdict("fix", claims=BAD_CLAIM), verdict()])
    res = ask(gw, request_id="r-deadline")
    assert res["grade"] == "unverified" and len(gw.of("answer")) == 1 and len(gw.of("grader")) == 1
    assert flags()[0]["reason"] == "deadline"


def test_with_the_full_deadline_the_rewrite_still_happens(graded):
    gw = Gateway(answers=[reply(ANSWER), reply(f"The walls are six, as the notes say. {CITE}\n{CLOSING}")], grades=[verdict("fix", claims=BAD_CLAIM), verdict()])
    assert ask(gw)["grade"] == "checked" and len(gw.of("answer")) == 2


def test_an_enforced_call_is_refused_once_the_deadline_has_passed(monkeypatch):
    monkeypatch.setenv("LLM_RETRY_BASE_S", "0.01")
    with gateway.question_deadline(0.2):
        time.sleep(0.3)
        with gateway.enforced():
            with pytest.raises(llm.LLMError, match="time limit"):
                llm.complete(Scripted("x"), "s", [{"role": "user", "content": "u"}], 10, "m")
        assert llm.complete(Scripted("x"), "s", [{"role": "user", "content": "u"}], 10, "m").text == "x"      # a call that is not enforced still runs


def test_the_queue_wait_of_an_enforced_call_is_cut_to_the_time_left(monkeypatch):
    monkeypatch.setenv("GATEWAY_QUEUE_TIMEOUT_S", "15")
    gateway.reset(total=1)
    with gateway.slot("ask"):
        with gateway.question_deadline(0.3), gateway.enforced():
            t0 = time.monotonic()
            with pytest.raises(gateway.GatewayBusy):
                with gateway.slot("ask"):
                    pass
            assert time.monotonic() - t0 < 1.5                                # not 15 s


def test_the_main_answer_waiting_for_a_slot_is_busy_not_a_failed_answer(graded, monkeypatch):
    monkeypatch.setenv("GATEWAY_QUEUE_TIMEOUT_S", "0.1")
    gateway.reset(total=1)
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    with gateway.slot("ask"):
        with pytest.raises(gateway.GatewayBusy):
            ask(gw)


def test_a_busy_gateway_when_grading_gives_an_unverified_answer_not_an_error(graded, monkeypatch):
    class Busy(Gateway):
        def create(self, **kw):
            if kw["model"] == GRADER_MODEL:
                raise gateway.GatewayBusy()
            return super().create(**kw)
    res = ask(Busy(answers=[reply(ANSWER)], grades=[verdict()]))
    assert res["status"] == "answered" and res["grade"] == "unverified" and flags()[0]["grader"][0]["error"] == "busy"


def test_quota_exceeded_on_the_main_answer_is_raised_for_the_503(graded):
    class Quota(Gateway):
        def create(self, **kw):
            raise HTTPErr(429, "budget exceeded")
    with pytest.raises(llm.QuotaExceeded):
        ask(Quota(answers=[reply(ANSWER)], grades=[verdict()]))


# ---- items 3 and 5: the API: 503 busy, 503 quota, 429 per-user limits, the async gate ----------------------------------------------
from tests.test_api import HAND, NOTE_TEXT, NotesSearcher, ask as api_ask, client, login, prof, stud, world      # noqa: E402,F401  (fixtures)
from tests.test_service import chunk as _chunk                                                              # noqa: E402

HAND_CITE = f"[{HAND} > Walls]"
HAND_ANSWER = reply(f"The median nerve passes through the carpal tunnel. {HAND_CITE}\n{CLOSING}")


def use_gateway(world, gw=None):
    gw = gw or Gateway(answers=[HAND_ANSWER], grades=[verdict()])
    world.state.runtime = service.Runtime(searcher=NotesSearcher([_chunk(NOTE_TEXT, lecture=HAND)]), next_of={}, client=gw, model=ANSWER_MODEL)
    return gw


def test_a_busy_gateway_is_a_503_with_retry_after_and_the_documented_json(world, stud, monkeypatch):
    monkeypatch.setenv("GATEWAY_QUEUE_TIMEOUT_S", "0.1")
    gateway.reset(total=1)
    use_gateway(world)
    with gateway.slot("ask"):
        r = api_ask(stud, "carpal tunnel?")
    assert r.status_code == 503 and r.headers["Retry-After"] == "10"
    body = r.json()
    assert body["error"] == "busy" and body["message"] == "Lots of students are asking right now. Trying again in a few seconds." and body["request_id"]
    assert r.headers["X-Request-ID"] == body["request_id"]


def test_the_budget_of_the_course_key_is_a_503_quota_with_no_key_in_it(world, stud, caplog, monkeypatch):
    monkeypatch.setenv("BULLSAI_API_KEY", "sk-live-secret")

    class Quota(Gateway):
        def create(self, **kw):
            raise HTTPErr(429, "Error code: 429 - budget exceeded")
    use_gateway(world, Quota(answers=[HAND_ANSWER]))
    with caplog.at_level("ERROR", logger="anatovision.gateway"):
        r = api_ask(stud, "carpal tunnel?")
    assert r.status_code == 503 and r.json()["error"] == "quota" and r.json()["message"] == "The AI service limit was reached. Tell your instructor."
    assert "sk-live" not in r.text and "sk-live" not in "".join(x.getMessage() for x in caplog.records)
    assert any(x.levelname == "ERROR" for x in caplog.records)


def test_the_daily_hard_cap_is_a_503_for_quiz_building_only(world, stud, monkeypatch):
    use_gateway(world)
    monkeypatch.setenv("GATEWAY_DAILY_CALL_HARD_CAP", "1")
    assert api_ask(stud, "carpal tunnel?").status_code == 200                    # the first call
    assert api_ask(stud, "carpal tunnel?").status_code in (200, 429)             # Ask keeps working past the cap
    r = stud.post("/api/quiz/build", json={"mode": "topic", "topic": "carpal tunnel", "n": 5})
    assert r.status_code == 503 and r.json()["error"] == "daily_limit"


def test_per_user_ask_limit_returns_429_with_retry_after_and_a_friendly_message(world, stud, monkeypatch):
    monkeypatch.setenv("RATE_ASK_PER_MIN", "2")
    monkeypatch.setenv("RATE_ASK_PER_HOUR", "100")
    use_gateway(world)
    cid = stud.post("/api/chats").json()["id"]
    for _ in range(2):
        assert stud.post("/api/ask", json={"chat_id": cid, "question": "carpal tunnel?", "length": "brief"}).status_code == 200
    r = stud.post("/api/ask", json={"chat_id": cid, "question": "carpal tunnel?", "length": "brief"})
    assert r.status_code == 429 and 1 <= int(r.headers["Retry-After"]) <= 60
    assert r.json()["error"] == "rate_limited" and "wait" in r.json()["message"].lower() and r.json()["request_id"]


def test_the_ask_limit_is_per_user_not_per_address(world, client, monkeypatch):
    monkeypatch.setenv("RATE_ASK_PER_MIN", "1")
    use_gateway(world)
    login(client, "stud")
    assert api_ask(client, "carpal tunnel?").status_code == 200
    assert api_ask(client, "carpal tunnel?").status_code == 429
    client.post("/api/auth/logout")
    login(client, "other")                                                          # same address, another user: not limited
    assert client.get("/api/auth/me").status_code == 200


def test_professors_are_exempt_from_the_ask_limit(world, client, monkeypatch):
    monkeypatch.setenv("RATE_ASK_PER_MIN", "1")
    use_gateway(world)
    login(client, "prof")
    assert client.post("/api/admin/preview", json={"profile": "full"}).status_code == 200      # a professor asking as a previewed student
    for _ in range(3):
        assert api_ask(client, "carpal tunnel?").status_code == 200
    from src import ratelimit
    assert ratelimit.check("prof", "ask") is None                                           # nothing was recorded for them


def test_rate_limit_windows_slide_and_are_stored_in_sqlite(tmp_path, monkeypatch):
    from src import ratelimit
    monkeypatch.setattr(ratelimit, "DB_PATH", tmp_path / "r.db")
    monkeypatch.setenv("RATE_ASK_PER_MIN", "3")
    monkeypatch.setenv("RATE_ASK_PER_HOUR", "5")
    for t in (0, 10, 20):
        ratelimit.hit("a", "ask", now=1000 + t)
    with pytest.raises(ratelimit.RateLimited) as exc:
        ratelimit.check("a", "ask", now=1030)
    assert exc.value.retry_after == 30                                              # the first use leaves the one-minute window at 1060
    ratelimit.check("a", "ask", now=1061)                                           # it slid
    ratelimit.check("b", "ask", now=1030)                                           # another user has their own count
    assert sqlite3.connect(tmp_path / "r.db").execute("SELECT count(*) FROM uses").fetchone()[0] == 3        # in the file: a restart keeps it


def test_the_hourly_ask_limit_applies_after_the_minute_one(tmp_path, monkeypatch):
    from src import ratelimit
    monkeypatch.setattr(ratelimit, "DB_PATH", tmp_path / "r.db")
    monkeypatch.setenv("RATE_ASK_PER_MIN", "100")
    monkeypatch.setenv("RATE_ASK_PER_HOUR", "4")
    for i in range(4):
        ratelimit.hit("a", "ask", now=1000 + i * 100)
    with pytest.raises(ratelimit.RateLimited) as exc:
        ratelimit.check("a", "ask", now=1500)
    assert exc.value.retry_after == 1000 + 3600 - 1500


@pytest.mark.parametrize("key,env,default", [("ask", "RATE_ASK_PER_MIN", 6), ("quiz", "RATE_QUIZ_PER_HOUR", 6), ("guide", "RATE_GUIDE_PER_MIN", 10)])
def test_default_limits_and_zero_turns_a_limit_off(tmp_path, monkeypatch, key, env, default):
    from src import ratelimit
    monkeypatch.setattr(ratelimit, "DB_PATH", tmp_path / "r.db")
    for name, _d, _w in ratelimit.LIMITS[key]:
        monkeypatch.setenv(name, "")
    for i in range(default):
        ratelimit.hit("a", key, now=100 + i)
    with pytest.raises(ratelimit.RateLimited):
        ratelimit.check("a", key, now=100 + default)
    for name, _d, _w in ratelimit.LIMITS[key]:
        monkeypatch.setenv(name, "0")
    ratelimit.check("a", key, now=100 + default)


def test_a_student_is_limited_on_guide_checks_and_an_instructor_is_not(monkeypatch, tmp_path):
    from app_api.routers import guide as guide_router
    from app_api.errors import ApiError
    from src import ratelimit
    monkeypatch.setattr(ratelimit, "DB_PATH", tmp_path / "r.db")
    monkeypatch.setenv("RATE_GUIDE_PER_MIN", "2")
    fn = guide_router.guided(lambda **kw: "ok")
    student = SimpleNamespace(is_instructor=False, real={"username": "s"}, log_user="s")
    teacher = SimpleNamespace(is_instructor=True, real={"username": "p"}, log_user="p")
    assert fn(ctx=student) == "ok" and fn(ctx=student) == "ok"
    with pytest.raises(ApiError) as exc:
        fn(ctx=student)
    assert exc.value.status == 429 and exc.value.retry_after >= 1
    for _ in range(5):
        assert fn(ctx=teacher) == "ok"


def test_a_guide_call_is_guide_priority_and_counted_for_the_user(monkeypatch, tmp_path):
    from app_api.routers import guide as guide_router
    from src import ratelimit
    monkeypatch.setattr(ratelimit, "DB_PATH", tmp_path / "r.db")
    seen = []
    fn = guide_router.guided(lambda **kw: seen.append((gateway.current_kind(), gateway._user.get())))
    fn(ctx=SimpleNamespace(is_instructor=False, real={"username": "s"}, log_user="s"))
    assert seen == [("guide", "s")]


def test_the_quiz_build_endpoint_is_rate_limited_per_user_and_allows_one_running_build(world, stud, monkeypatch):
    use_gateway(world)
    monkeypatch.setenv("RATE_QUIZ_PER_HOUR", "1")
    from app_api.routers import quiz as quiz_router
    monkeypatch.setattr(quiz_router.Jobs, "_run", lambda self, job, work: None)       # the build itself is not under test
    first = stud.post("/api/quiz/build", json={"mode": "topic", "topic": "carpal tunnel", "n": 5})
    assert first.status_code == 200
    second = stud.post("/api/quiz/build", json={"mode": "topic", "topic": "carpal tunnel", "n": 5})
    assert second.status_code in (409, 429)                                              # one running build, and over the hourly limit
    monkeypatch.setenv("RATE_QUIZ_PER_HOUR", "6")
    assert stud.post("/api/quiz/build", json={"mode": "topic", "topic": "carpal tunnel", "n": 5}).status_code == 409   # still one running build at a time


def test_quiz_builds_run_with_quiz_priority_and_count_for_the_user():
    from app_api.routers import quiz as quiz_router
    seen = []
    jobs = quiz_router.Jobs()
    job = {"owner": "stud", "requested": 5, "have": 0, "note": "", "done": False, "result": None}
    jobs._run(job, lambda progress: (seen.append((gateway.current_kind(), gateway._user.get())), {"status": "ready"})[1])
    assert seen == [("quiz", "stud")]


def test_ask_is_async_waits_without_a_thread_and_has_no_semaphore_in_the_endpoint():
    import inspect
    from app_api.routers import ask as ask_router
    assert inspect.iscoroutinefunction(ask_router.ask)
    src = inspect.getsource(ask_router)
    assert "BoundedSemaphore" not in src and "run_in_threadpool(answer" in src


def test_the_three_async_endpoints_that_did_blocking_work_use_the_thread_pool():
    import inspect
    from app_api.routers import bank, notes
    for fn in (notes.upload, notes.replace_file, bank.import_preview):
        assert inspect.iscoroutinefunction(fn) and "run_in_threadpool" in inspect.getsource(fn), fn.__name__


def test_the_thread_pool_is_ask_max_concurrent_plus_32(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app_api.main import create_app
    from src import auth
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    app = create_app(warm_runtime=False)
    with TestClient(app):
        assert app.state.thread_tokens == 8 + 32
    monkeypatch.setenv("ASK_MAX_CONCURRENT", "5")
    app = create_app(warm_runtime=False)
    with TestClient(app):
        assert app.state.thread_tokens == 5 + 32


def test_the_admission_gate_waits_without_a_thread_and_times_out_as_busy(monkeypatch):
    import asyncio
    from app_api import admission
    monkeypatch.setenv("GATEWAY_QUEUE_TIMEOUT_S", "0.2")

    async def scenario():
        gate = admission.AskGate(places=2)
        async with gate.admit():
            async with gate.admit():
                t0 = time.monotonic()
                with pytest.raises(gateway.GatewayBusy):
                    async with gate.admit():
                        pass
                assert 0.15 < time.monotonic() - t0 < 1.0
        async with gate.admit():                                                      # the places were given back
            pass
    asyncio.run(scenario())


def test_workers_above_one_log_a_warning(monkeypatch, caplog):
    from app_api import startup
    monkeypatch.setattr(startup, "configure_logging", lambda: None)
    monkeypatch.setenv("WEB_CONCURRENCY", "")
    assert startup.warn_workers() == 1
    monkeypatch.setenv("WEB_CONCURRENCY", "4")
    import logging
    logging.getLogger("anatovision").propagate = True
    with caplog.at_level("WARNING", logger="anatovision.startup"):
        assert startup.warn_workers() == 4
    assert any("multiple_workers" in r.getMessage() for r in caplog.records)


# ---- item 7: caches that reload when a file changes ---------------------------------------------------------------------------------
def test_the_memo_reloads_only_when_a_file_changes(tmp_path):
    from src import mtimecache
    f = tmp_path / "a.json"
    f.write_text("1")
    loads = []
    memo = mtimecache.Memo(lambda: (loads.append(1), f.read_text() if f.exists() else "")[1])
    assert memo.get([f]) == "1" and memo.get([f]) == "1" and len(loads) == 1
    f.write_text("22")                                                                  # size changed
    assert memo.get([f]) == "22" and len(loads) == 2
    memo.get([f])
    assert len(loads) == 2
    f.unlink()                                                                          # a missing file is a change too
    memo.get([f])
    assert len(loads) == 3


def test_the_memo_is_safe_under_threads_and_loads_once_after_a_change(tmp_path):
    from src import mtimecache
    f = tmp_path / "a.json"
    f.write_text("1")
    loads = []
    memo = mtimecache.Memo(lambda: (loads.append(1), time.sleep(0.05), f.read_text())[2])
    memo.get([f])
    f.write_text("333")
    out = []
    run_threads(20, lambda i: out.append(memo.get([f])))
    assert set(out) == {"333"} and len(loads) == 2


def test_the_user_file_is_parsed_only_when_it_changes(tmp_path, monkeypatch):
    from src import auth
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    auth.save_users({"a": auth.new_record("A", "student", "long-enough-pw", ["L1"])})
    parsed = []
    real = auth.load_users
    monkeypatch.setattr(auth, "_USERS", auth.mtimecache.Memo(lambda: (parsed.append(1), real())[1]))
    for _ in range(25):
        assert auth.get_user("a")["allowed_lectures"] == ["L1"]
    assert len(parsed) == 1
    auth.set_allowed_lectures("a", ["L1", "L2"])                                        # a grant changes: seen at the next request
    assert auth.get_user("a")["allowed_lectures"] == ["L1", "L2"] and len(parsed) == 2
    users = auth.load_users()
    users.pop("a")
    auth.save_users(users)
    assert auth.get_user("a") is None


def test_the_qa_context_is_read_once_and_again_after_a_fix_or_a_report_changes(tmp_path, monkeypatch):
    from src import verified
    monkeypatch.setattr(verified, "FIXES_PATH", tmp_path / "fixes.jsonl")
    monkeypatch.setattr(qa, "FACTCHECK_PATH", tmp_path / "report.json")
    loads = []
    monkeypatch.setattr(qa, "_CONTEXT", qa.mtimecache.Memo(lambda: (loads.append(1), {"confirmed": [], "doubtful": [], "fixes": verified.load_fixes()})[1]))
    for _ in range(10):
        qa.load_context()
    assert len(loads) == 1
    (tmp_path / "fixes.jsonl").write_text(json.dumps({"id": "f1", "decision": "reword", "lecture": "L", "breadcrumb": "B"}) + "\n")
    assert qa.load_context()["fixes"][0]["id"] == "f1" and len(loads) == 2               # Dr. Inglis's decision shows at the very next question
    (tmp_path / "report.json").write_text("{}")
    qa.load_context()
    assert len(loads) == 3
    monkeypatch.setenv("NEW_REVISION_FLAGS", "hide")                                    # a setting that changes the result is part of the key
    qa.load_context()
    assert len(loads) == 4


def test_the_context_cache_is_not_re_read_on_every_ask(graded, monkeypatch):
    loads = []
    real = qa.load_review_items
    monkeypatch.setattr(qa, "load_review_items", lambda *a, **k: (loads.append(1), real(*a, **k))[1])
    monkeypatch.setattr(qa, "_CONTEXT", qa.mtimecache.Memo(lambda: {"confirmed": qa.load_review_items(), "doubtful": [], "fixes": []}))
    for _ in range(5):
        qa.load_context()
    assert len(loads) == 1


# ---- item 8: the answer cache --------------------------------------------------------------------------------------------------------
from src import answer_cache                                                                    # noqa: E402


def cached_runtime(gw, chunks=None):
    return service.Runtime(searcher=FakeSearcher(chunks or [chunk()]), next_of={}, client=gw, model=ANSWER_MODEL)


def ask_rt(rt, question="walls?", **kw):
    return service.ask(question, "", True, None, runtime=rt, ctx=EMPTY, **kw)


def test_a_checked_answer_is_reused_with_no_model_call_at_all(graded):
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    rt = cached_runtime(gw)
    first = ask_rt(rt)
    assert first["grade"] == "checked" and len(gw.of("answer")) == 1 and len(gw.of("grader")) == 1
    second = ask_rt(rt)
    assert second["grade"] == "checked" and second["answer_text"] == first["answer_text"]
    assert len(gw.of("answer")) == 1 and len(gw.of("grader")) == 1                          # neither the answer nor the grade was called again
    assert "answer_cache" in [e["kind"] for e in second["events"]] and "model_call" not in [e["kind"] for e in second["events"]]


def test_the_question_is_normalised_but_not_fuzzy(graded):
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    rt = cached_runtime(gw)
    ask_rt(rt, "What are the walls?")
    ask_rt(rt, "  what are   the WALLS? ")
    assert len(gw.of("answer")) == 1                                                           # case and spacing do not matter
    ask_rt(rt, "What are the left walls?")
    ask_rt(rt, "What are the right walls?")
    assert len(gw.of("answer")) == 3                                                           # left and right are different questions


def test_only_checked_answers_are_stored(graded, monkeypatch):
    for q, grades, expect in (("q one?", [verdict("fail", claims=BAD_CLAIM)], "not_supported"), ("q three?", [RuntimeError("down")], "unverified")):
        gw = Gateway(answers=[reply(ANSWER)], grades=grades)
        rt = cached_runtime(gw)
        assert ask_rt(rt, q)["grade"] == expect
        ask_rt(rt, q)
        assert len(gw.of("answer")) == 2, expect                                                # the second ask had to ask the model again
    monkeypatch.setenv("GRADER_MODE", "off")
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    rt = cached_runtime(gw)
    ask_rt(rt, "q two?")
    ask_rt(rt, "q two?")
    assert len(gw.of("answer")) == 2                                                            # grading off: nothing is "checked", nothing cached or served


def test_a_follow_up_that_uses_the_chat_history_is_never_cached(graded):
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    rt = cached_runtime(gw)
    history = [{"question": "earlier?", "answer": "an earlier answer"}]
    ask_rt(rt, "and the walls?", history=history)
    ask_rt(rt, "and the walls?", history=history)
    assert len(gw.of("answer")) >= 2 and not any(e["kind"] == "answer_cache" for e in ask_rt(rt, "and the walls?", history=history)["events"])
    plain = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    rt2 = cached_runtime(plain)
    ask_rt(rt2, "and the walls?")                                                               # the same words WITHOUT history are cached normally
    ask_rt(rt2, "and the walls?")
    assert len(plain.of("answer")) == 1


def test_a_published_change_to_a_passage_misses_the_cache(graded):
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    ask_rt(cached_runtime(gw, [chunk()]))
    ask_rt(cached_runtime(gw, [chunk("- Fine line.\n- A rewritten line.")]))
    assert len(gw.of("answer")) == 2
    ask_rt(cached_runtime(gw, [chunk()]))                                                        # the old text is still the old key
    assert len(gw.of("answer")) == 2


def test_a_new_scope_a_new_model_or_a_new_grader_prompt_misses_the_cache(graded, monkeypatch):
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    rt = cached_runtime(gw)
    ask_rt(rt)
    assert len(gw.of("answer")) == 1
    monkeypatch.setenv("GRADER_PROMPT_VERSION", "g2")
    ask_rt(rt)
    assert len(gw.of("answer")) == 2
    monkeypatch.setenv("BULLSAI_GRADER_MODEL", GRADER_MODEL)
    rt.model = "other-model"
    ask_rt(rt)
    assert len(gw.of("answer")) == 3
    service.ask("walls?", "", True, ["Lecture 99 - Test"], runtime=cached_runtime(gw), ctx=EMPTY)      # a different lecture scope
    assert len(gw.of("answer")) == 4


def test_a_rewrite_that_passed_is_cached_under_the_original_question(graded):
    better = f"The walls are six, as the notes say. {CITE}\n{CLOSING}"
    gw = Gateway(answers=[reply(ANSWER), reply(better)], grades=[verdict("fix", claims=BAD_CLAIM), verdict()])
    rt = cached_runtime(gw)
    assert ask_rt(rt)["grade"] == "checked"
    again = ask_rt(rt)
    assert again["grade"] == "checked" and "as the notes say" in again["answer_text"] and len(gw.of("answer")) == 2


def test_the_cache_is_emptied_when_notes_are_published_and_expires_after_seven_days(monkeypatch):
    answer_cache.put("k", {"covered": True, "answer": "x"}, now=1000.0)
    assert answer_cache.get("k", now=1000.0 + 6 * 86400) is not None
    assert answer_cache.get("k", now=1000.0 + 8 * 86400) is None
    answer_cache.put("k2", {"covered": True, "answer": "y"})
    answer_cache.clear()
    assert answer_cache.get("k2") is None


def test_the_swap_hook_clears_the_answer_cache(monkeypatch):
    from src import notes_manager as NM
    called = []
    monkeypatch.setattr(answer_cache, "clear", lambda: called.append(1))
    monkeypatch.setattr(NM, "_fresh_chroma", lambda: None)
    monkeypatch.setattr(NM, "RELOAD", [])
    NM._after_swap()
    assert called == [1]


def test_the_answer_cache_can_be_switched_off(graded, monkeypatch):
    monkeypatch.setenv("ANSWER_CACHE", "off")
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    rt = cached_runtime(gw)
    ask_rt(rt)
    ask_rt(rt)
    assert len(gw.of("answer")) == 2


def test_a_cached_answer_still_passes_through_the_students_safe_layer(graded):
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    rt = cached_runtime(gw)
    out1 = service.ask_for_student("walls?", "", True, None, runtime=rt, ctx=EMPTY)
    out2 = service.ask_for_student("walls?", "", True, None, runtime=rt, ctx=EMPTY)
    assert out1["view"]["answer_text"] == out2["view"]["answer_text"] and out2["view"]["grade"] == "checked"
    assert out2["tokens"] == {"input": 0, "output": 0}


# ---- item 9: CPU ----------------------------------------------------------------------------------------------------------------------
def test_the_embedding_model_is_built_on_the_cpu_with_two_threads_unless_told_otherwise(monkeypatch):
    from src.retrieval import search
    monkeypatch.setenv("EMBED_DEVICE", "")
    monkeypatch.setenv("EMBED_THREADS", "")
    assert search.embed_device() == "cpu" and search.embed_threads() == 2
    monkeypatch.setenv("EMBED_DEVICE", "mps")
    monkeypatch.setenv("EMBED_THREADS", "4")
    assert search.embed_device() == "mps" and search.embed_threads() == 4
    monkeypatch.setenv("EMBED_THREADS", "zero")
    assert search.embed_threads() == 2


def test_the_searcher_passes_the_device_and_sets_the_torch_threads(monkeypatch):
    import sys
    import types
    from src.retrieval import search
    seen = {}
    fake_st = types.ModuleType("sentence_transformers")
    fake_st.SentenceTransformer = lambda name, device=None: seen.update(name=name, device=device) or object()
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)
    threads = []
    fake_torch = types.ModuleType("torch")
    fake_torch.set_num_threads = lambda n: threads.append(n)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setenv("EMBED_DEVICE", "")
    monkeypatch.setenv("EMBED_THREADS", "")
    s = search.Searcher.__new__(search.Searcher)
    s._model = None
    s.model
    assert seen["device"] == "cpu" and threads == [2]


def test_the_search_runs_in_a_worker_thread_not_on_the_event_loop():
    import inspect
    from app_api.routers import ask as ask_router
    from starlette.concurrency import run_in_threadpool
    assert "run_in_threadpool(answer" in inspect.getsource(ask_router.ask) and "service.ask_for_student" in inspect.getsource(ask_router.answer)
    import pathlib
    for p in pathlib.Path("app_api/routers").glob("*.py"):                                     # no other async endpoint touches the search or the models
        text = p.read_text(encoding="utf-8")
        for chunk_ in text.split("\nasync def ")[1:]:
            body = chunk_.split("\n@router")[0]
            assert "searcher" not in body and "complete_json" not in body, p.name


# ---- Step 5A carry-over: the hard deadline of the whole ask request, "Continue preparing" is not a new build ---------------------
def test_the_whole_ask_request_is_capped_and_the_late_answer_is_not_saved(world, stud, monkeypatch):
    monkeypatch.setenv("ASK_HARD_DEADLINE_S", "0.4")
    monkeypatch.setenv("GRADER_MODE", "off")

    class Slow(Gateway):
        def create(self, **kw):
            time.sleep(1.2)
            return super().create(**kw)
    use_gateway(world, Slow(answers=[HAND_ANSWER]))
    cid = stud.post("/api/chats").json()["id"]
    t0 = time.monotonic()
    r = stud.post("/api/ask", json={"chat_id": cid, "question": "carpal tunnel?", "length": "brief", "request_id": "hard-deadline-1"})
    assert time.monotonic() - t0 < 1.0
    assert r.status_code == 503 and r.headers["Retry-After"] == "10"
    body = r.json()
    assert body["error"] == "busy" and body["message"] == "This is taking longer than usual. Please try again." and body["request_id"]
    time.sleep(1.6)                                                              # the worker thread finishes in the background ...
    assert stud.get(f"/api/chats/{cid}").json()["messages"] == []                # ... and saves nothing under the student's name
    assert stud.get("/api/ask/status/hard-deadline-1").json()["stage"] == "done"


def test_the_ask_gate_place_is_given_back_only_when_the_abandoned_work_has_ended(world, stud, monkeypatch):
    monkeypatch.setenv("ASK_HARD_DEADLINE_S", "0.3")
    monkeypatch.setenv("ASK_MAX_CONCURRENT", "1")
    monkeypatch.setenv("GATEWAY_QUEUE_TIMEOUT_S", "0.2")
    monkeypatch.setenv("GRADER_MODE", "off")

    class Slow(Gateway):
        def create(self, **kw):
            time.sleep(1.0)
            return super().create(**kw)
    use_gateway(world, Slow(answers=[HAND_ANSWER]))
    cid = stud.post("/api/chats").json()["id"]
    assert stud.post("/api/ask", json={"chat_id": cid, "question": "carpal tunnel?", "length": "brief"}).json()["message"].startswith("This is taking")
    second = stud.post("/api/ask", json={"chat_id": cid, "question": "carpal tunnel two?", "length": "brief"})
    assert second.status_code == 503 and second.json()["message"].startswith("Lots of students")     # the first thread still holds the one place


def test_the_hard_deadline_default_is_75_and_it_is_documented_with_the_proxy_and_front_end_timeouts(monkeypatch):
    monkeypatch.setenv("ASK_HARD_DEADLINE_S", "")
    assert gateway.ask_hard_deadline() == 75.0
    text = open("docs/DEPLOY.md", encoding="utf-8").read()
    assert "ASK_HARD_DEADLINE_S" in text and "90 s" in text and "85 s" in text and "ANSWER_CACHE=off" in text


def test_continue_preparing_does_not_count_against_the_hourly_quiz_limit(world, stud, monkeypatch):
    from app_api.routers import quiz as quiz_router
    from src import ratelimit
    use_gateway(world)
    monkeypatch.setenv("RATE_QUIZ_PER_HOUR", "1")
    monkeypatch.setattr(quiz_router.Jobs, "_run", lambda self, job, work: job.update(done=True))
    monkeypatch.setattr(quiz_router.QuizStore, "get_quiz", lambda self, owner, qid: {"status": "offer"})
    build = {"mode": "topic", "topic": "carpal tunnel", "n": 5}
    assert stud.post("/api/quiz/build", json=build).status_code == 200                       # a brand-new build: counted (1 of 1)
    assert stud.post("/api/quiz/build", json=build).status_code == 429                       # a second new one is over the limit
    for _ in range(3):
        r = stud.post("/api/quiz/build", json={**build, "continue_quiz_id": "q-offer"})       # continuing the same quiz: never counted
        assert r.status_code == 200, r.text
    import sqlite3
    con = sqlite3.connect(ratelimit.DB_PATH)
    try:
        assert con.execute("SELECT count(*) FROM uses WHERE key = 'quiz'").fetchone()[0] == 1
    finally:
        con.close()
