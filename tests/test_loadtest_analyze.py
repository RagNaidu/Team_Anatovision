"""scripts/loadtest/analyze.py (numbers from raw load-test files) and the rig's safety properties (nothing points at the repository's data/, production still refuses the
settings a local run has to skip)."""
import json
from pathlib import Path

import pytest

from scripts.loadtest import analyze as an
from scripts.loadtest import run as rig


def ask(t, ms, first="ok", final=None, grade="checked", kind="answer"):
    return {"t": t, "name": "ASK end-to-end", "ms": ms, "status": 0, "error": "", "extra": {"first": first, "final": final or first, "grade": grade, "kind": kind}}


def req(t, name, ms, status=200, error=""):
    return {"t": t, "name": name, "ms": ms, "status": status, "error": error}


def test_ask_stats_counts_busy_first_attempts_and_final_outcomes():
    reqs = [ask(1, 5000), ask(2, 7000), ask(3, 20000, first="busy", final="ok"), ask(4, 15000, first="busy", final="busy", grade=""), ask(5, 80000, first="http_0", grade=""),
            ask(6, 9000, grade="unverified"), req(5, "POST /api/ask", 80000, 0), req(6, "POST /api/ask", 60000)]
    s = an.ask_stats(reqs)
    assert s["asks"] == 6 and s["ok"] == 4 and s["first_attempt"]["busy"] == 2 and s["busy_first_pct"] == 33.33 and s["busy_final_pct"] == 16.67
    assert s["over_hard_deadline"] == 1 and s["e2e_over_75s"] == 1 and s["connection_or_timeout"] == 1 and s["server_errors"] == 0
    assert s["grades"] == {"checked": 3, "unverified": 1} and s["e2e_ms"]["max"] == 20000
    assert an.ask_stats(reqs, 0, 2)["asks"] == 2
    # a slow END-TO-END time that is a busy attempt + the retry wait + a second attempt is not a request over the cap
    retry = [ask(1, 80000, first="busy", final="ok"), req(1, "POST /api/ask", 30000, 503, "busy"), req(2, "POST /api/ask", 40000)]
    assert an.ask_stats(retry)["over_hard_deadline"] == 0 and an.ask_stats(retry)["e2e_over_75s"] == 1


def test_only_unexpected_5xx_are_counted():
    reqs = [req(1, "POST /api/ask", 100, 503, "busy"), req(2, "POST /api/ask", 100, 503, "quota"), req(3, "POST /api/ask", 100, 502, "x"), req(4, "GET /api/scope", 50, 500, "boom"), req(5, "GET /api/scope", 5)]
    f = an.five_xx(reqs)
    assert f["count"] == 2


def test_endpoint_percentiles_and_health():
    reqs = [req(i, "GET /api/scope", 10 + i) for i in range(100)] + [req(1, "POST /api/ask", 9000)]
    ep = an.endpoint_stats(reqs)
    assert ep["GET /api/scope"]["n"] == 100 and 100 < ep["GET /api/scope"]["p95"] < 110
    h = an.health_stats([{"t": i, "path": "/api/health", "ms": 2 + (i == 5) * 400, "status": 200} for i in range(100)] + [{"t": 1, "path": "/api/ready", "ms": 3, "status": "URLError"}])
    assert h["/api/health"]["max"] == 402 and h["/api/health"]["non_200"] == 0 and h["/api/ready"]["non_200"] == 1


def test_resource_growth_uses_the_medians_after_the_warm_up():
    rows = [{"t": t, "rss": 100e6 + (t * 1e4 if t < 300 else 0), "fds": 50 + (t % 60) // 20, "threads": 40} for t in range(0, 1800, 30)]
    r = an.resource_stats(rows)
    assert r["rss_growth_pct_after_5min"] == 0 and r["fd_growth"] == 0 and r["thread_growth"] == 0 and r["memory_metric"] == "rss"
    leaky = [{"t": t, "rss": 100e6 + t * 1e6, "fds": 50 + t // 30, "threads": 40} for t in range(0, 1800, 30)]
    assert an.resource_stats(leaky)["rss_growth_pct_after_5min"] > 15 and an.resource_stats(leaky)["fd_growth"] > 0
    assert "note" in an.resource_stats(rows[:5])


def test_uss_is_preferred_when_the_run_recorded_it():
    rows = [{"t": t, "rss": 300e6 - (t % 90) * 1e6, "uss": 200e6, "fds": 50, "threads": 40} for t in range(0, 1800, 30)]   # RSS jumps around (compressed pages), the footprint is flat
    r = an.resource_stats(rows)
    assert r["memory_metric"] == "uss" and r["rss_growth_pct_after_5min"] == 0


def test_gateway_calls_per_ask_and_per_hour():
    fake = {"calls": {"answer": 120, "grader": 130, "rerank": 100, "helper": 100, "rewrite": 20}, "peak_inflight": 8, "peak_inflight_per_key": {"k": 8}, "cap_hits": 3}
    reqs = [req(i, "POST /api/ask", 1000) for i in range(100)]
    g = an.gateway_calls(fake, reqs, 1800)
    assert g["calls_per_ask"] == 4.7 and g["asks_per_hour_observed"] == 200 and g["calls_per_hour_observed"] == 940 and g["per_kind_per_ask"]["answer"] == 1.2


def test_windows_group_asks_by_30_seconds():
    w = an.windows([ask(5, 1000), ask(10, 2000), ask(40, 3000, first="busy", final="busy", grade="")])
    assert [x["t"] for x in w] == [0, 30] and w[0]["asks"] == 2 and w[1]["busy"] == 1


def test_log_counts_find_locked_databases_and_tracebacks(tmp_path):
    (tmp_path / "app.log").write_text("x\nsqlite3.OperationalError: database is locked\nTraceback (most recent call last):\n")
    assert an.log_counts(tmp_path) == {"database_is_locked": 1, "tracebacks": 1}


def test_summarize_reads_a_folder(tmp_path):
    (tmp_path / "requests_student.jsonl").write_text("\n".join(json.dumps(r) for r in [ask(1, 5000), req(1, "POST /api/ask", 5000), req(2, "GET /api/scope", 20)]) + "\n")
    (tmp_path / "health.jsonl").write_text(json.dumps({"t": 1, "path": "/api/health", "ms": 3, "status": 200}) + "\n")
    s = an.summarize(tmp_path, "A")
    assert s["headline"]["asks"] == 1 and s["headline"]["health_p99_ms"] == 3 and s["headline"]["unexpected_5xx"] == 0


# ---- the rig -------------------------------------------------------------------------------------------------------------------------------
def test_every_profile_has_a_known_scenario_shape():
    assert set(rig.PROFILES) >= {"smoke", "A", "B", "C", "D", "E1", "E2", "E3", "E4", "E5", "F", "cache"}
    import re
    text = (rig.ROOT / "scripts" / "loadtest" / "locustfile.py").read_text()          # not imported: Locust monkey-patches gevent into the importing process
    shapes = set(re.findall(r'^    "([A-Za-z0-9]+)": \[', text, re.M))
    for name, spec in rig.PROFILES.items():
        assert spec["scenario"] in shapes, name


def test_the_rig_points_nothing_at_the_repository_data_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(rig, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(rig, "BASE", tmp_path / "base")
    s = rig.Session("t", "smoke", 1, {}, {})
    env = s.app_env()
    root = str(rig.ROOT)
    for k, v in env.items():
        if k.startswith("ANATOVISION_") or k == "LOADTEST_DIR":
            assert not str(v).startswith(root), (k, v)
    assert env["APP_ENV"] == "development" and env["ANSWER_CACHE"] == "off" and env["WEB_FALLBACK"] == "off" and "127.0.0.1" in env["BULLSAI_BASE_URL"]
    assert env["BULLSAI_API_KEY"] == "loadtest-fake-key"                      # a made-up key: the real .env is never read by the rig


def test_the_app_entry_refuses_a_data_folder_inside_the_repository(monkeypatch):
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "-c", "import scripts.loadtest.app_entry"], cwd=rig.ROOT, env={**__import__("os").environ, "LOADTEST_DIR": str(rig.ROOT / "data")}, capture_output=True, text=True)
    assert r.returncode != 0 and "outside the repository" in r.stderr


def test_production_still_refuses_exactly_what_a_local_run_has_to_skip(monkeypatch, tmp_path):
    """The rig runs APP_ENV=development because the fake gateway is plain http on 127.0.0.1 and the load test client does not use https. These are the ONLY production checks
    that the rig's settings would trip: with them fixed, production starts; with them as the rig has them, production refuses."""
    from app_api import startup
    monkeypatch.setattr(rig, "RESULTS", tmp_path / "r")
    env = rig.Session("t", "smoke", 1, {}, {}).app_env()
    for k, v in env.items():
        if k.startswith(("BULLSAI_", "GRADER_", "LLM_", "ANATOVISION_DEMO", "GATEWAY_")):
            monkeypatch.setenv(k, v)
    for k in ("API_COOKIE_SECURE", "QUIZ_LLM_PROVIDER", "TAVILY_API_KEY", "GRADER_ON_ERROR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BULLSAI_ALLOWED_HOSTS", "gateway.example.edu")          # as production sets it; the rig's URL (127.0.0.1, http) is not on it
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(startup, "legacy_problem", lambda: None)
    monkeypatch.setattr(startup, "demo_accounts", lambda: [])
    found = startup.problems()
    assert any("API_COOKIE_SECURE" in p for p in found) and any("must use https" in p for p in found) and any("is not in BULLSAI_ALLOWED_HOSTS" in p for p in found)
    assert all(any(n in p for n in ("API_COOKIE_SECURE", "BULLSAI_ALLOWED_HOSTS", "BULLSAI_BASE_URL")) for p in found), found       # nothing else is skipped
    with pytest.raises(startup.ProductionConfigError):
        startup.check_production()
    monkeypatch.setenv("API_COOKIE_SECURE", "1")
    monkeypatch.setenv("BULLSAI_BASE_URL", "https://gateway.example.edu/v1")
    assert startup.problems() == []                                              # with those three fixed the same settings are production-safe


def test_error_answers_and_answers_without_a_grade_are_counted():
    reqs = [ask(1, 5000), ask(2, 4000, kind="error", grade=""), ask(3, 100, kind="refused", grade="off"), ask(4, 6000, kind="answer", grade="off"), ask(5, 7000, grade="unverified")]
    s = an.ask_stats(reqs)
    assert s["error_answers"] == 1 and s["answers_without_grade"] == 1 and s["kinds"]["refused"] == 1


def _summary(scenario, **over):
    base = {"scenario": scenario, "asks": {"busy_first_pct": 0.0, "busy_final_pct": 0.0, "e2e_ms": {"p95": 20000}, "over_hard_deadline": 0, "answers_without_grade": 0, "error_answers": 0, "asks": 300,
                                           "final": {"ok": 300}, "connection_or_timeout": 0}, "five_xx_unexpected": {"count": 0}, "logs": {"database_is_locked": 0},
            "health": {"/api/health": {"p99": 9}}, "non_ask_worst_p95_ms": {"ms": 70}, "resources": {"memory_metric": "uss", "rss_growth_pct_after_5min": 4.0, "fd_growth": 0, "thread_growth": 0}, "integrity": {"app_state.db": "ok", "ask_progress_not_done": 0},
            "windows_30s": [{"t": 420, "asks": 5, "busy": 0, "errors": 0, "p95_ms": 20000}]}
    for k, v in over.items():
        base[k].update(v) if isinstance(v, dict) else base.__setitem__(k, v)
    return base


def test_the_report_applies_the_documented_limits():
    from scripts.loadtest import report
    ok = report.rows_for(_summary("A"))
    assert all(r["pass"] for r in ok)
    bad = {r["check"]: r for r in report.rows_for(_summary("A", asks={"busy_first_pct": 3.0, "e2e_ms": {"p95": 50000}}, resources={"rss_growth_pct_after_5min": 20.0, "fd_growth": 30}))}
    assert not bad["busy 503 on the first attempt, % of asks"]["pass"] and not bad["ask end-to-end p95 ms"]["pass"]
    assert not bad["memory growth after the first 5 min, % (physical footprint)"]["pass"] and not bad["open file descriptors growth (median of the last third minus the first third)"]["pass"]
    burst = report.rows_for(_summary("B"))
    assert all(r["pass"] for r in burst)
    assert not all(r["pass"] for r in report.rows_for(_summary("B", asks={"busy_first_pct": 12.0})))
    stress = report.rows_for(_summary("C"))
    assert all(r["pass"] for r in stress)
    assert not all(r["pass"] for r in report.rows_for(_summary("C", asks={"connection_or_timeout": 2})))


def test_the_manifest_tool_sees_a_changed_file(tmp_path):
    from scripts.loadtest import manifest
    (tmp_path / "a.txt").write_text("one")
    before = manifest.manifest(tmp_path)
    (tmp_path / "a.txt").write_text("two")
    assert manifest.manifest(tmp_path) != before and len(before) == 1


def test_the_test_session_never_opens_the_live_search_index():
    """conftest copies the live index for the session: Chroma writes to its sqlite file even when only reading (the Step 7 manifest caught it)."""
    from src.retrieval import index, search
    real = rig.ROOT / "data"
    if (real / "index" / "chunks.jsonl").exists():
        for p in (index.INDEX_DIR, index.CHUNKS_PATH, index.CHROMA_DIR, search.CHUNKS_PATH, search.CHROMA_DIR):
            assert real not in p.resolve().parents and p.resolve() != real, p
