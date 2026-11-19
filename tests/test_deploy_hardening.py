"""Step 2 of the deployment hardening: provider lock, production settings, docs hiding, health, startup hygiene, request log, proxy.
No test reaches the BullsAI gateway or the network. Settings are set explicitly (an empty value counts as unset and load_dotenv never overrides it)."""
import json
import logging
import time

import pytest
from fastapi.testclient import TestClient

from app_api import config, startup
from app_api.main import create_app
from src import auth, llm

GOOD = {"APP_ENV": "production", "LLM_PROVIDER": "bullsai", "QUIZ_LLM_PROVIDER": "", "API_COOKIE_SECURE": "1", "ANATOVISION_DEMO": "0",
        "BULLSAI_API_KEY": "test-key-not-real", "BULLSAI_BASE_URL": "https://gateway.example.test/v1", "BULLSAI_ALLOWED_HOSTS": "gateway.example.test", "TAVILY_API_KEY": "",
        "WEB_FALLBACK_TAVILY_OK": ""}


@pytest.fixture
def prod(monkeypatch, tmp_path):
    for k, v in GOOD.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setenv("BOOTSTRAP_PROFESSOR_USERNAME", "")
    monkeypatch.setenv("BOOTSTRAP_PROFESSOR_PASSWORD", "")
    return monkeypatch


# ---- 1. provider lock ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,value", [("LLM_PROVIDER", "anthropic"), ("QUIZ_LLM_PROVIDER", "anthropic"), ("QUIZ_LLM_PROVIDER", "openai")])
def test_production_refuses_a_provider_other_than_bullsai(prod, name, value):
    prod.setenv(name, value)
    with pytest.raises(startup.ProductionConfigError) as exc:
        create_app(warm_runtime=False)
    assert name in str(exc.value) and "bullsai" in str(exc.value)


def test_production_accepts_bullsai_and_unset_quiz_provider(prod):
    create_app(warm_runtime=False)
    prod.setenv("QUIZ_LLM_PROVIDER", "bullsai")
    create_app(warm_runtime=False)


def test_anthropic_paths_are_unreachable_in_production(prod):
    prod.setenv("LLM_PROVIDER", "anthropic")              # as if the startup check were bypassed
    prod.setenv("QUIZ_LLM_PROVIDER", "anthropic")
    assert llm.provider() == "bullsai"
    assert llm.default_model() != "claude-sonnet-5-5" and llm.rewrite_model() != "claude-haiku-4-5-20251001"
    client = llm.make_client()
    assert type(client).__module__.startswith("openai")

    class Rt:
        client, model = object(), "m"
    assert llm.quiz_backend(Rt())[3] == "BullsAI"


def test_development_still_reaches_the_anthropic_branches(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    assert llm.provider() == "anthropic"


# ---- 2. production settings ---------------------------------------------------------------------------------------------

def test_development_never_runs_the_production_checks(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_COOKIE_SECURE", "0")
    startup.check_production()


@pytest.mark.parametrize("name,value,words", [
    ("API_COOKIE_SECURE", "0", "API_COOKIE_SECURE"), ("API_COOKIE_SECURE", "", "API_COOKIE_SECURE"),
    ("ANATOVISION_DEMO", "1", "ANATOVISION_DEMO"), ("ANATOVISION_DEMO", "", "ANATOVISION_DEMO"),
    ("BULLSAI_API_KEY", "", "BULLSAI_API_KEY"), ("BULLSAI_BASE_URL", "", "BULLSAI_BASE_URL"),
    ("TAVILY_API_KEY", "tvly-secret-value", "TAVILY_API_KEY")])
def test_production_refuses_unsafe_settings(prod, name, value, words):
    prod.setenv(name, value)
    with pytest.raises(startup.ProductionConfigError) as exc:
        create_app(warm_runtime=False)
    assert words in str(exc.value)
    assert len(value) < 6 or value not in str(exc.value)        # a (secret) value is never echoed


def test_tavily_is_allowed_only_with_the_explicit_ok_flag(prod):
    prod.setenv("TAVILY_API_KEY", "tvly-x")
    prod.setenv("WEB_FALLBACK_TAVILY_OK", "1")
    create_app(warm_runtime=False)


def test_every_problem_is_listed_at_once(prod):
    prod.setenv("API_COOKIE_SECURE", "0")
    prod.setenv("ANATOVISION_DEMO", "1")
    prod.setenv("BULLSAI_API_KEY", "")
    msg = str(pytest.raises(startup.ProductionConfigError, create_app, warm_runtime=False).value)
    assert all(n in msg for n in ("API_COOKIE_SECURE", "ANATOVISION_DEMO", "BULLSAI_API_KEY"))


def test_effective_config_has_no_secret_and_gateway_only_as_host(prod):
    prod.setenv("BULLSAI_API_KEY", "super-secret-key-123")
    prod.setenv("BULLSAI_BASE_URL", "https://user:pw@gateway.example.test/v1?token=abc")
    prod.setenv("TAVILY_API_KEY", "tvly-secret")
    cfg = startup.effective_config()
    blob = json.dumps(cfg)
    for secret in ("super-secret-key-123", "tvly-secret", "pw@", "token=abc", "/v1"):
        assert secret not in blob
    assert cfg["bullsai_api_key"] == "set" and cfg["tavily_api_key"] == "set" and cfg["gateway_host"] == "gateway.example.test"


def test_the_config_is_logged_once_at_startup(prod):
    prod.setenv("BULLSAI_API_KEY", "super-secret-key-123")
    auth.save_users({"dringlis": auth.new_record("Dr", "professor", "a-long-enough-password")})
    app = create_app(warm_runtime=False)
    prod.setattr(startup, "configure_logging", lambda: None)

    class Spy:
        lines = []
        info = classmethod(lambda cls, msg: cls.lines.append(msg))
        warning = classmethod(lambda cls, msg: None)
    prod.setattr(startup, "log", Spy)
    with TestClient(app):
        pass
    lines = [m for m in Spy.lines if '"startup_config"' in m]
    assert len(lines) == 1 and "super-secret-key-123" not in lines[0]
    assert json.loads(lines[0])["app_env"] == "production"


# ---- 3. API docs hidden in production -----------------------------------------------------------------------------------

def test_docs_and_openapi_are_hidden_in_production(prod):
    client = TestClient(create_app(warm_runtime=False))
    for path in ("/api/docs", "/api/redoc", "/api/openapi.json"):
        assert client.get(path).status_code == 404


def test_docs_exist_in_development(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    client = TestClient(create_app(warm_runtime=False))
    assert client.get("/api/openapi.json").status_code == 200


# ---- 5. startup hygiene -------------------------------------------------------------------------------------------------

def test_production_without_accounts_fails_with_instructions_and_creates_nothing(prod, tmp_path, capsys):
    with pytest.raises(auth.SeedError) as exc:
        auth.ensure_seed()
    assert "BOOTSTRAP_PROFESSOR_USERNAME" in str(exc.value)
    assert not auth.has_users()
    assert capsys.readouterr().out == ""


def test_production_seeds_one_professor_from_env_and_prints_nothing(prod, tmp_path, capsys):
    prod.setenv("BOOTSTRAP_PROFESSOR_USERNAME", "dringlis")
    prod.setenv("BOOTSTRAP_PROFESSOR_PASSWORD", "a-long-enough-password")
    assert auth.ensure_seed() is True
    users = auth.load_users()
    assert list(users) == ["dringlis"] and users["dringlis"]["role"] == "professor"
    out = capsys.readouterr()
    assert "a-long-enough-password" not in out.out + out.err and out.out == ""
    assert auth.authenticate("dringlis", "a-long-enough-password")


def test_production_seed_rejects_a_weak_password_without_echoing_it(prod):
    prod.setenv("BOOTSTRAP_PROFESSOR_USERNAME", "dringlis")
    prod.setenv("BOOTSTRAP_PROFESSOR_PASSWORD", "short")
    with pytest.raises(auth.SeedError) as exc:
        auth.ensure_seed()
    assert "short" not in str(exc.value).replace("too short", "")


def test_production_never_creates_the_demo_accounts(prod, tmp_path):
    prod.setenv("BOOTSTRAP_PROFESSOR_USERNAME", "dringlis")
    prod.setenv("BOOTSTRAP_PROFESSOR_PASSWORD", "a-long-enough-password")
    auth.ensure_seed()
    assert not {"inglis", "student1", "student2"} & set(auth.load_users())


def test_development_seed_is_unchanged(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    said = []
    assert auth.ensure_seed(said.append) is True
    assert {"inglis", "student1", "student2"} == set(auth.load_users()) and said


def test_production_refuses_to_start_while_the_demo_accounts_exist(prod):
    auth.save_users({"inglis": auth.new_record("Dr. Inglis", "professor", "a-long-enough-password"),
                     "student2": auth.new_record("S2", "student", "a-long-enough-password"),
                     "drreal": auth.new_record("Real", "professor", "a-long-enough-password")})
    with pytest.raises(startup.ProductionConfigError) as exc:
        startup.check_production()
    msg = str(exc.value)
    assert "inglis" in msg and "student2" in msg and "student1" not in msg and "drreal" not in msg
    assert "remove-demo" in msg and "a-long-enough" not in msg


def test_production_starts_with_real_accounts_only(prod):
    auth.save_users({"drreal": auth.new_record("Real", "professor", "a-long-enough-password")})
    startup.check_production()


def test_remove_demo_deletes_only_the_demo_accounts(prod, capsys):
    users = {u: auth.new_record(u, "student", "a-long-enough-password") for u in auth.DEMO_USERNAMES}
    users["drreal"] = auth.new_record("Real", "professor", "a-long-enough-password")
    users["alice"] = auth.new_record("Alice", "student", "a-long-enough-password")
    auth.save_users(users)
    assert auth.main(["remove-demo"]) == 0
    assert set(auth.load_users()) == {"drreal", "alice"}
    assert "Removed" in capsys.readouterr().out
    assert auth.main(["remove-demo"]) == 0 and "No demo accounts" in capsys.readouterr().out


def test_remove_demo_will_not_leave_the_file_without_a_professor(prod, capsys):
    auth.save_users({"inglis": auth.new_record("Dr. Inglis", "professor", "a-long-enough-password"),
                     "alice": auth.new_record("Alice", "student", "a-long-enough-password")})
    assert auth.main(["remove-demo"]) == 1
    assert set(auth.load_users()) == {"inglis", "alice"} and "no professor" in capsys.readouterr().out


def test_create_professor_reads_the_password_from_an_env_var_and_never_prints_it(prod, capsys):
    prod.setenv("NEW_PW", "correct-horse-battery")
    assert auth.main(["create-professor", "drreal", "--password-env", "NEW_PW", "--name", "Dr Real"]) == 0
    out = capsys.readouterr().out
    assert "correct-horse" not in out and "drreal" in out
    rec = auth.load_users()["drreal"]
    assert rec["role"] == "professor" and auth.authenticate("drreal", "correct-horse-battery")["role"] == "professor"
    assert auth.main(["create-professor", "drreal", "--password-env", "NEW_PW"]) == 1           # no silent overwrite
    prod.setenv("NEW_PW", "abc12")
    assert auth.main(["create-professor", "other", "--password-env", "NEW_PW"]) == 1
    assert "abc12" not in capsys.readouterr().out
    prod.delenv("NEW_PW")
    assert auth.main(["create-professor", "other", "--password-env", "NEW_PW"]) == 1


def test_web_fallback_defaults_off_in_production_and_on_in_development(monkeypatch):
    from src import web_sources
    monkeypatch.setenv("WEB_FALLBACK", "")             # empty = unset (a real .env must not decide this test)
    monkeypatch.setenv("APP_ENV", "production")
    assert web_sources.web_fallback_on() is False
    monkeypatch.setenv("WEB_FALLBACK", "on")
    assert web_sources.web_fallback_on() is True              # a deliberate choice still works
    monkeypatch.setenv("WEB_FALLBACK", "")
    monkeypatch.setenv("APP_ENV", "development")
    assert web_sources.web_fallback_on() is True


def test_startup_purge_uses_chat_retention_days(monkeypatch, tmp_path):
    from src import chat_store
    monkeypatch.setenv("CHAT_RETENTION_DAYS", "30")
    assert chat_store.retention_days() == 30
    from src import guide_store
    from src.quiz import store as quiz_store
    seen = []
    monkeypatch.setattr(chat_store.ChatStore, "purge", lambda self, days=None, now=None: seen.append(("chat", days)) or 0)
    for cls, name in ((guide_store.GuideStore, "guide"), (quiz_store.QuizStore, "quiz")):
        monkeypatch.setattr(cls, "purge", lambda self, days=None, n=name: seen.append((n, days)) or 0)
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "s.db"))
    with TestClient(create_app(warm_runtime=False)):
        pass
    assert [n for n, _ in seen] == ["chat", "guide", "quiz"]      # each store purges, and with days=None they all use retention_days()


# ---- 3 and 4. meta, health, ready ---------------------------------------------------------------------------------------

@pytest.fixture
def system(monkeypatch, tmp_path):
    """An app whose databases, index and users file are temporary and complete; each test then breaks one thing."""
    import sqlite3
    from src import notes_manager
    from src.retrieval import search
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("READY_CHECK_GATEWAY", "")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setattr(notes_manager, "DB_PATH", tmp_path / "notes_manager.db")
    (tmp_path / "chroma").mkdir()
    (tmp_path / "chunks.jsonl").write_text("{}\n")
    monkeypatch.setattr(search, "CHUNKS_PATH", tmp_path / "chunks.jsonl")
    monkeypatch.setattr(search, "CHROMA_DIR", tmp_path / "chroma")
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    auth.save_users({"p": auth.new_record("P", "professor", "a-long-enough-password")})
    sqlite3.connect(tmp_path / "default_chats.db").close()
    from app_api.routers import system as S
    S._gateway.update(at=0.0, ok=None)

    class Rt:
        searcher, client, model = object(), None, "m"
    app = create_app(warm_runtime=False)
    app.state.runtime = Rt()
    return TestClient(app), app, tmp_path


def test_meta_has_the_ask_status_flag_and_no_secret(system):
    client = system[0]
    body = client.get("/api/meta").json()
    assert body["ask_status"] is True and body["version"] == config.VERSION and body["grader_mode"] == "off" and body["publish_window"] is None
    assert set(body) == {"ask_status", "version", "grader_mode", "publish_window", "chat_retention_days", "question_log_retention_days", "web_fallback", "voice_note"}


def test_health_needs_no_session_and_touches_nothing(system, monkeypatch):
    client = system[0]
    from app_api.routers import system as S
    monkeypatch.setattr(S, "readiness", lambda app: (_ for _ in ()).throw(AssertionError("health must not check anything")))
    monkeypatch.setattr(S, "database_paths", lambda: (_ for _ in ()).throw(AssertionError("no database")))
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_ready_is_200_when_everything_is_there(system):
    r = system[0].get("/api/ready")
    assert r.status_code == 200 and r.json()["ready"] is True
    assert set(r.json()["checks"]) == {"searcher", "databases", "index", "users"}


def test_ready_is_503_while_the_searcher_is_not_loaded(system):
    client, app, _ = system
    app.state.runtime = None
    r = client.get("/api/ready")
    assert r.status_code == 503 and r.json()["checks"]["searcher"] is False and "searcher" in r.json()["error"]


def test_ready_is_503_when_the_index_is_missing(system):
    client, _, tmp = system
    (tmp / "chunks.jsonl").unlink()
    r = client.get("/api/ready")
    assert r.status_code == 503 and r.json()["checks"]["index"] is False


def test_ready_is_503_when_a_database_is_not_a_database(system):
    client, _, tmp = system
    (tmp / "default_chats.db").write_bytes(b"this is not sqlite" * 50)
    r = client.get("/api/ready")
    assert r.status_code == 503 and r.json()["checks"]["databases"] is False


def test_ready_is_503_without_any_account(system):
    client, _, tmp = system
    auth.update_users(lambda users: users.clear())                   # no accounts at all
    assert client.get("/api/ready").status_code == 503


def test_ready_does_not_ask_the_gateway_unless_the_flag_is_on(system, monkeypatch):
    from app_api.routers import system as S
    monkeypatch.setattr(S, "gateway_ok", lambda rt, now=None: (_ for _ in ()).throw(AssertionError("gateway asked")))
    assert system[0].get("/api/ready").status_code == 200


def test_ready_gateway_check_is_cached_for_60_seconds(system, monkeypatch):
    client, app, _ = system
    monkeypatch.setenv("READY_CHECK_GATEWAY", "1")
    calls = []

    class Client:
        def with_options(self, **kw):
            return self

    app.state.runtime.client = Client()
    from app_api.routers import system as S
    monkeypatch.setattr(llm, "probe", lambda c, models, timeout=8.0: calls.append(timeout) or [{"model": models[0], "ok": True, "seconds": 0.0, "error": ""}])
    r = client.get("/api/ready")
    assert r.status_code == 200 and r.json()["checks"]["gateway"] is True
    client.get("/api/ready")
    assert calls == [S.GATEWAY_TIMEOUT] and S.GATEWAY_TIMEOUT == 2.0          # second call came from the cache
    S._gateway["at"] -= 61                                                   # the cache expires
    client.get("/api/ready")
    assert len(calls) == 2


def test_ready_is_503_when_the_gateway_check_fails(system, monkeypatch):
    client, app, _ = system
    monkeypatch.setenv("READY_CHECK_GATEWAY", "1")
    app.state.runtime.client = object()
    monkeypatch.setattr(llm, "probe", lambda c, models, timeout=8.0: [{"model": models[0], "ok": False, "seconds": 2.0, "error": "x"}])
    r = client.get("/api/ready")
    assert r.status_code == 503 and r.json()["checks"]["gateway"] is False


# ---- 7. request logging -------------------------------------------------------------------------------------------------

@pytest.fixture
def logged(system, caplog, monkeypatch):
    client, app, tmp = system
    monkeypatch.setattr(startup, "configure_logging", lambda: None)
    logging.getLogger("anatovision").propagate = True
    caplog.set_level(logging.INFO, logger="anatovision.request")

    def lines():
        return [json.loads(r.getMessage()) for r in caplog.records if r.name == "anatovision.request"]
    return client, lines


def test_every_response_has_a_request_id_and_it_is_logged(logged):
    client, lines = logged
    r = client.get("/api/health")
    rid = r.headers["x-request-id"]
    assert len(rid) >= 8 and lines()[-1]["request_id"] == rid


def test_the_log_line_has_only_the_allowed_fields_and_a_path_template(logged):
    client, lines = logged
    client.get("/api/chats/secretchatid123?q=my+private+question", cookies={"anatovision_session": "sessiontoken-abc"})
    line = lines()[-1]
    assert set(line) == {"event", "request_id", "method", "path", "status", "duration_ms", "role"}
    assert line["path"] == "/api/chats/{chat_id}" and line["method"] == "GET" and line["status"] == 401 and line["role"] == "anonymous"
    blob = json.dumps(line)
    for leaked in ("secretchatid123", "private", "sessiontoken", "?"):
        assert leaked not in blob


def test_an_unknown_path_is_logged_as_unmatched_not_as_the_raw_url(logged):
    client, lines = logged
    r = client.get("/api/no/such/thing-with-a-user-name-alice")
    assert r.status_code == 404 and lines()[-1]["path"] == "(unmatched)" and "alice" not in json.dumps(lines()[-1])


def test_the_log_records_the_role_not_the_username(logged, monkeypatch, system):
    client, lines = logged
    r = client.post("/api/auth/login", json={"username": "p", "password": "a-long-enough-password"})
    assert r.status_code == 200
    client.get("/api/auth/me")
    line = lines()[-1]
    assert line["role"] == "instructor" and line["path"] == "/api/auth/me"
    assert '"p"' not in json.dumps(lines()) and "a-long-enough-password" not in json.dumps(lines())


def test_error_json_carries_the_same_request_id_as_the_header(logged):
    client, lines = logged
    r = client.get("/api/auth/me")
    assert r.status_code == 401 and r.json()["request_id"] == r.headers["x-request-id"] == lines()[-1]["request_id"]


def test_a_good_client_request_id_is_reused_and_a_bad_one_is_replaced(logged):
    client, lines = logged
    assert client.get("/api/health", headers={"X-Request-ID": "proxy-id-12345"}).headers["x-request-id"] == "proxy-id-12345"
    bad = client.get("/api/health", headers={"X-Request-ID": 'x" , "role": "instructor'}).headers["x-request-id"]
    assert bad != 'x" , "role": "instructor' and len(bad) == 16
    assert client.get("/api/health", headers={"X-Request-ID": "short"}).headers["x-request-id"] != "short"


def test_request_log_can_be_switched_off_and_the_header_stays(logged, monkeypatch):
    client, lines = logged
    n = len(lines())
    monkeypatch.setenv("REQUEST_LOG", "off")
    r = client.get("/api/health")
    assert len(lines()) == n and "x-request-id" in r.headers


def test_a_500_is_logged_with_its_id_and_the_error_has_no_detail(logged, system):
    client, app, _ = system

    @app.get("/api/_boom")
    def boom():
        raise RuntimeError("secret detail")
    c = TestClient(app, raise_server_exceptions=False)
    r = c.get("/api/_boom")
    assert r.status_code == 500 and "secret" not in r.text and r.json()["request_id"] == r.headers["x-request-id"]


def test_the_timing_log_is_off_by_default():
    import os
    assert not os.environ.get("API_TIMING_LOG")      # records question text: only for a measured session


# ---- 8. proxy readiness -------------------------------------------------------------------------------------------------

def _login_app(monkeypatch, tmp_path, trusted):
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    from app_api.routers import auth as auth_router
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("LOGIN_IP_MAX", "2")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    auth.save_users({"p": auth.new_record("P", "professor", "a-long-enough-password")})
    auth_router._fails.clear()
    auth._fails.clear()
    app = create_app(warm_runtime=False)
    return ProxyHeadersMiddleware(app, trusted_hosts=trusted)


def _fail(client, xff, username):
    return client.post("/api/auth/login", json={"username": username, "password": "wrong-password-x"}, headers={"X-Forwarded-For": xff}).status_code


def test_with_proxy_headers_trusted_two_clients_have_separate_login_counters(monkeypatch, tmp_path):
    """uvicorn --proxy-headers --forwarded-allow-ips=127.0.0.1: the nginx on the same machine is trusted, so request.client.host is the real client."""
    client = TestClient(_login_app(monkeypatch, tmp_path, "127.0.0.1"), client=("127.0.0.1", 50000))
    assert [_fail(client, "203.0.113.5", f"u{i}") for i in range(3)] == [401, 401, 429]        # client A is blocked after LOGIN_IP_MAX failures
    assert _fail(client, "198.51.100.9", "other") == 401                                           # client B has its own counter
    assert _fail(client, "203.0.113.5", "again") == 429                                            # and A is still blocked


def test_without_proxy_headers_all_clients_share_the_proxys_address(monkeypatch, tmp_path):
    """The reason for the flag: without it every student looks like 127.0.0.1 and ONE bad actor blocks everybody."""
    client = TestClient(_login_app(monkeypatch, tmp_path, "10.9.9.9"), client=("127.0.0.1", 50000))   # the peer is not trusted: header ignored
    assert [_fail(client, "203.0.113.5", f"u{i}") for i in range(2)] == [401, 401]
    assert _fail(client, "198.51.100.9", "other") == 429


# ---- Step 3, item 1: grading settings -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["claude-sonnet-5-5", "gpt-4o", "anthropic/claude-opus-5", "https://api.openai.com/v1/gpt", "api.openai.com/gpt-4", "gemma", "o3-mini"])
def test_production_refuses_a_grader_model_that_is_not_a_bullsai_model(prod, name):
    prod.setenv("BULLSAI_GRADER_MODEL", name)
    with pytest.raises(startup.ProductionConfigError) as exc:
        startup.check_production()
    assert "BULLSAI_GRADER_MODEL" in str(exc.value) and "BullsAI" in str(exc.value)


@pytest.mark.parametrize("name", ["openai/gpt-oss-120b", "google/gemma-4-31B-it", "Qwen/Qwen2.5-72B"])
def test_production_accepts_bullsai_model_names(prod, name):
    prod.setenv("BULLSAI_GRADER_MODEL", name)
    startup.check_production()


def test_the_grader_model_defaults_to_the_verifier_model_then_to_gpt_oss(monkeypatch):
    from src import grader
    monkeypatch.setenv("BULLSAI_GRADER_MODEL", "")
    monkeypatch.setenv("BULLSAI_VERIFIER_MODEL", "")
    assert grader.model() == "openai/gpt-oss-120b"
    monkeypatch.setenv("BULLSAI_VERIFIER_MODEL", "vendor/verifier-1")
    assert grader.model() == "vendor/verifier-1"
    monkeypatch.setenv("BULLSAI_GRADER_MODEL", "vendor/grader-2")
    assert grader.model() == "vendor/grader-2"


def test_the_allowlist_narrows_the_accepted_models(prod):
    prod.setenv("BULLSAI_ALLOWED_MODELS", "openai/gpt-oss-120b,google/gemma-4-31B-it")
    prod.setenv("BULLSAI_GRADER_MODEL", "vendor/other-model")
    with pytest.raises(startup.ProductionConfigError) as exc:
        startup.check_production()
    assert "BULLSAI_ALLOWED_MODELS" in str(exc.value)


def test_production_refuses_a_misspelled_grader_mode_or_error_policy(prod):
    prod.setenv("GRADER_MODE", "blok")
    prod.setenv("GRADER_ON_ERROR", "ignore")
    with pytest.raises(startup.ProductionConfigError) as exc:
        startup.check_production()
    assert "GRADER_MODE" in str(exc.value) and "GRADER_ON_ERROR" in str(exc.value)


def test_grader_settings_have_safe_defaults_and_bad_numbers_fall_back(monkeypatch):
    from src import grader
    for k in ("GRADER_MODE", "GRADER_ON_ERROR", "GRADER_TIMEOUT_S", "GRADER_MAX_REGEN", "GRADER_PROMPT_VERSION"):
        monkeypatch.setenv(k, "")
    assert (grader.mode(), grader.on_error(), grader.timeout_s(), grader.max_regen(), grader.prompt_version()) == ("label", "show_unverified", 20.0, 1, "g1")
    monkeypatch.setenv("GRADER_TIMEOUT_S", "banana")
    monkeypatch.setenv("GRADER_MAX_REGEN", "-3")
    assert grader.timeout_s() == 20.0 and grader.max_regen() == 1
    monkeypatch.setenv("GRADER_MAX_REGEN", "0")
    assert grader.max_regen() == 0


def test_meta_reports_the_grader_mode(system, monkeypatch):
    client = system[0]
    for mode in ("off", "label", "block"):
        monkeypatch.setenv("GRADER_MODE", mode)
        assert client.get("/api/meta").json()["grader_mode"] == mode


def test_the_startup_config_names_the_grader_settings_without_a_key(prod):
    cfg = startup.effective_config()
    assert {"grader_mode", "grader_model", "grader_on_error", "grader_prompt_version"} <= set(cfg)
    assert "test-key" not in json.dumps(cfg)


# ---- Step 4, item 0: the gateway host is pinned -------------------------------------------------------------------------------

def test_production_requires_bullsai_allowed_hosts(prod):
    prod.setenv("BULLSAI_ALLOWED_HOSTS", "")
    with pytest.raises(startup.ProductionConfigError) as exc:
        startup.check_production()
    assert "BULLSAI_ALLOWED_HOSTS must be set" in str(exc.value)


@pytest.mark.parametrize("url,allowed,why", [
    ("https://other.example.test/v1", "gateway.example.test", "not in BULLSAI_ALLOWED_HOSTS"),
    ("https://gateway.example.test.evil.com/v1", "gateway.example.test", "not in BULLSAI_ALLOWED_HOSTS"),     # exact match, not a prefix
    ("https://sub.gateway.example.test/v1", "gateway.example.test", "not in BULLSAI_ALLOWED_HOSTS"),          # not a parent-domain match
    ("http://gateway.example.test/v1", "gateway.example.test", "must use https"),
    ("https://evil.test/v1", "gateway.example.test,api.other.test", "not in BULLSAI_ALLOWED_HOSTS"),
])
def test_production_refuses_a_gateway_url_that_is_not_pinned(prod, url, allowed, why):
    prod.setenv("BULLSAI_BASE_URL", url)
    prod.setenv("BULLSAI_ALLOWED_HOSTS", allowed)
    with pytest.raises(startup.ProductionConfigError) as exc:
        startup.check_production()
    assert why in str(exc.value) and "test-key" not in str(exc.value)


def test_production_accepts_a_pinned_https_gateway_in_any_case_and_among_several(prod):
    prod.setenv("BULLSAI_BASE_URL", "https://Gateway.Example.Test:8443/v1")
    prod.setenv("BULLSAI_ALLOWED_HOSTS", " other.test , GATEWAY.example.test ")
    startup.check_production()


def test_development_does_not_need_allowed_hosts(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("BULLSAI_ALLOWED_HOSTS", "")
    startup.check_production()                  # does nothing outside production


def test_meta_has_the_public_settings_and_still_no_secret(system, monkeypatch):
    client = system[0]
    monkeypatch.setenv("CHAT_RETENTION_DAYS", "30")
    monkeypatch.setenv("QUESTION_LOG_RETENTION_DAYS", "45")
    monkeypatch.setenv("WEB_FALLBACK", "off")
    body = client.get("/api/meta").json()
    assert body["chat_retention_days"] == 30 and body["question_log_retention_days"] == 45 and body["web_fallback"] is False
    assert "speech service" in body["voice_note"]
    monkeypatch.setenv("WEB_FALLBACK", "on")
    assert client.get("/api/meta").json()["web_fallback"] is True
    text = json.dumps(body).lower()
    for secret in ("key", "password", "token", "bullsai.buffalo", "/users/"):
        assert secret not in text, secret
