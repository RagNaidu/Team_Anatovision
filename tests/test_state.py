"""Step 5A: the application state database (src/appstate.py): no lost updates, one transaction per decision, the users cache, the explicit migration,
retention and the pseudonymised export. No network, no real data."""
import json
import os
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src import appstate, auth, maintenance, usage, verified
from src.modes import qa
from tests.state_fakes import seed_fixes, seed_flags

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scripts.migrate_to_sqlite as MIG                                             # noqa: E402

LEC = "Lecture 99 - Test"


def flag(n, key=None, status="open", type_="note_line_under_review", quote=None):
    return {"ts": "2026-11-01T10:00:00+00:00", "key": key or f"k{n}", "status": status, "type": type_, "question": "q", "lecture": LEC,
            "breadcrumb": f"{LEC} > S{n}", "notes_quote": quote or f"quote number {n}", "standard_statement": "x", "severity": "high"}


def run_threads(fns):
    errors = []

    def wrap(fn):
        try:
            fn()
        except BaseException as exc:                                 # noqa: BLE001
            errors.append(exc)
    ts = [threading.Thread(target=wrap, args=(f,)) for f in fns]
    [t.start() for t in ts]
    [t.join(timeout=60) for t in ts]
    return errors


# ---- no lost rows ----------------------------------------------------------------------------------------------------------------
def test_concurrent_flag_appends_while_a_professor_resolves_lose_nothing():
    seed_flags([flag(n) for n in range(1, 6)])
    appenders = [lambda i=i: [qa.append_flag({"type": "answer_check", "question": f"q{i}-{j}"}, key=f"ac|{i}|{j}") for j in range(25)] for i in range(8)]

    def professor():
        for n in range(1, 6):
            verified.resolve(n, "reword", f"better wording {n}", "Dr. Inglis")
    errors = run_threads([*appenders, professor])
    assert errors == []
    flags = verified.read_flags()
    assert len(flags) == 5 + 8 * 25                                                        # every appended row is there
    assert len({f["key"] for f in flags}) == len(flags)
    assert [f["status"] for f in flags[:5]] == ["resolved"] * 5 and len(verified.load_fixes()) == 5
    assert all(f["status"] == "open" for f in flags[5:])


def test_the_same_key_written_by_many_threads_is_stored_once():
    results = []
    errors = run_threads([lambda: results.append(qa.append_flag({"type": "student_report", "question": "q"}, key="same|key")) for _ in range(12)])
    assert errors == [] and results.count(True) == 1 and results.count(False) == 11
    assert len(verified.read_flags()) == 1


def test_append_flag_keeps_its_signature_and_return_value():
    assert qa.append_flag({"type": "t", "question": "q"}, key="a") is True
    assert qa.append_flag({"type": "t", "question": "q"}, key="a") is False
    f = verified.read_flags()[0]
    assert f["key"] == "a" and f["status"] == "open" and f["ts"]


def test_two_simultaneous_resolves_of_one_flag_make_one_fix():
    seed_flags([flag(1)])
    gate = threading.Barrier(2)
    results = []

    def resolve():
        gate.wait()
        try:
            results.append(("ok", verified.resolve(1, "reword", "new wording", "Dr. Inglis")))
        except ValueError as exc:
            results.append(("err", str(exc)))
    assert run_threads([resolve, resolve]) == []
    assert sorted(r[0] for r in results) == ["err", "ok"] and "already" in next(r[1] for r in results if r[0] == "err")
    assert len(verified.load_fixes()) == 1 and verified.read_flags()[0]["status"] == "resolved"


def test_two_simultaneous_decisions_on_different_flags_both_apply_with_distinct_ids():
    seed_flags([flag(1), flag(2)])
    gate = threading.Barrier(2)

    def go(n):
        gate.wait()
        verified.resolve(n, "confirm_error", f"fix {n}", "Dr. Inglis")
    assert run_threads([lambda: go(1), lambda: go(2)]) == []
    assert sorted(f["id"] for f in verified.load_fixes()) == ["vf-0001", "vf-0002"]


# ---- one transaction ---------------------------------------------------------------------------------------------------------------
def test_resolve_is_all_or_nothing(monkeypatch):
    seed_flags([flag(1), flag(2, quote="quote number 1")])                  # flag 2 quotes the same line as flag 1 on another breadcrumb
    real = appstate.flag_save
    calls = []

    def failing(con, n, entry):
        calls.append(n)
        raise RuntimeError("the disk failed in the middle")
    monkeypatch.setattr(appstate, "flag_save", failing)
    with pytest.raises(RuntimeError):
        verified.resolve(1, "reword", "better", "Dr. Inglis")
    monkeypatch.setattr(appstate, "flag_save", real)
    assert calls and verified.load_fixes() == []                              # the fix inserted before the failure was rolled back
    assert [f["status"] for f in verified.read_flags()] == ["open", "open"]
    assert verified.resolve(1, "reword", "better", "Dr. Inglis")              # and the same decision works afterwards


def test_unresolve_is_all_or_nothing(monkeypatch):
    seed_flags([flag(1)])
    verified.resolve(1, "reword", "better", "Dr. Inglis")
    real = appstate.flag_save
    monkeypatch.setattr(appstate, "flag_save", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        verified.unresolve("vf-0001")
    monkeypatch.setattr(appstate, "flag_save", real)
    assert [f["id"] for f in verified.load_fixes()] == ["vf-0001"] and verified.read_flags()[0]["status"] == "resolved"      # nothing half undone
    assert verified.unresolve("vf-0001") == 1
    assert verified.load_fixes() == [] and verified.read_flags()[0]["status"] == "open" and "verified_fix_id" not in verified.read_flags()[0]


def test_flag_numbers_are_stable_and_never_reused():
    seed_flags([flag(1), flag(2), flag(3)])
    assert [n for n, _ in verified.flags_numbered()] == [1, 2, 3]
    with appstate.txn() as con:
        con.execute("DELETE FROM flags WHERE id = 3")
    assert qa.append_flag({"type": "t"}, key="later") is True
    assert [n for n, _ in verified.flags_numbered()] == [1, 2, 4]


def test_the_cli_still_lists_resolves_and_unresolves(capsys):
    seed_flags([flag(1)])
    verified.main(["list"])
    assert "#1" in capsys.readouterr().out
    verified.main(["resolve", "1", "--decision", "reword", "--correction", "better", "--by", "Dr. Inglis"])
    assert "vf-0001" in capsys.readouterr().out
    verified.main(["unresolve", "vf-0001"])
    assert "reopened 1" in capsys.readouterr().out


def test_update_fixes_writes_only_the_changed_fixes():
    seed_fixes([{"id": "vf-0001", "lecture": LEC, "breadcrumb": "b", "decision": "reword", "notes_quote": "q", "correction": "c", "by": "x", "date": "d"},
                {"id": "vf-0002", "lecture": "Other", "breadcrumb": "b", "decision": "reword", "notes_quote": "q", "correction": "c", "by": "x", "date": "d"}])
    n = verified.update_fixes(lambda fixes: [f.update(needs_recheck=True) for f in fixes if f["lecture"] == LEC])
    assert n == 1 and verified.load_fixes()[0]["needs_recheck"] is True and "needs_recheck" not in verified.load_fixes()[1]


# ---- accounts and the users cache --------------------------------------------------------------------------------------------------
PW = "correct-horse-battery"


def test_get_user_reads_the_table_once_until_it_changes(monkeypatch):
    auth.save_users({"a": auth.new_record("A", "student", PW, ["L1"])})
    loads = []
    real = appstate.users_all
    monkeypatch.setattr(appstate, "users_all", lambda con: (loads.append(1), real(con))[1])
    for _ in range(50):
        assert auth.get_user("a")["allowed_lectures"] == ["L1"]
    assert len(loads) == 1


def other_worker(sql, args=()):
    """A change made by ANOTHER process: its own connection, bumping the change counter in the same transaction."""
    con = sqlite3.connect(appstate.DB_PATH, isolation_level=None)
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute(sql, args)
        con.execute("INSERT INTO versions (name, n) VALUES ('users', 1) ON CONFLICT(name) DO UPDATE SET n = n + 1")
        con.execute("COMMIT")
    finally:
        con.close()


def test_a_grant_or_removal_by_another_worker_is_seen_on_the_next_request():
    auth.save_users({"a": auth.new_record("A", "student", PW, ["L1"])})
    assert auth.get_user("a")["allowed_lectures"] == ["L1"]
    other_worker("UPDATE users SET allowed_lectures = ? WHERE username = 'a'", (json.dumps(["L1", "L2"]),))
    assert auth.get_user("a")["allowed_lectures"] == ["L1", "L2"]
    other_worker("DELETE FROM users WHERE username = 'a'")
    assert auth.get_user("a") is None


def test_a_password_change_is_seen_on_the_next_login_and_a_grant_on_the_next_request():
    auth.save_users({"a": auth.new_record("A", "student", PW, [])})
    assert auth.authenticate("a", PW)
    assert auth.get_user("a")["allowed_lectures"] == []
    auth.set_password("a", "a-brand-new-password")
    assert auth.authenticate("a", PW) is None and auth.authenticate("a", "a-brand-new-password")
    auth.set_allowed_lectures("a", ["L9"])
    assert auth.get_user("a")["allowed_lectures"] == ["L9"]
    auth._fails.clear()


def test_the_professors_changes_reach_the_cache_through_the_api_functions():
    auth.add_student("s1", "S One", PW)
    assert auth.get_user("s1")["allowed_lectures"] == []
    auth.set_allowed_lectures("s1", ["A", "B"])
    assert auth.get_user("s1")["allowed_lectures"] == ["A", "B"]
    with pytest.raises(ValueError):
        auth.add_student("s1", "again", PW)
    assert auth.update_users(lambda users: users["s1"].update(allowed_lectures=["C"])) == ["s1"]
    assert auth.get_user("s1")["allowed_lectures"] == ["C"]


def test_concurrent_grants_to_different_students_are_both_kept():
    auth.save_users({f"s{i}": auth.new_record(f"S{i}", "student", PW, []) for i in range(6)})
    errors = run_threads([lambda i=i: auth.set_allowed_lectures(f"s{i}", [f"L{i}"]) for i in range(6)])
    assert errors == [] and [auth.get_user(f"s{i}")["allowed_lectures"] for i in range(6)] == [[f"L{i}"] for i in range(6)]


def test_concurrent_new_accounts_are_all_created_and_a_duplicate_only_once():
    results = []

    def add(name):
        try:
            auth.add_student(name, name, PW)
            results.append("ok")
        except ValueError:
            results.append("dup")
    errors = run_threads([lambda: add("same"), lambda: add("same"), lambda: add("same"), lambda: add("other")])
    assert errors == [] and results.count("ok") == 2 and results.count("dup") == 2
    assert sorted(auth.load_users()) == ["other", "same"]


def test_the_users_table_has_a_must_change_password_column_and_keeps_extra_fields():
    rec = auth.new_record("A", "student", PW, ["L1"])
    rec["must_change_password"] = True
    rec["note"] = "kept"
    auth.save_users({"a": rec})
    back = auth.load_users()["a"]
    assert back["must_change_password"] is True and back["note"] == "kept" and back["allowed_lectures"] == ["L1"]
    with appstate.read() as con:
        assert con.execute("SELECT must_change_password FROM users").fetchone()["must_change_password"] == 1


def test_seeding_is_one_transaction_and_only_when_there_are_no_accounts(monkeypatch):
    said = []
    results = []
    errors = run_threads([lambda: results.append(auth.ensure_seed(said.append)) for _ in range(5)])
    assert errors == [] and results.count(True) == 1 and sorted(auth.load_users()) == ["inglis", "student1", "student2"]


def test_the_state_database_is_opened_with_wal_and_the_other_pragmas():
    with appstate.read() as con:
        assert con.execute("PRAGMA journal_mode").fetchone()["journal_mode"].lower() == "wal"
        assert con.execute("PRAGMA synchronous").fetchone()["synchronous"] == 1
        assert con.execute("PRAGMA busy_timeout").fetchone()["timeout"] == 5000
        assert con.execute("PRAGMA foreign_keys").fetchone()["foreign_keys"] == 1


# ---- question log and settings -------------------------------------------------------------------------------------------------
def test_the_question_log_and_the_settings_keep_their_functions():
    usage.log_event({"mode": "qa", "kind": "chat_answer", "user": "s", "question": "q1", "status": "answered"})
    usage.log_event({"mode": "qa", "kind": "chat_answer", "user": "s", "question": "q2", "status": "answered"})
    log = usage.read_log()
    assert [e["question"] for e in log] == ["q1", "q2"] and all(e["ts"] for e in log)
    assert usage.read_log(since="2999-01-01") == []
    assert usage.load_settings() == {"spending_cap_usd": 2.0, "default_brief": True}
    assert usage.save_settings(spending_cap_usd=5)["spending_cap_usd"] == 5 and usage.load_settings()["default_brief"] is True
    with pytest.raises(ValueError):
        usage.save_settings(spending_cap_usd=-1)
    assert usage.load_settings()["spending_cap_usd"] == 5


def test_concurrent_log_writes_lose_no_row():
    errors = run_threads([lambda i=i: [usage.log_event({"mode": "qa", "kind": "chat_answer", "user": f"u{i}", "question": f"q{i}-{j}"}) for j in range(20)] for i in range(8)])
    assert errors == [] and len(usage.read_log()) == 160


# ---- the migration ---------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def legacy(tmp_path, monkeypatch):
    """A folder with the five OLD files, and an empty new database next to it."""
    d = tmp_path / "olddata"
    d.mkdir()
    flags = [flag(1), flag(2, status="resolved"), flag(3, type_="student_report"), {**flag(4), "key": "k1"}]           # #4 repeats the key of #1
    (d / "flags.jsonl").write_text("".join(json.dumps(f) + "\n" for f in flags))
    (d / "verified_fixes.jsonl").write_text(json.dumps({"id": "vf-0001", "lecture": LEC, "breadcrumb": "b", "decision": "reword", "notes_quote": "q",
                                                         "correction": "c", "by": "Dr. Inglis", "date": "2026-11-02"}) + "\n")
    users = {"drreal": auth.new_record("Dr. Real", "professor", PW), "s1": auth.new_record("S1", "student", PW, ["L1", "L2"])}
    (d / "users.json").write_text(json.dumps(users, indent=2))
    log = [{"ts": "2026-11-01T10:00:00+00:00", "mode": "qa", "kind": "chat_answer", "user": "s1", "question": "what?", "status": "answered"}]
    (d / "question_log.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log) + "this line is not json\n")
    (d / "settings.json").write_text(json.dumps({"spending_cap_usd": 3.5, "default_brief": False}))
    monkeypatch.setattr(appstate, "LEGACY_DIR", d)
    monkeypatch.setattr(appstate, "DB_PATH", tmp_path / "new" / "app_state.db")
    return d


def snapshot(d):
    return {p.name: p.read_bytes() for p in d.iterdir() if p.is_file()}


def test_a_dry_run_reports_matching_counts_and_writes_nothing(legacy):
    before = snapshot(legacy)
    r = MIG.migrate(legacy, dry_run=True)
    assert r["status"] == "dry_run" and r["backup"] is None
    rows = {t: (a, b, ok) for t, a, b, _sa, _sb, ok in r["rows"]}
    assert rows == {"flags": (4, 4, True), "verified_fixes": (1, 1, True), "users": (2, 2, True), "question_log": (1, 1, True), "settings": (2, 2, True)}
    assert any("not valid JSON" in n for n in r["notes"]) and any("flag #4" in n for n in r["notes"])
    assert not appstate.DB_PATH.exists() and not (legacy / "archive").exists() and snapshot(legacy) == before


def test_the_real_run_backs_up_verifies_marks_and_never_touches_the_originals(legacy):
    before = snapshot(legacy)
    r = MIG.migrate(legacy, today=__import__("datetime").date(2026, 11, 20))
    assert r["status"] == "migrated" and all(row[5] for row in r["rows"])
    assert all(row[3] == row[4] for row in r["rows"])                                        # a checksum per table, old equal to new
    assert Path(r["backup"]).name == "pre_sqlite_2026-11-20" and {p.name for p in Path(r["backup"]).iterdir()} == set(before)
    assert all((Path(r["backup"]) / name).read_bytes() == data for name, data in before.items())
    for name, data in before.items():
        assert (legacy / name).read_bytes() == data                                          # the originals are exactly as they were
    assert appstate.migrated()
    with appstate.read() as con:
        note = con.execute("SELECT note FROM schema_version WHERE note LIKE 'migrated_from_json%'").fetchone()["note"]
    assert "flags=4" in note and "users=2" in note
    assert [n for n, _ in verified.flags_numbered()] == [1, 2, 3, 4]                         # flag #n keeps its number
    assert auth.load_users()["s1"]["allowed_lectures"] == ["L1", "L2"] and usage.load_settings()["spending_cap_usd"] == 3.5
    assert auth.authenticate("s1", PW)["role"] == "student"                                  # the migrated password hashes still work
    assert verified.load_fixes()[0]["id"] == "vf-0001" and verified.resolve(1, "reword", "later wording", "Dr. Inglis")      # the app works on migrated rows


def test_a_second_run_changes_nothing(legacy):
    MIG.migrate(legacy)
    usage.log_event({"mode": "qa", "kind": "chat_answer", "user": "s1", "question": "asked after the migration"})
    with appstate.read() as con:
        before = [con.execute(f"SELECT count(*) AS c FROM {t}").fetchone()["c"] for t in MIG.TABLES]
    again = MIG.migrate(legacy)
    assert again["status"] == "already_migrated" and again["backup"] is None and all(r[5] for r in again["rows"])
    with appstate.read() as con:
        assert [con.execute(f"SELECT count(*) AS c FROM {t}").fetchone()["c"] for t in MIG.TABLES] == before
    assert len(list((legacy / "archive").iterdir())) == 1                                    # no second backup


def test_a_database_that_has_been_used_is_not_overwritten(legacy):
    auth.add_student("early", "Early", PW)                                                    # the app ran before the migration
    with pytest.raises(MIG.MigrationError, match="already holds rows"):
        MIG.migrate(legacy)
    assert "early" in auth.load_users() and not appstate.migrated()


def test_a_bad_flags_file_stops_everything_and_changes_nothing(legacy):
    (legacy / "flags.jsonl").write_text('{"ok": 1}\nnot json\n')
    before = snapshot(legacy)
    with pytest.raises(MIG.MigrationError, match="flags.jsonl line 2"):
        MIG.migrate(legacy)
    assert snapshot(legacy) == before and not (legacy / "archive").exists() and not appstate.migrated()


def test_the_command_line_prints_the_table_and_returns_zero(legacy, capsys):
    assert MIG.main(["--dry-run", "--data-dir", str(legacy)]) == 0
    out = capsys.readouterr().out
    assert "old rows" in out and "flags" in out and "dry_run" in out


def test_production_refuses_to_start_while_old_files_exist_and_the_marker_is_missing(legacy, monkeypatch):
    from app_api import startup
    for k, v in {"APP_ENV": "production", "LLM_PROVIDER": "bullsai", "QUIZ_LLM_PROVIDER": "", "API_COOKIE_SECURE": "1", "ANATOVISION_DEMO": "0",
                 "BULLSAI_API_KEY": "k", "BULLSAI_BASE_URL": "https://gateway.example.test/v1", "BULLSAI_ALLOWED_HOSTS": "gateway.example.test",
                 "TAVILY_API_KEY": "", "WEB_FALLBACK_TAVILY_OK": ""}.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(startup.ProductionConfigError) as exc:
        startup.check_production()
    msg = str(exc.value)
    assert "migrate_to_sqlite.py" in msg and "--dry-run" in msg and "never migrates" in msg
    MIG.migrate(legacy)
    startup.check_production()                                                                 # with the marker, production starts
    assert str(legacy) not in str(startup.problems())


def test_production_with_no_old_files_starts_without_a_marker(tmp_path, monkeypatch):
    from app_api import startup
    assert appstate.legacy_problem() is None                                                   # conftest's legacy folder is empty


def test_development_only_warns_and_the_app_never_migrates_by_itself(legacy, monkeypatch, caplog):
    from fastapi.testclient import TestClient
    from app_api import startup
    from app_api.main import create_app
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setattr(startup, "configure_logging", lambda: None)
    import logging
    logging.getLogger("anatovision").propagate = True
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(legacy.parent / "s.db"))
    with caplog.at_level("WARNING", logger="anatovision.startup"):
        with TestClient(create_app(warm_runtime=False)):
            pass
    assert any("legacy_state_not_migrated" in r.getMessage() for r in caplog.records)
    assert not appstate.migrated() and auth.load_users() == {}                                 # nothing was copied, and NO demo accounts were seeded over the old ones
    assert (legacy / "users.json").exists()


def test_the_old_users_file_is_never_read_by_the_app(legacy):
    assert auth.get_user("s1") is None and auth.authenticate("s1", PW) is None                 # only the database counts, until the operator migrates


# ---- retention ---------------------------------------------------------------------------------------------------------------------
def iso(days_ago):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds")


def test_the_question_log_is_pruned_by_age_and_zero_keeps_everything(monkeypatch):
    for days, q in ((200, "old"), (95, "older than 90"), (30, "recent"), (1, "today")):
        with appstate.txn() as con:
            appstate.log_insert(con, {"ts": iso(days), "kind": "chat_answer", "user": "s", "question": q, "mode": "qa"})
    monkeypatch.setenv("QUESTION_LOG_RETENTION_DAYS", "")
    assert maintenance.question_log_days() == 90
    assert usage.prune_log(maintenance.question_log_days()) == 2
    assert [e["question"] for e in usage.read_log()] == ["recent", "today"]
    monkeypatch.setenv("QUESTION_LOG_RETENTION_DAYS", "10")
    assert usage.prune_log(maintenance.question_log_days()) == 1
    monkeypatch.setenv("QUESTION_LOG_RETENTION_DAYS", "0")
    assert usage.prune_log(maintenance.question_log_days()) == 0 and len(usage.read_log()) == 1


def test_the_web_cache_is_pruned_by_file_age(tmp_path, monkeypatch):
    from src import web_fallback
    monkeypatch.setattr(web_fallback, "CACHE_DIR", tmp_path / "web")
    (tmp_path / "web").mkdir()
    old, new = tmp_path / "web" / "old.json", tmp_path / "web" / "new.json"
    old.write_text("{}")
    new.write_text("{}")
    os.utime(old, (time.time() - 40 * 86400,) * 2)
    monkeypatch.setenv("WEB_CACHE_DAYS", "")
    assert maintenance.web_cache_days() == 30 and maintenance.prune_web_cache() == 1
    assert not old.exists() and new.exists()


def test_the_timing_log_is_pruned_by_line_age(tmp_path):
    p = tmp_path / "timing.jsonl"
    now = time.time()
    p.write_text("".join(json.dumps(x) + "\n" for x in ({"ts": now - 40 * 86400, "question": "old"}, {"ts": now - 1, "question": "new"})))
    assert maintenance.prune_timing_log(30, path=p) == 1
    assert [json.loads(l)["question"] for l in p.read_text().splitlines()] == ["new"]
    p.write_text(json.dumps({"question": "legacy line without ts"}) + "\n")
    os.utime(p, (now - 40 * 86400,) * 2)                                                       # an old file of old-format lines goes entirely
    assert maintenance.prune_timing_log(30, path=p) == 1 and p.read_text() == ""


def test_run_cleanup_runs_every_step_and_one_failure_does_not_stop_the_rest(monkeypatch, tmp_path, caplog):
    from src import chat_store, web_fallback
    monkeypatch.setattr(web_fallback, "CACHE_DIR", tmp_path / "web")
    monkeypatch.setattr(chat_store.ChatStore, "purge", lambda self, days=None, now=None: (_ for _ in ()).throw(RuntimeError("x")))
    with appstate.txn() as con:
        appstate.log_insert(con, {"ts": iso(400), "kind": "chat_answer", "user": "s", "question": "ancient"})
    with caplog.at_level("WARNING", logger="anatovision.startup"):
        out = maintenance.run_cleanup()
    assert out["question_log"] == 1 and out["chats"] == 0 and set(out) == {"chats", "guide_sessions", "quizzes", "question_log", "web_cache_files", "timing_log_lines"}
    assert any("cleanup_failed" in r.getMessage() and "chats" in r.getMessage() for r in caplog.records)


def test_the_app_runs_the_cleanup_at_startup_and_schedules_it_every_24_hours(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app_api import main as M
    from app_api.main import create_app
    ran = []
    monkeypatch.setattr(maintenance, "run_cleanup", lambda now=None: ran.append(1) or {})
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "s.db"))
    with TestClient(create_app(warm_runtime=False)):
        assert ran == [1]
    assert M.DAILY_CLEANUP_SECONDS == 24 * 3600


def test_the_timing_log_lines_carry_a_timestamp():
    import inspect
    from app_api.routers import ask
    assert '"ts": time.time()' in inspect.getsource(ask.log_timing)


# ---- the pseudonymised export ----------------------------------------------------------------------------------------------------
def test_the_export_has_five_fields_and_no_username_anywhere(tmp_path, monkeypatch, capsys):
    import scripts.export_eval_log as EX
    for user, q in (("alice.smith", "what is the median nerve?"), ("bob", "left or right ulnar?"), ("alice.smith", "and the radial nerve?")):
        usage.log_event({"mode": "qa", "kind": "chat_answer", "user": user, "question": q, "status": "answered", "cost": 0.5, "lectures": ["Lecture 9"],
                         "web_urls": ["https://x.test"], "grade": "checked", "tokens": {"input": 5}})
    usage.log_event({"mode": "qa", "kind": "professor_preview", "user": "profx", "question": "preview question", "as_user": "alice.smith"})
    out = tmp_path / "eval.jsonl"
    monkeypatch.setenv("EVAL_EXPORT_SALT", "a-secret-salt-value")
    assert EX.main(["--out", str(out)]) == 0
    text = out.read_text()
    rows = [json.loads(l) for l in text.splitlines()]
    assert len(rows) == 3 and all(set(r) == {"user", "ts", "question", "mode", "grade"} for r in rows)
    for leak in ("alice", "bob", "profx", "smith", "0.5", "Lecture 9", "x.test", "tokens", "preview question"):
        assert leak not in text, leak
    assert rows[0]["user"] == rows[2]["user"] != rows[1]["user"] and len(rows[0]["user"]) == 16           # the same student groups, different students differ
    assert rows[0]["grade"] == "checked" and rows[0]["mode"] == "qa"
    assert "a-secret-salt-value" not in text and "a-secret-salt-value" not in capsys.readouterr().out
    assert oct(out.stat().st_mode & 0o777) == "0o600"


def test_the_pseudonym_depends_on_the_salt_and_the_salt_is_required(tmp_path, monkeypatch, capsys):
    import scripts.export_eval_log as EX
    assert EX.pseudonym("alice", "salt-number-one") != EX.pseudonym("alice", "salt-number-two")
    assert EX.pseudonym("alice", "salt-number-one") == EX.pseudonym("alice", "salt-number-one")
    monkeypatch.delenv("EVAL_EXPORT_SALT", raising=False)
    assert EX.main(["--out", str(tmp_path / "x.jsonl")]) == 2 and not (tmp_path / "x.jsonl").exists()
    assert "EVAL_EXPORT_SALT" in capsys.readouterr().err
    monkeypatch.setenv("EVAL_EXPORT_SALT", "short")
    assert EX.main(["--out", str(tmp_path / "x.jsonl")]) == 2


def test_the_guide_steps_are_exported_only_when_asked_for(tmp_path, monkeypatch):
    import scripts.export_eval_log as EX
    entries = [{"kind": "chat_answer", "user": "a", "question": "q1", "ts": "t", "mode": "qa"}, {"kind": "guide_step", "user": "a", "question": "g1", "ts": "t", "mode": "guide"}]
    assert len(EX.export("salt-salt-salt", entries)) == 1 and len(EX.export("salt-salt-salt", entries, include_guide=True)) == 2
