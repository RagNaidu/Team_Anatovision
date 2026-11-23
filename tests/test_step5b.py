"""Step 5B: state that used to live in one process (ask progress, quiz jobs, login throttles) is in app_state.db; a safe notes publish (no global RERANK flip, a
maintenance window, a versioned index with an atomic pointer, a background job); accounts without SSO (class list import, one-time passwords, forced change).
BullsAI is never called; every data file is a temporary copy."""
import csv
import io
import json
import os
import re
import sqlite3
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app_api import config
from app_api.main import create_app
from src import appstate, auth, index_versions, publish_window, roster, service
from tests.test_api import HAND, PW, client, login, prof, stud, world                              # noqa: E402,F401  (fixtures)

NY = ZoneInfo("America/New_York")


def second_app_client(cookie_from):
    """A NEW app instance on the SAME databases (a restart or a second worker): a client that carries the given session cookie."""
    c = TestClient(create_app(warm_runtime=False))
    c.__enter__()
    c.cookies.set(config.COOKIE_NAME, cookie_from.cookies.get(config.COOKIE_NAME))
    return c


# ---- item 1: ask progress ----------------------------------------------------------------------------------------------------------
def test_ask_progress_is_read_by_a_new_app_instance_with_the_same_database(world, stud):
    from app_api.routers.ask import Progress
    p = Progress()
    p.start("rid-restart", "stud")
    p.move("rid-restart", "writing", "stud")
    other = second_app_client(stud)
    try:
        assert other.get("/api/ask/status/rid-restart").json() == {"stage": "writing"}            # answered by "another worker" / after a restart
    finally:
        other.__exit__(None, None, None)


def test_ask_progress_never_goes_backwards_and_entries_expire_after_two_minutes(monkeypatch):
    from app_api.errors import ApiError
    from app_api.routers import ask
    p = ask.Progress()
    t = [1000.0]
    monkeypatch.setattr(ask.time, "time", lambda: t[0])
    p.start("a", "u")
    p.move("a", "verifying", "u")
    p.move("a", "reading", "u")
    assert p.get("a", "u") == "verifying"
    t[0] += 121
    with pytest.raises(ApiError) as exc:
        p.get("a", "u")
    assert exc.value.status == 404
    p.start("b", "u")                                                                               # the next start cleans the old rows
    with appstate.read() as con:
        assert con.execute("SELECT count(*) AS c FROM ask_progress").fetchone()["c"] == 1


def test_a_student_cannot_read_or_move_another_students_ask_status(world, stud, client):
    from app_api.errors import ApiError
    from app_api.routers.ask import Progress
    p = Progress()
    p.start("mine-0001", "stud")
    assert stud.get("/api/ask/status/mine-0001").status_code == 200
    stud.post("/api/auth/logout")
    login(client, "other")
    r = client.get("/api/ask/status/mine-0001")
    assert r.status_code == 404                                                                     # the same answer as "no such question": nothing is revealed
    with pytest.raises(ApiError) as exc:
        p.start("mine-0001", "other")                                                               # nor can another user claim the id
    assert exc.value.status == 409
    p.move("mine-0001", "done", "other")                                                            # a refused start must not finish somebody else's request
    assert p.get("mine-0001", "stud") != "done"


def test_the_ask_status_response_shape_is_unchanged(world, stud):
    from app_api.routers.ask import Progress
    Progress().start("shape-0001", "stud")
    assert stud.get("/api/ask/status/shape-0001").json() == {"stage": "searching"}


# ---- item 1: quiz jobs --------------------------------------------------------------------------------------------------------------
def dead_pid():
    pid = 4_000_000
    while True:
        try:
            os.kill(pid, 0)
            pid += 1
        except ProcessLookupError:
            return pid
        except PermissionError:
            pid += 1


def test_a_quiz_job_is_readable_from_another_instance_and_belongs_to_its_owner():
    from app_api.errors import ApiError
    from app_api.routers.quiz import Jobs
    gate = threading.Event()
    first = Jobs()
    jid = first.start("alice", {"n": 5}, lambda progress: (progress(2, 5, "Writing and checking new questions"), gate.wait(10), {"status": "ready", "quiz_id": "q1", "have": 5, "requested": 5})[2])
    try:
        deadline = time.time() + 5
        while time.time() < deadline and Jobs().get("alice", jid)["have"] != 2:
            time.sleep(0.02)
        st = Jobs().get("alice", jid)                                                               # a different Jobs object: only the database is shared
        assert st == {"done": False, "have": 2, "requested": 5, "note": "Writing and checking new questions", "result": None}
        with pytest.raises(ApiError) as exc:
            Jobs().get("bob", jid)
        assert exc.value.status == 404
        with pytest.raises(ApiError) as busy:
            Jobs().start("alice", {"n": 5}, lambda progress: {"status": "ready"})                  # one running build per user, across instances too
        assert busy.value.status == 409
    finally:
        gate.set()
    deadline = time.time() + 5
    while time.time() < deadline and not Jobs().get("alice", jid)["done"]:
        time.sleep(0.02)
    assert Jobs().get("alice", jid)["result"]["status"] == "ready"


def test_a_job_cut_off_by_a_restart_becomes_failed_with_a_clear_message():
    from app_api.routers.quiz import Jobs, RESTART_MESSAGE
    gate = threading.Event()
    jid = Jobs().start("alice", {"n": 5}, lambda progress: (progress(3, 5), gate.wait(10), {"status": "ready"})[2])
    try:
        time.sleep(0.2)
        with appstate.txn() as con:                                                                  # the process that owned the job is gone
            con.execute("UPDATE quiz_jobs SET pid = ? WHERE job_id = ?", (dead_pid(), jid))
        assert Jobs().fail_interrupted() == 1
        st = Jobs().get("alice", jid)
        assert st["done"] is True and st["result"]["status"] == "failed" and st["result"]["message"] == RESTART_MESSAGE == "The server restarted. Please start the quiz again."
        assert st["have"] == 3 and st["requested"] == 5
        Jobs().start("alice", {"n": 5}, lambda progress: {"status": "ready"})                        # and the student may start again
    finally:
        gate.set()


def test_startup_marks_leftover_running_jobs_failed_but_leaves_a_live_workers_job(tmp_path, monkeypatch):
    now = time.time()
    with appstate.txn() as con:
        for jid, pid in (("dead-job", dead_pid()), ("live-job", os.getppid())):                      # the parent process is alive and is not this one
            con.execute("INSERT INTO quiz_jobs (job_id, owner, created, updated, done, have, requested, note, pid) VALUES (?,?,?,?,0,1,5,'',?)", (jid, "u", now, now, pid))
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    with TestClient(create_app(warm_runtime=False)):
        pass
    with appstate.read() as con:
        done = {r["job_id"]: r["done"] for r in con.execute("SELECT job_id, done FROM quiz_jobs")}
    assert done == {"dead-job": 1, "live-job": 0}


def test_the_quiz_job_response_shapes_are_unchanged(world, stud, monkeypatch):
    from app_api.routers import quiz as quiz_router
    monkeypatch.setattr(quiz_router.Jobs, "_run", lambda self, job, work: job.update(done=True, have=0))
    r = stud.post("/api/quiz/build", json={"mode": "topic", "topic": "carpal tunnel", "n": 5})
    assert r.status_code == 200 and set(r.json()) == {"job_id"}
    st = stud.get(f"/api/quiz/jobs/{r.json()['job_id']}").json()
    assert set(st) == {"done", "have", "requested", "note", "result"} and st["done"] is True


# ---- item 1: login throttles ---------------------------------------------------------------------------------------------------------
def bad_login(c, user="stud"):
    return c.post("/api/auth/login", json={"username": user, "password": "wrong-wrong-wrong"})


def test_five_failures_for_a_username_lock_it_and_a_new_app_instance_still_sees_the_lock(world, client):
    for _ in range(5):
        assert bad_login(client).status_code == 401
    assert bad_login(client).status_code == 429
    again = TestClient(create_app(warm_runtime=False))                                               # a restart / another worker
    with again:
        assert again.post("/api/auth/login", json={"username": "stud", "password": PW}).status_code == 429      # even the RIGHT password is refused while locked
        assert again.post("/api/auth/login", json={"username": "other", "password": PW}).status_code == 200     # another username is not affected


def test_the_per_address_limit_uses_login_ip_max_and_survives_a_restart(world, client, monkeypatch):
    monkeypatch.setenv("LOGIN_IP_MAX", "3")
    for name in ("a1", "a2", "a3"):
        assert bad_login(client, name).status_code == 401                                            # three different usernames from one address
    assert bad_login(client, "a4").status_code == 429
    again = TestClient(create_app(warm_runtime=False))
    with again:
        assert again.post("/api/auth/login", json={"username": "other", "password": PW}).status_code == 429


def test_the_window_is_five_minutes_and_a_success_clears_the_username_counter():
    auth.record_fail("ip:1.2.3.4", 1000.0)
    auth.record_fail("ip:1.2.3.4", 1100.0)
    assert auth.fail_count("ip:1.2.3.4", 1200.0, 300) == 2
    assert auth.fail_count("ip:1.2.3.4", 1301.0, 300) == 1                                           # the first one left the window
    assert auth.fail_count("ip:1.2.3.4", 1500.0, 300) == 0
    auth.save_users({"a": auth.new_record("A", "student", "right-password")})
    for _ in range(3):
        assert auth.authenticate("a", "nope-nope-nope") is None
    assert auth.fail_count("user:a", time.time()) == 3
    assert auth.authenticate("a", "right-password")
    assert auth.fail_count("user:a", time.time()) == 0


def test_the_reset_helpers_older_code_calls_still_work(world):
    from app_api.routers import auth as auth_router
    auth.record_fail("user:x", time.time())
    auth.record_fail("ip:y", time.time())
    auth._fails.clear()
    assert auth.fail_count("user:x", time.time()) == 0 and auth.fail_count("ip:y", time.time()) == 1
    auth_router._fails.clear()
    assert auth.fail_count("ip:y", time.time()) == 0


def test_the_failure_counters_never_hold_a_password_or_a_question(world, client):
    bad_login(client)
    with appstate.read() as con:
        rows = con.execute("SELECT * FROM login_fails").fetchall()
    assert rows and set(rows[0]) == {"key", "ts"} and "wrong-wrong" not in json.dumps(rows)


# ---- item 2a: no global RERANK flip --------------------------------------------------------------------------------------------------
ENV_EVENTS = []
ENV_ON = [False]


def _audit(event, args):
    if ENV_ON[0] and event in ("os.putenv", "os.unsetenv"):
        ENV_EVENTS.append((event, args[0]))


sys.addaudithook(_audit)

from tests.test_notes_manager import ZEBRA, api, docx_bytes, lab, publish_via_api, sign_in      # noqa: E402,F401  (fixtures)
from src import notes_manager as NM                                                          # noqa: E402


def upload_zebra(api):
    sign_in(api, "prof")
    r = api.post("/api/admin/notes", files={"file": ("Lecture 50 - Zebra Anatomy.docx", docx_bytes(ZEBRA))})
    assert r.status_code == 200, r.text
    return r.json()["doc_id"]


def test_a_publish_never_touches_the_process_environment(lab, monkeypatch):
    up = NM.create_upload("prof", "Lecture 50 - Zebra Anatomy.docx", docx_bytes(ZEBRA))
    ENV_EVENTS.clear()
    ENV_ON[0] = True
    try:
        NM.publish("prof", up["doc_id"], access="all")
    finally:
        ENV_ON[0] = False
    assert ENV_EVENTS == []                                                                          # not even a flip that is put back afterwards


def test_the_retrieval_check_turns_rerank_off_with_an_argument_and_live_questions_keep_it(lab, monkeypatch):
    from src import llm
    from src.retrieval.search import Searcher
    monkeypatch.setenv("RERANK", "on")
    seen = []
    real = Searcher.search

    def spy(self, query, k=5, allowed_lectures=None, rerank=True):
        seen.append({"rerank": rerank, "env_says_rerank_on": llm.rerank_enabled()})
        return real(self, query, k=k, allowed_lectures=allowed_lectures, rerank=rerank)
    monkeypatch.setattr(Searcher, "search", spy)
    up = NM.create_upload("prof", "Lecture 50 - Zebra Anatomy.docx", docx_bytes(ZEBRA))
    NM.publish("prof", up["doc_id"], access="all")
    checks = [s for s in seen]
    assert checks and all(s["rerank"] is False for s in checks)                                      # the check's own searches skip the reranker ...
    assert all(s["env_says_rerank_on"] for s in checks) and os.environ["RERANK"] == "on"            # ... while the process setting every live question reads never changed


def test_no_environment_write_is_left_in_the_notes_manager():
    text = Path("src/notes_manager.py").read_text(encoding="utf-8")
    assert "os.environ" not in text and "RERANK" not in text.replace("rerank=False", "")


# ---- item 2b: the publish window --------------------------------------------------------------------------------------------------------
def at(h, m=0, day=10):
    return datetime(2026, 11, day, h, m, tzinfo=NY)


def test_window_parsing_inside_outside_and_across_midnight():
    assert publish_window.parse("") == [] and publish_window.is_open(at(12), text="")
    assert publish_window.parse("18:00-07:00") == [(1080, 420)]
    for h, m, want in ((18, 0, True), (23, 59, True), (0, 0, True), (6, 59, True), (7, 0, False), (12, 0, False), (17, 59, False)):
        assert publish_window.is_open(at(h, m), text="18:00-07:00") is want, (h, m)
    assert publish_window.is_open(at(12, 30), text="12:00-13:00,18:00-07:00") and not publish_window.is_open(at(14), text="12:00-13:00,18:00-07:00")
    assert publish_window.is_open(datetime(2026, 11, 10, 23, 30, tzinfo=ZoneInfo("UTC")), text="18:00-07:00") is True         # an aware time is converted to PUBLISH_TZ first: 23:30 UTC is 18:30 in New York
    for bad in ("18:00", "25:00-07:00", "18:00-18:00", "soon", "18:00-07:60"):
        with pytest.raises(publish_window.WindowError):
            publish_window.parse(bad)


def test_the_window_is_read_in_publish_tz(monkeypatch):
    monkeypatch.setenv("PUBLISH_WINDOW", "18:00-07:00")
    monkeypatch.setenv("PUBLISH_TZ", "America/New_York")
    assert publish_window.is_open(datetime(2026, 11, 10, 12, 0, tzinfo=ZoneInfo("UTC"))) is False   # noon UTC is 07:00 in New York: just closed
    assert publish_window.is_open(datetime(2026, 11, 10, 23, 30, tzinfo=ZoneInfo("UTC"))) is True    # 23:30 UTC is 18:30 in New York
    monkeypatch.setenv("PUBLISH_TZ", "Pacific/Auckland")
    assert publish_window.is_open(datetime(2026, 11, 10, 12, 0, tzinfo=ZoneInfo("UTC"))) is True    # 01:00 the next day in Auckland


def test_the_default_zone_and_an_empty_window_mean_always_open(monkeypatch):
    monkeypatch.setenv("PUBLISH_WINDOW", "")
    monkeypatch.setenv("PUBLISH_TZ", "")
    assert publish_window.tz_name() == "America/New_York" and publish_window.is_open() and publish_window.status()["window"] == ""


def test_production_refuses_a_window_or_zone_it_cannot_read(monkeypatch):
    monkeypatch.setenv("PUBLISH_WINDOW", "whenever")
    monkeypatch.setenv("PUBLISH_TZ", "Mars/Olympus")
    problems = publish_window.problems()
    assert len(problems) == 2 and "PUBLISH_WINDOW" in problems[0] and "PUBLISH_TZ" in problems[1]
    from app_api import startup
    assert any("PUBLISH_WINDOW" in p for p in startup.problems())


def test_meta_shows_the_window_and_whether_it_is_open(world, client, monkeypatch):
    assert client.get("/api/meta").json()["publish_window"] is None
    monkeypatch.setenv("PUBLISH_WINDOW", "18:00-07:00")
    monkeypatch.setattr(publish_window, "_now", lambda: at(12))
    assert client.get("/api/meta").json()["publish_window"] == {"window": "18:00-07:00", "tz": "America/New_York", "open": False}
    monkeypatch.setattr(publish_window, "_now", lambda: at(20))
    assert client.get("/api/meta").json()["publish_window"]["open"] is True


def test_publish_outside_the_window_is_409_until_the_professor_overrides(api, monkeypatch):
    doc = upload_zebra(api)
    monkeypatch.setenv("PUBLISH_WINDOW", "18:00-07:00")
    monkeypatch.setattr(publish_window, "_now", lambda: at(12))
    r = api.post(f"/api/admin/notes/{doc}/publish", json={"access": "all"})
    assert r.status_code == 409 and r.json()["error"] == "publish_window" and "18:00 and 07:00" in r.json()["message"] and r.json()["request_id"]
    assert api.post(f"/api/admin/notes/{doc}/publish", json={"access": "all", "override": False}).status_code == 409
    with appstate.read() as con:
        assert con.execute("SELECT count(*) AS c FROM publish_jobs").fetchone()["c"] == 0           # refused before any job
    assert publish_via_api(api, doc, {"access": "all", "override": True})["version"] == 1            # with override=true it publishes


def test_publish_inside_the_window_and_with_no_window_just_works(api, monkeypatch):
    doc = upload_zebra(api)
    monkeypatch.setenv("PUBLISH_WINDOW", "18:00-07:00")
    monkeypatch.setattr(publish_window, "_now", lambda: at(23))
    assert publish_via_api(api, doc, {"access": "all"})["version"] == 1


# ---- item 2c: the versioned index --------------------------------------------------------------------------------------------------------
def make_index(path, label):
    (path / "chroma").mkdir(parents=True)
    (path / "chunks.jsonl").write_text(label)
    (path / "chroma" / "marker.txt").write_text(label)


def read_version(index_dir):
    """What a reader sees: the pointer is followed ONCE, then both files come from that one directory."""
    base = Path(os.path.realpath(index_dir))
    return (base / "chunks.jsonl").read_text(), (base / "chroma" / "marker.txt").read_text()


def test_a_plain_index_directory_becomes_v1_and_a_pointer(tmp_path):
    idx = tmp_path / "index"
    make_index(idx, "one")
    assert index_versions.ensure_layout(idx) == 1
    assert idx.is_symlink() and index_versions.active_number(idx) == 1 and (tmp_path / "index_versions" / "v1" / "chunks.jsonl").read_text() == "one"
    assert read_version(idx) == ("one", "one")
    assert index_versions.ensure_layout(idx) == 1                                                    # again: nothing changes
    assert index_versions.stored_number() == 1
    assert index_versions.ensure_layout(tmp_path / "nothing-here") is None


def build(idx, label):
    n, building = index_versions.next_slot(idx)
    make_index(building, label)
    assert not (index_versions.versions_dir(idx) / f"v{n}").exists()                                 # not visible under its final name while it is being built
    return index_versions.activate(idx, n)


def test_a_new_version_goes_live_by_one_pointer_switch_and_old_ones_are_pruned(tmp_path):
    idx = tmp_path / "index"
    make_index(idx, "v-1")
    index_versions.ensure_layout(idx)
    for k in range(2, 7):
        assert build(idx, f"v-{k}") == k
        assert read_version(idx) == (f"v-{k}", f"v-{k}") and index_versions.stored_number() == k
    assert index_versions.numbers(idx) == [4, 5, 6]                                                  # the active one and the last 2 older ones; 1 to 3 are gone
    assert not list(index_versions.versions_dir(idx).glob("*.building"))


def test_rollback_moves_the_pointer_back_and_tells_the_workers(tmp_path):
    idx = tmp_path / "index"
    make_index(idx, "a")
    index_versions.ensure_layout(idx)
    build(idx, "b")
    build(idx, "c")
    assert index_versions.rollback(idx) == 2 and read_version(idx) == ("b", "b") and index_versions.stored_number() == 2
    assert index_versions.rollback(idx) == 1 and read_version(idx) == ("a", "a")
    with pytest.raises(LookupError):
        index_versions.rollback(idx)
    assert build(idx, "d") == 4                                                                      # the next number is above every existing one


def test_a_reader_never_sees_a_half_built_index_while_versions_switch(tmp_path):
    idx = tmp_path / "index"
    make_index(idx, "0")
    index_versions.ensure_layout(idx)
    stop, bad, seen = threading.Event(), [], set()

    def reader():
        while not stop.is_set():
            try:
                chunks, marker = read_version(idx)
                if chunks != marker or not chunks.isdigit():
                    bad.append((chunks, marker))
                seen.add(chunks)
            except Exception as exc:                                                                 # a missing file, a missing directory: a reader failed
                bad.append(repr(exc))
    threads = [threading.Thread(target=reader) for _ in range(3)]
    [t.start() for t in threads]
    for k in range(1, 61):
        build(idx, str(k))
    stop.set()
    [t.join(timeout=10) for t in threads]
    assert bad == [] and len(seen) > 1


def test_the_searcher_follows_the_pointer_once_and_keeps_its_version(tmp_path, monkeypatch):
    from src.retrieval import search
    idx = tmp_path / "index"
    make_index(idx, "one")
    index_versions.ensure_layout(idx)
    monkeypatch.setattr(search, "CHUNKS_PATH", idx / "chunks.jsonl")
    monkeypatch.setattr(search, "CHROMA_DIR", idx / "chroma")
    chunks, chroma = search.index_paths()
    assert chunks == tmp_path / "index_versions" / "v1" / "chunks.jsonl" and chroma == tmp_path / "index_versions" / "v1" / "chroma"
    build(idx, "two")
    assert search.index_paths()[0].parent.name == "v2" and chunks.read_text() == "one"                # the earlier paths still read the old, complete version


def test_a_failed_activation_leaves_the_old_version_live(tmp_path):
    idx = tmp_path / "index"
    make_index(idx, "keep")
    index_versions.ensure_layout(idx)
    with pytest.raises(FileNotFoundError):
        index_versions.activate(idx, 99)
    assert read_version(idx) == ("keep", "keep") and index_versions.active_number(idx) == 1


def make_runtime(loads, label):
    def factory():
        loads.append(label)
        return SimpleNamespace(note_lectures=frozenset(), name=f"{label}-{len(loads)}")
    return service.Runtime(searcher=SimpleNamespace(name=f"{label}-0"), next_of={}, client=None, model="m", searcher_factory=factory)


def test_two_workers_notice_a_new_index_version_within_the_check_interval(tmp_path, monkeypatch):
    monkeypatch.setenv("INDEX_CHECK_SECONDS", "0.05")
    monkeypatch.setattr(service.qa, "next_sections", lambda s: {})
    idx = tmp_path / "index"
    make_index(idx, "1")
    index_versions.ensure_layout(idx)
    loads = []
    w1, w2 = make_runtime(loads, "w1"), make_runtime(loads, "w2")
    t0 = time.monotonic()
    assert service.maybe_reload_index(w1, t0) is False and service.maybe_reload_index(w2, t0) is False        # the first look only records the version
    assert w1.index_seen == w2.index_seen == 1
    build(idx, "2")                                                                                  # worker A (somebody else) publishes
    assert service.maybe_reload_index(w1, t0 + 0.01) is False                                        # inside the interval: no check at all
    assert service.maybe_reload_index(w1, t0 + 0.2) is True and service.maybe_reload_index(w2, t0 + 0.2) is True
    assert loads == ["w1", "w2"] and w1.searcher.name == "w1-1" and w2.index_seen == 2
    assert service.maybe_reload_index(w1, t0 + 0.4) is False and loads == ["w1", "w2"]               # and not again until the version moves
    index_versions.rollback(idx)
    assert service.maybe_reload_index(w2, t0 + 0.6) is True and w2.index_seen == 1                   # a rollback is a change too


def test_a_reload_waits_while_a_staged_copy_is_open_and_is_retried(tmp_path, monkeypatch):
    from src.ingest import stage as ST
    monkeypatch.setenv("INDEX_CHECK_SECONDS", "0.05")
    monkeypatch.setattr(service.qa, "next_sections", lambda s: {})
    idx = tmp_path / "index"
    make_index(idx, "1")
    index_versions.ensure_layout(idx)
    loads = []
    w = make_runtime(loads, "w")
    service.maybe_reload_index(w, 1.0)                                                               # the first look records the version
    build(idx, "2")
    monkeypatch.setattr(ST, "active", lambda: 1)                                                     # this process is working on a staged copy
    assert service.maybe_reload_index(w, 2.0) is False and loads == []
    monkeypatch.setattr(ST, "active", lambda: 0)
    assert service.maybe_reload_index(w, 2.1) is True and loads == ["w"]


def test_a_failing_reload_keeps_the_old_searcher_and_is_retried(tmp_path, monkeypatch):
    monkeypatch.setenv("INDEX_CHECK_SECONDS", "0.05")
    monkeypatch.setattr(service.qa, "next_sections", lambda s: {})
    idx = tmp_path / "index"
    make_index(idx, "1")
    index_versions.ensure_layout(idx)
    calls = []

    def factory():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("half-read")
        return SimpleNamespace(name="new")
    rt = service.Runtime(searcher=SimpleNamespace(name="old"), next_of={}, client=None, model="m", searcher_factory=factory)
    service.maybe_reload_index(rt, 1.0)
    build(idx, "2")
    assert service.maybe_reload_index(rt, 2.0) is False and rt.searcher.name == "old"
    assert service.maybe_reload_index(rt, 2.1) is True and rt.searcher.name == "new"


def test_the_request_path_checks_the_index_version(monkeypatch):
    from app_api import deps
    seen = []
    monkeypatch.setattr(service, "maybe_reload_index", lambda rt, now=None: seen.append(rt) or False)
    rt = SimpleNamespace(searcher=None)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(runtime=rt)))
    assert deps.runtime(request) is rt and seen == [rt]                                              # deps.runtime is a dependency of every call that uses the search


def test_a_publish_builds_the_index_in_a_version_directory_and_switches_the_pointer(lab):
    from src.retrieval import index as IDX
    up = NM.create_upload("prof", "Lecture 50 - Zebra Anatomy.docx", docx_bytes(ZEBRA))
    NM.publish("prof", up["doc_id"], access="all")
    live_index = Path(NM.live()["index"])
    assert live_index.is_symlink() and index_versions.active_number(live_index) == 2                  # the first publish converted the plain dir to v1, then built v2
    assert read_chunks_ids(live_index) and (index_versions.versions_dir(live_index) / "v1").is_dir()
    assert index_versions.stored_number() == 2
    NM.edit_sections("prof", up["doc_id"], [{"index": 0, "text": "The zebra hoof is one digit."}])
    assert index_versions.active_number(live_index) == 3 and index_versions.numbers(live_index) == [1, 2, 3]
    assert list((NM.BACKUP_DIR).glob("*/index"))                                                      # the backup under notes_swaps still holds an index copy


def read_chunks_ids(live_index):
    return [json.loads(line)["id"] for line in (live_index / "chunks.jsonl").read_text().splitlines() if line.strip()]


def test_a_failed_retrieval_check_leaves_the_pointer_where_it_was(lab, monkeypatch):
    up = NM.create_upload("prof", "Lecture 50 - Zebra Anatomy.docx", docx_bytes(ZEBRA))
    live_index = Path(NM.live()["index"])
    index_versions.ensure_layout(live_index)
    before = index_versions.active_number(live_index)
    monkeypatch.setattr(NM, "retrieval_check", lambda *a, **k: (_ for _ in ()).throw(NM.ManagerError("check failed", 409)))
    with pytest.raises(NM.ManagerError):
        NM.publish("prof", up["doc_id"], access="all")
    assert index_versions.active_number(live_index) == before and index_versions.numbers(live_index) == [before]


def test_the_startup_conversion_runs_only_in_production_or_when_asked(tmp_path, monkeypatch):
    from src.retrieval import index as IDX
    idx = tmp_path / "index"
    make_index(idx, "x")
    monkeypatch.setattr(IDX, "INDEX_DIR", idx)
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "s.db"))
    monkeypatch.setenv("INDEX_VERSIONING", "")
    with TestClient(create_app(warm_runtime=False)):
        pass
    assert not idx.is_symlink()                                                                      # development default: left alone (the first publish converts it)
    monkeypatch.setenv("INDEX_VERSIONING", "on")
    with TestClient(create_app(warm_runtime=False)):
        pass
    assert idx.is_symlink() and index_versions.active_number(idx) == 1


# ---- item 2d: the publish job --------------------------------------------------------------------------------------------------------
def test_publish_answers_202_with_a_job_and_the_status_endpoint_shows_progress_and_the_result(api):
    doc = upload_zebra(api)
    r = api.post(f"/api/admin/notes/{doc}/publish", json={"access": "selected", "students": ["s2"]})
    assert r.status_code == 202 and set(r.json()) == {"job_id"}
    job = r.json()["job_id"]
    deadline, steps = time.time() + 30, set()
    while time.time() < deadline:
        st = api.get(f"/api/admin/notes/jobs/{job}").json()
        steps.add(st["step"])
        if st["done"]:
            break
        time.sleep(0.01)
    assert st["done"] and st["error"] is None and st["result"]["version"] == 1 and st["result"]["granted"] == 1
    assert set(st) == {"done", "step", "result", "error"}
    assert api.get("/api/admin/notes", params={"q": "zebra"}).json()["items"][0]["status"] == "published"


def test_a_publish_that_cannot_run_is_refused_at_once_not_as_a_failed_job(api):
    doc = upload_zebra(api)
    publish_via_api(api, doc, {"access": "all"})
    again = api.post(f"/api/admin/notes/{doc}/publish", json={"access": "all"})
    assert again.status_code == 409 and "no prepared version" in again.json()["error"].lower()
    assert api.post("/api/admin/notes/nope/publish", json={"access": "all"}).status_code == 404


def test_a_job_that_fails_reports_the_servers_message_and_status(api, monkeypatch):
    doc = upload_zebra(api)
    monkeypatch.setattr(NM, "retrieval_check", lambda *a, **k: (_ for _ in ()).throw(NM.ManagerError("The quick retrieval check failed: nothing was changed.", 409)))
    job = api.post(f"/api/admin/notes/{doc}/publish", json={"access": "all"}).json()["job_id"]
    for _ in range(600):
        st = api.get(f"/api/admin/notes/jobs/{job}").json()
        if st["done"]:
            break
        time.sleep(0.02)
    assert st["result"] is None and st["error"] == {"status": 409, "message": "The quick retrieval check failed: nothing was changed."}


def test_one_publish_of_a_document_at_a_time(api, monkeypatch):
    from app_api import publish_jobs
    from app_api.errors import ApiError
    doc = upload_zebra(api)
    gate = threading.Event()
    monkeypatch.setattr(NM, "publish", lambda *a, **k: (gate.wait(10), {"doc_id": doc, "version": 1})[1])
    first = publish_jobs.start("prof", doc, "all", [])
    try:
        with pytest.raises(ApiError) as exc:
            publish_jobs.start("prof", doc, "all", [])
        assert exc.value.status == 409
    finally:
        gate.set()
    for _ in range(300):
        if publish_jobs.status(first)["done"]:
            break
        time.sleep(0.02)
    assert publish_jobs.status(first)["result"]["version"] == 1


def test_a_publish_job_left_running_by_a_restart_is_marked_failed(api):
    from app_api import publish_jobs
    now = time.time()
    with appstate.txn() as con:
        con.execute("INSERT INTO publish_jobs (job_id, doc_id, user, created, updated, status, step, pid) VALUES ('stuck', 'd', 'prof', ?, ?, 'running', 'Building', ?)", (now, now, dead_pid()))
    assert publish_jobs.fail_interrupted() == 1
    st = publish_jobs.status("stuck")
    assert st["done"] and st["error"]["message"] == publish_jobs.RESTART_MESSAGE


def test_the_job_status_is_for_instructors_only(api):
    sign_in(api, "s1")
    assert api.get("/api/admin/notes/jobs/anything").status_code == 403
    assert api.post("/api/admin/notes/x/publish", json={"access": "all"}).status_code == 403


# ---- item 3: accounts without SSO ---------------------------------------------------------------------------------------------------------
def csv_bytes(rows, header=("username", "name", "lectures")):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def upload_roster(c, data, name="class.csv"):
    return c.post("/api/admin/students/import", files={"file": (name, data, "text/csv")})


def passwords_of(response):
    rows = list(csv.DictReader(io.StringIO(response.text)))
    return {r["username"]: r["temporary_password"] for r in rows}


GOOD = [("ann.lee", "Ann Lee", "L09-the-hand"), ("bo.chen", "Bo Chen", ""), ("cy.diaz", "", "")]


def test_the_preview_validates_everything_and_creates_nothing(world, prof):
    before = set(auth.load_users())
    data = csv_bytes([("ok.one", "Okay", "L09-the-hand"), ("ok.one", "Dup", ""), ("stud", "Exists", ""), ("a b", "Bad name", ""), ("inglis", "Reserved", ""), ("fine.two", "Fine", "L99-nope")])
    r = upload_roster(prof, data)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 6 and body["valid"] == 1 and body["invalid"] == 5 and body["import_id"]
    problems = {row["username"]: row["problems"] for row in body["rows"]}
    assert problems["ok.one"] == [] or "repeated" in " ".join(problems["ok.one"])
    assert any("already exists" in p for p in problems["stud"]) and any("3 to 40" in p for p in problems["a b"]) and any("reserved" in p for p in problems["inglis"])
    assert any("Unknown lecture id: L99-nope" in p for p in problems["fine.two"]) and any("repeated" in p for p in " ".join(problems["ok.one"]).split("|") + problems["ok.one"])
    assert set(auth.load_users()) == before                                                           # nothing was created


@pytest.mark.parametrize("data,msg", [(b"", "no students"), (b"name,lectures\nA,\n", "username"), (b"\xff\xfe\x00bad", "UTF-8"),
                                       (csv_bytes([(f"user{i:03d}", "", "") for i in range(301)]), "At most 300")])
def test_a_file_that_cannot_be_read_is_422_with_a_reason(world, prof, data, msg):
    r = upload_roster(prof, data)
    assert r.status_code == 422 and msg.lower() in r.json()["error"].lower()


def test_three_hundred_rows_are_accepted_and_a_bom_is_fine(world, prof):
    r = upload_roster(prof, b"\xef\xbb\xbf" + csv_bytes([(f"user{i:03d}", f"U {i}", "") for i in range(300)]))
    assert r.status_code == 200 and r.json()["total"] == 300 and r.json()["invalid"] == 0


def test_confirm_creates_every_student_in_one_transaction_and_returns_the_passwords_once(world, prof, client):
    r = upload_roster(prof, csv_bytes(GOOD))
    iid = r.json()["import_id"]
    assert r.json()["invalid"] == 0
    done = prof.post("/api/admin/students/import/confirm", json={"import_id": iid})
    assert done.status_code == 200 and done.headers["content-type"].startswith("text/csv") and "attachment" in done.headers["content-disposition"]
    assert done.headers["cache-control"] == "no-store"
    pw = passwords_of(done)
    assert set(pw) == {"ann.lee", "bo.chen", "cy.diaz"} and all(len(v) >= 10 for v in pw.values()) and len(set(pw.values())) == 3
    users = auth.load_users()
    assert users["ann.lee"]["must_change_password"] is True and users["ann.lee"]["allowed_lectures"] == ["Lecture 09 - The Hand"] and users["bo.chen"]["allowed_lectures"] == []
    assert users["cy.diaz"]["name"] == "cy.diaz" and users["ann.lee"]["role"] == "student"
    assert auth.authenticate("ann.lee", pw["ann.lee"])["must_change_password"] is True                # the temporary password works
    again = prof.post("/api/admin/students/import/confirm", json={"import_id": iid})
    assert again.status_code == 422 and not again.text.startswith("username")                       # the list is shown ONCE


def test_confirm_is_all_or_nothing(world, monkeypatch):
    auth.save_users({"prof": auth.new_record("P", "professor", PW)})
    iid = roster.preview("prof", csv_bytes(GOOD), lambda lid: "Lecture 09 - The Hand" if lid == "L09-the-hand" else None)["import_id"]
    real = appstate.user_put
    calls = []

    def flaky(con, username, rec):
        calls.append(username)
        if len(calls) == 3:
            raise RuntimeError("the disk failed on the third account")
        return real(con, username, rec)
    monkeypatch.setattr(appstate, "user_put", flaky)
    with pytest.raises(RuntimeError):
        roster.confirm("prof", iid)
    monkeypatch.setattr(appstate, "user_put", real)
    assert set(auth.load_users()) == {"prof"}                                                          # not one of the three exists
    rows, made = roster.confirm("prof", iid)                                                           # and the same import can be confirmed afterwards
    assert len(made) == 3 and set(auth.load_users()) == {"prof", "ann.lee", "bo.chen", "cy.diaz"}


def test_a_username_taken_between_preview_and_confirm_creates_nothing(world, prof):
    iid = upload_roster(prof, csv_bytes(GOOD)).json()["import_id"]
    auth.add_student("bo.chen", "Taken", "some-long-password")
    r = prof.post("/api/admin/students/import/confirm", json={"import_id": iid})
    assert r.status_code == 409 and "bo.chen" in r.json()["error"]
    assert "ann.lee" not in auth.load_users() and "cy.diaz" not in auth.load_users()


def test_confirming_a_file_with_problems_creates_nothing(world, prof):
    iid = upload_roster(prof, csv_bytes([("good.one", "", ""), ("stud", "", "")])).json()["import_id"]
    r = prof.post("/api/admin/students/import/confirm", json={"import_id": iid})
    assert r.status_code == 422 and "good.one" not in auth.load_users()


def test_an_import_belongs_to_the_professor_who_uploaded_it(world, prof, client):
    iid = upload_roster(prof, csv_bytes(GOOD)).json()["import_id"]
    assert prof.post("/api/admin/students/import/confirm", json={"import_id": "0" * 16}).status_code == 422
    auth.save_users({**auth.load_users(), "prof2": auth.new_record("Second", "professor", PW)})
    prof.post("/api/auth/logout")
    login(client, "prof2")
    assert client.post("/api/admin/students/import/confirm", json={"import_id": iid}).status_code == 422


def test_the_temporary_passwords_are_nowhere_in_plain_text(world, prof, caplog, tmp_path):
    import logging
    logging.getLogger("anatovision").propagate = True
    with caplog.at_level(logging.DEBUG):
        iid = upload_roster(prof, csv_bytes(GOOD)).json()["import_id"]
        done = prof.post("/api/admin/students/import/confirm", json={"import_id": iid})
        pw = passwords_of(done)
        prof.post(f"/api/admin/students/ann.lee/reset-password")
    secrets_ = list(pw.values())
    assert len(secrets_) == 3
    blobs = b"".join(f.read_bytes() for f in Path(appstate.DB_PATH).parent.glob("*") if f.is_file() and f.suffix in ("", ".db", ".db-wal", ".db-shm", ".jsonl") or f.name.endswith(("-wal", "-shm")))
    for secret in secrets_:
        assert secret.encode() not in blobs                                                           # not in app_state.db, the WAL, the sessions or the logs on disk
        assert secret not in caplog.text and secret not in json.dumps(auth.load_users())
    from src import usage
    assert all(secret not in json.dumps(usage.read_log()) for secret in secrets_)
    with appstate.read() as con:
        stored = json.dumps([dict(r) for r in con.execute("SELECT * FROM roster_imports")])
    assert stored == "[]"                                                                              # the uploaded list is used up too


def login_as(username, password):
    c = TestClient(create_app(warm_runtime=False))
    c.__enter__()
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    return c, r


def new_student(prof, name="ann.lee"):
    iid = upload_roster(prof, csv_bytes([(name, "Ann", "L09-the-hand")])).json()["import_id"]
    return passwords_of(prof.post("/api/admin/students/import/confirm", json={"import_id": iid}))[name]


def test_while_a_password_change_is_required_every_other_call_is_403(world, prof):
    temp = new_student(prof)
    c, r = login_as("ann.lee", temp)
    try:
        assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True
        me = c.get("/api/auth/me")
        assert me.status_code == 200 and me.json()["user"]["must_change_password"] is True
        for method, url in (("get", "/api/scope"), ("post", "/api/chats"), ("get", "/api/chats"), ("get", "/api/ask/status/x"), ("get", "/api/quiz/latest"), ("get", "/api/guides")):
            resp = getattr(c, method)(url)
            assert resp.status_code == 403 and resp.json()["error"] == "password_change_required" and resp.json()["message"] and resp.json()["request_id"], (method, url)
        assert c.get("/api/health").status_code == 200 and c.get("/api/meta").status_code == 200       # public calls need no sign-in at all
        assert c.post("/api/auth/logout").status_code == 200
    finally:
        c.__exit__(None, None, None)


def test_change_password_checks_rules_clears_the_flag_and_ends_the_other_sessions(world, prof):
    temp = new_student(prof)
    a, _ = login_as("ann.lee", temp)
    b, _ = login_as("ann.lee", temp)
    try:
        assert a.post("/api/auth/change-password", json={"current_password": "wrong-wrong-wrong", "new_password": "a-fresh-password"}).status_code == 422
        assert a.post("/api/auth/change-password", json={"current_password": temp, "new_password": "short"}).status_code == 422
        assert a.post("/api/auth/change-password", json={"current_password": temp, "new_password": temp}).status_code == 422
        assert a.post("/api/auth/change-password", json={"current_password": temp, "new_password": "ann.lee"}).status_code == 422
        r = a.post("/api/auth/change-password", json={"current_password": temp, "new_password": "a-fresh-password"})
        assert r.status_code == 200 and r.json() == {"ok": True}
        assert a.get("/api/auth/me").json()["user"]["must_change_password"] is False
        assert a.get("/api/scope").status_code == 200                                                  # unlocked
        assert b.get("/api/auth/me").status_code == 401                                                # the other session was ended
        assert auth.authenticate("ann.lee", temp) is None and auth.authenticate("ann.lee", "a-fresh-password")
        assert "must_change_password" not in auth.load_users()["ann.lee"] or auth.load_users()["ann.lee"]["must_change_password"] is False
    finally:
        a.__exit__(None, None, None)
        b.__exit__(None, None, None)


def test_a_wrong_current_password_counts_towards_the_lockout(world, prof):
    temp = new_student(prof)
    c, _ = login_as("ann.lee", temp)
    try:
        for _ in range(4):
            assert c.post("/api/auth/change-password", json={"current_password": "wrong-wrong-wrong", "new_password": "a-fresh-password"}).status_code == 422
        codes = [c.post("/api/auth/change-password", json={"current_password": "wrong-wrong-wrong", "new_password": "a-fresh-password"}).status_code for _ in range(2)]
        assert 429 in codes
    finally:
        c.__exit__(None, None, None)


def test_an_ordinary_user_can_change_their_own_password_too(world, stud):
    assert stud.post("/api/auth/change-password", json={"current_password": PW, "new_password": "another-long-password"}).status_code == 200
    assert auth.authenticate("stud", "another-long-password")


def test_reset_password_gives_a_one_time_password_and_forces_a_change(world, prof):
    stud, _ = login_as("stud", PW)                                                                   # the student has a session of their own
    assert stud.get("/api/auth/me").status_code == 200
    r = prof.post("/api/admin/students/stud/reset-password")
    assert r.status_code == 200 and set(r.json()) == {"username", "temporary_password"} and r.json()["username"] == "stud"
    temp = r.json()["temporary_password"]
    assert len(temp) >= 10 and temp != PW
    assert stud.get("/api/auth/me").status_code == 401                                                # their sessions are over
    assert auth.authenticate("stud", PW) is None
    c, login_r = login_as("stud", temp)
    try:
        assert login_r.status_code == 200 and login_r.json()["user"]["must_change_password"] is True
        assert c.get("/api/scope").status_code == 403
    finally:
        c.__exit__(None, None, None)
    assert prof.post("/api/admin/students/stud/reset-password").json()["temporary_password"] != temp   # every reset is a new password


def test_reset_password_is_for_students_and_for_instructors_only(world, prof):
    assert prof.post("/api/admin/students/nobody/reset-password").status_code == 404
    assert prof.post("/api/admin/students/prof/reset-password").status_code == 404                    # a professor's account is not reset this way
    stud, _ = login_as("stud", PW)
    assert stud.post("/api/admin/students/other/reset-password").status_code == 403
    assert stud.post("/api/admin/students/import/confirm", json={"import_id": "x"}).status_code == 403
    assert stud.post("/api/admin/students/import", files={"file": ("c.csv", csv_bytes(GOOD), "text/csv")}).status_code == 403


def test_the_auth_adapter_is_the_only_door_the_api_uses(world, monkeypatch):
    assert isinstance(auth.backend, auth.LocalAuth) and isinstance(auth.backend, auth.AuthBackend)
    for method, n_args in (("authenticate", 2), ("get_user", 1), ("change_password", 3), ("set_password_forced", 2), ("reset_password", 1), ("create_students", 1)):
        assert callable(getattr(auth.AuthBackend, method))
        with pytest.raises(NotImplementedError):
            getattr(auth.AuthBackend(), method)(*([None] * n_args))
    calls = []

    class Spy(auth.LocalAuth):
        def authenticate(self, username, password, now=None):
            calls.append(("authenticate", username))
            return super().authenticate(username, password, now)

        def get_user(self, username):
            calls.append(("get_user", username))
            return super().get_user(username)
    monkeypatch.setattr(auth, "backend", Spy())
    c = TestClient(create_app(warm_runtime=False))
    with c:
        assert c.post("/api/auth/login", json={"username": "stud", "password": PW}).status_code == 200
        assert c.get("/api/auth/me").status_code == 200
    assert ("authenticate", "stud") in calls and ("get_user", "stud") in calls


def test_the_forced_change_flag_is_a_real_column_and_survives_a_cache_reload(world, prof):
    temp = new_student(prof)
    with appstate.read() as con:
        assert con.execute("SELECT must_change_password FROM users WHERE username = 'ann.lee'").fetchone()["must_change_password"] == 1
    assert auth.get_user("ann.lee")["must_change_password"] is True


# ---- Step 6A item 0c: Edit, Rollback, Archive and Restore follow the same window rule as Publish ------------------------------------------
def test_edit_rollback_archive_and_restore_are_409_outside_the_window_until_override(api, monkeypatch):
    doc = upload_zebra(api)
    publish_via_api(api, doc, {"access": "all", "override": True})
    monkeypatch.setenv("PUBLISH_WINDOW", "18:00-07:00")
    monkeypatch.setattr(publish_window, "_now", lambda: at(12))
    edit = {"edits": [{"index": 0, "text": "A zebra has stripes."}], "note": "x"}
    calls = [("put", f"/api/admin/notes/{doc}/sections", edit), ("post", f"/api/admin/notes/{doc}/rollback", {"version": 1}),
             ("post", f"/api/admin/notes/{doc}/archive", None), ("post", f"/api/admin/notes/{doc}/restore", None)]
    for method, url, body in calls:
        r = getattr(api, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 409 and r.json()["error"] == "publish_window" and r.json()["request_id"], url
        if body is not None:
            r = getattr(api, method)(url, json={**body, "override": False})
            assert r.status_code == 409, url
    # with the override each one gets past the window (body field where there is a body, query string otherwise)
    assert api.put(f"/api/admin/notes/{doc}/sections", json={**edit, "override": True}).status_code != 409
    assert api.post(f"/api/admin/notes/{doc}/rollback", json={"version": 1, "override": True}).status_code != 409
    assert api.post(f"/api/admin/notes/{doc}/archive?override=true").status_code == 200
    assert api.post(f"/api/admin/notes/{doc}/restore").status_code == 409
    assert api.post(f"/api/admin/notes/{doc}/restore?override=true").status_code == 200


def test_edit_rollback_archive_and_restore_just_work_inside_the_window(api, monkeypatch):
    doc = upload_zebra(api)
    publish_via_api(api, doc, {"access": "all", "override": True})
    monkeypatch.setenv("PUBLISH_WINDOW", "18:00-07:00")
    monkeypatch.setattr(publish_window, "_now", lambda: at(23))
    assert api.post(f"/api/admin/notes/{doc}/archive").status_code == 200
    assert api.post(f"/api/admin/notes/{doc}/restore").status_code == 200
    monkeypatch.setattr(publish_window, "_now", lambda: at(12))
    monkeypatch.setenv("PUBLISH_WINDOW", "")
    assert api.post(f"/api/admin/notes/{doc}/archive").status_code == 200              # no window set: always allowed


# ---- the forced first-login change: no current password, and only for an account that is waiting for it ----------------------------------------------------------

def test_forced_first_login_change_needs_only_the_new_password_and_rotates_the_session(world, prof):
    temp = new_student(prof)
    a, r = login_as("ann.lee", temp)
    old_cookie = a.cookies.get("av_session") or next(iter(a.cookies.values()))
    try:
        assert r.json()["user"]["must_change_password"] is True
        assert a.get("/api/scope").status_code == 403                                                  # locked until the change
        r = a.post("/api/auth/change-password", json={"new_password": "a-fresh-password"})
        assert r.status_code == 200 and r.json() == {"ok": True}
        assert "set-cookie" in {k.lower() for k in r.headers}                                          # a new session cookie came with the answer
        new_cookie = next(iter(a.cookies.values()))
        assert new_cookie != old_cookie
        assert a.get("/api/auth/me").json()["user"]["must_change_password"] is False
        assert a.get("/api/scope").status_code == 200                                                  # unlocked on the NEW session
        stale = TestClient(create_app(warm_runtime=False), cookies={next(iter(a.cookies.keys())): old_cookie})
        assert stale.get("/api/auth/me").status_code == 401                                            # the old token is dead
        assert auth.authenticate("ann.lee", temp) is None and auth.authenticate("ann.lee", "a-fresh-password")
        assert not auth.load_users()["ann.lee"].get("must_change_password")
    finally:
        a.__exit__(None, None, None)


def test_forced_change_ends_every_other_session_of_the_account(world, prof):
    temp = new_student(prof)
    a, _ = login_as("ann.lee", temp)
    b, _ = login_as("ann.lee", temp)
    try:
        assert a.post("/api/auth/change-password", json={"new_password": "a-fresh-password"}).status_code == 200
        assert b.get("/api/auth/me").status_code == 401
    finally:
        a.__exit__(None, None, None)
        b.__exit__(None, None, None)


def test_a_voluntary_change_without_the_current_password_is_refused(world, stud):
    r = stud.post("/api/auth/change-password", json={"new_password": "another-long-password"})
    assert r.status_code == 422 and "current password" in r.json()["error"].lower()
    assert r.status_code == stud.post("/api/auth/change-password", json={"current_password": "", "new_password": "another-long-password"}).status_code
    assert auth.authenticate("stud", PW) and auth.authenticate("stud", "another-long-password") is None        # nothing changed
    assert stud.post("/api/auth/change-password", json={"current_password": PW, "new_password": "another-long-password"}).status_code == 200   # with it, it works as before


def test_the_shortcut_is_only_for_a_session_whose_account_has_the_flag(world, prof):
    temp = new_student(prof)
    a, _ = login_as("ann.lee", temp)
    try:
        assert a.post("/api/auth/change-password", json={"new_password": "a-fresh-password"}).status_code == 200      # the flag is now cleared
        assert a.post("/api/auth/change-password", json={"new_password": "second-fresh-password"}).status_code == 422  # the same session cannot use the shortcut again
        assert auth.authenticate("ann.lee", "a-fresh-password") and auth.authenticate("ann.lee", "second-fresh-password") is None
    finally:
        a.__exit__(None, None, None)


def test_the_shortcut_is_refused_when_the_flag_was_cleared_while_the_session_was_open(world, prof):
    temp = new_student(prof)
    a, _ = login_as("ann.lee", temp)
    try:
        with appstate.txn() as con:
            rec = appstate.user_get(con, "ann.lee")
            rec.pop("must_change_password")
            appstate.user_put(con, "ann.lee", rec)
        assert a.post("/api/auth/change-password", json={"new_password": "a-fresh-password"}).status_code == 422
        assert auth.authenticate("ann.lee", temp)                                                      # unchanged
    finally:
        a.__exit__(None, None, None)


def test_the_forced_change_keeps_the_rules_and_the_lockout(world, prof):
    temp = new_student(prof)
    a, _ = login_as("ann.lee", temp)
    try:
        for bad in ("short", temp, "ann.lee", "Ann.Lee"):
            assert a.post("/api/auth/change-password", json={"new_password": bad}).status_code == 422, bad
        assert auth.load_users()["ann.lee"]["must_change_password"] is True and auth.authenticate("ann.lee", temp)      # nothing changed, still forced
        for _ in range(auth.MAX_FAILS):
            auth.record_fail("user:ann.lee", time.time())
        assert a.post("/api/auth/change-password", json={"new_password": "a-fresh-password"}).status_code == 429       # the per-account lockout applies
        assert auth.load_users()["ann.lee"]["must_change_password"] is True
    finally:
        a.__exit__(None, None, None)


def test_the_forced_change_function_refuses_an_account_without_the_flag(world, stud):
    with pytest.raises(auth.ForcedChangeNotAllowed):
        auth.set_password_forced("stud", "a-fresh-password")
    with pytest.raises(auth.ForcedChangeNotAllowed):
        auth.set_password_forced("nobody-here", "a-fresh-password")


def test_readable_temporary_passwords_use_an_unambiguous_alphabet(monkeypatch):
    monkeypatch.setenv("TEMP_PASSWORD_STYLE", "readable")
    seen = set()
    for _ in range(300):
        p = auth.new_temporary_password()
        assert re.fullmatch(r"[a-km-np-z2-9]{5}-[a-km-np-z2-9]{5}", p), p                  # no l, o, 0, 1 and no _
        assert len(p) == 11 and len(p) >= auth.MIN_PASSWORD
        seen.add(p)
    assert len(seen) == 300
    for ch in "lLoO01I_":
        assert all(ch not in p for p in seen), ch
    monkeypatch.delenv("TEMP_PASSWORD_STYLE")
    assert re.fullmatch(r"[A-Za-z0-9_-]{12}", auth.new_temporary_password())               # the default is unchanged


def test_a_reset_with_the_readable_style_still_forces_a_change(world, prof, monkeypatch):
    new_student(prof)
    monkeypatch.setenv("TEMP_PASSWORD_STYLE", "readable")
    temp = auth.reset_password("ann.lee")
    assert re.fullmatch(r"[a-km-np-z2-9]{5}-[a-km-np-z2-9]{5}", temp)
    assert auth.authenticate("ann.lee", temp)["must_change_password"] is True
