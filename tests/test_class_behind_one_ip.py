"""A whole class on one public address (UB Wi-Fi): the per-IP login limit counts FAILED sign-ins only, and the production setting (LOGIN_IP_MAX=300) leaves room for a class of 60
that mistypes one-time passwords, while the per-account lockout (5 failures per username) and the per-user ask limits stay exactly as they were."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app_api.main import create_app
from app_api.routers import auth as auth_router
from src import auth, ratelimit

ROOT = Path(__file__).resolve().parents[1]
PROXY = "172.18.0.5"                      # the container-network address of the proxy in front of the app
CLASS_IP = {"X-Forwarded-For": "203.0.113.50"}        # every seat shares this public address
N = 60


@pytest.fixture
def seats(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    users = {"p": auth.new_record("P", "professor", "a-long-enough-password")}
    for i in range(1, N + 1):
        users[f"lab{i:02d}"] = auth.new_record(f"Lab seat {i:02d}", "student", f"seat-password-{i:02d}")
    auth.save_users(users)
    auth_router._fails.clear()
    auth._fails.clear()
    return TestClient(create_app(warm_runtime=False), client=(PROXY, 50000))


def _login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password}, headers=CLASS_IP).status_code


def test_sixty_students_on_one_address_all_sign_in(seats, monkeypatch):
    monkeypatch.setenv("LOGIN_IP_MAX", "300")
    assert [_login(seats, f"lab{i:02d}", f"seat-password-{i:02d}") for i in range(1, N + 1)] == [200] * N


def test_successful_sign_ins_never_count_toward_the_address_limit(seats, monkeypatch):
    """Even the tightest address limit does not block correct sign-ins: only wrong ones are counted."""
    monkeypatch.setenv("LOGIN_IP_MAX", "1")
    assert [_login(seats, f"lab{i:02d}", f"seat-password-{i:02d}") for i in range(1, N + 1)] == [200] * N


def test_a_class_that_mistypes_still_gets_in_with_the_production_setting(seats, monkeypatch):
    """Every seat types the password wrong once (60 failures from one address in five minutes), then right: nobody is blocked."""
    monkeypatch.setenv("LOGIN_IP_MAX", "300")
    assert [_login(seats, f"lab{i:02d}", "wrong-password-x") for i in range(1, N + 1)] == [401] * N
    assert [_login(seats, f"lab{i:02d}", f"seat-password-{i:02d}") for i in range(1, N + 1)] == [200] * N


def test_the_old_default_would_have_locked_the_class_out(seats, monkeypatch):
    """The reason for the change, shown on purpose: with 20, the 21st mistyped password blocks the address, and then even correct passwords get 429."""
    monkeypatch.setenv("LOGIN_IP_MAX", "20")
    codes = [_login(seats, f"lab{i:02d}", "wrong-password-x") for i in range(1, 31)]
    assert codes[:20] == [401] * 20 and codes[20:] == [429] * 10
    assert _login(seats, "lab40", "seat-password-40") == 429


def test_the_account_lockout_stays_with_the_high_address_limit(seats, monkeypatch):
    monkeypatch.setenv("LOGIN_IP_MAX", "300")
    assert [_login(seats, "lab07", "wrong-password-x") for _ in range(5)] == [401] * 5
    assert _login(seats, "lab07", "seat-password-07") == 429          # that ACCOUNT is locked for a few minutes, even with the right password
    assert _login(seats, "lab08", "seat-password-08") == 200          # the seat next to it is not affected


def test_the_per_user_ask_limit_is_not_per_address(monkeypatch, tmp_path):
    """The ask limit is counted per username: one seat hitting it does not stop the other 59 on the same address."""
    monkeypatch.setattr(ratelimit, "DB_PATH", tmp_path / "ratelimit.db")
    monkeypatch.setenv("RATE_ASK_PER_MIN", "2")
    for _ in range(2):
        ratelimit.check("lab01", "ask")
        ratelimit.record("lab01", "ask")
    with pytest.raises(ratelimit.RateLimited):
        ratelimit.check("lab01", "ask")
    ratelimit.check("lab02", "ask")                                   # another seat, same address: fine


def test_the_production_settings_files_carry_the_class_day_value():
    for rel in ("deploy/docker/env.production.template", ".env.example"):
        m = re.search(r"^LOGIN_IP_MAX=(\d+)$", (ROOT / rel).read_text(), re.M)
        assert m and int(m.group(1)) >= 300, rel
