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
        "BULLSAI_API_KEY": "test-key-not-real", "BULLSAI_BASE_URL": "https://gateway.example.test/v1", "TAVILY_API_KEY": "",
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


def test_the_config_is_logged_once_at_startup(prod, caplog):
    prod.setenv("BULLSAI_API_KEY", "super-secret-key-123")
    auth.save_users({"dringlis": auth.new_record("Dr", "professor", "a-long-enough-password")})
    app = create_app(warm_runtime=False)
    prod.setattr(startup, "configure_logging", lambda: None)      # the stdout handler is global; caplog listens on the root logger
    logging.getLogger("anatovision").propagate = True
    with caplog.at_level(logging.INFO, logger="anatovision.startup"):
        with TestClient(app):
            pass
    lines = [r.getMessage() for r in caplog.records if '"startup_config"' in r.getMessage()]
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

def test_production_without_users_file_fails_with_instructions_and_creates_nothing(prod, tmp_path, capsys):
    with pytest.raises(auth.SeedError) as exc:
        auth.ensure_seed()
    assert "BOOTSTRAP_PROFESSOR_USERNAME" in str(exc.value)
    assert not (tmp_path / "users.json").exists()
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


def test_demo_accounts_in_an_existing_production_users_file_are_warned_about(prod, tmp_path, caplog):
    auth.save_users({"inglis": auth.new_record("Dr. Inglis", "professor", "a-long-enough-password")})
    prod.setattr(startup, "configure_logging", lambda: None)
    logging.getLogger("anatovision").propagate = True
    with caplog.at_level(logging.WARNING, logger="anatovision.startup"):
        assert startup.warn_demo_accounts() == ["inglis"]
    assert any("demo_accounts_present" in r.getMessage() and "a-long-enough" not in r.getMessage() for r in caplog.records)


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
