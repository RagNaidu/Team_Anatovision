"""Step 9-D: the real client address behind the Docker/nginx proxies (app_api/clientip.py). A spoofed header from an address that is not a trusted proxy is ignored,
and the login limit is counted per real student address, not per proxy."""
import logging

import pytest
from fastapi.testclient import TestClient

from app_api import clientip
from app_api.main import create_app
from app_api.routers import auth as auth_router
from src import auth

PROXY = "172.18.0.5"           # an address Docker would give the nginx container
OUTER = "172.19.0.2"           # the instructor's outer nginx on the "web" network


class Req:
    def __init__(self, peer, **headers):
        self.client = type("C", (), {"host": peer})() if peer is not None else None
        self.headers = {k.replace("_", "-").lower(): v for k, v in headers.items()}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_CIDRS", raising=False)
    clientip._warned.update(missing=False)
    clientip._warned["bad_cidr"].clear()


# ---- the function -------------------------------------------------------------------------------------------------------------------------

def test_a_direct_client_is_its_own_address():
    assert clientip.client_ip(Req("203.0.113.7")) == "203.0.113.7"


def test_a_spoofed_header_from_an_untrusted_peer_is_ignored():
    r = Req("203.0.113.7", x_forwarded_for="198.51.100.1", x_real_ip="198.51.100.2")
    assert clientip.client_ip(r) == "203.0.113.7"


def test_a_header_from_loopback_is_not_trusted_by_default():
    assert clientip.client_ip(Req("127.0.0.1", x_forwarded_for="198.51.100.1")) == "127.0.0.1"


def test_a_trusted_proxy_xff_gives_the_real_client():
    assert clientip.client_ip(Req(PROXY, x_forwarded_for="198.51.100.9")) == "198.51.100.9"


def test_the_client_cannot_put_an_address_on_the_left_of_the_chain():
    """The client sent X-Forwarded-For: 1.2.3.4. The outer nginx appended the address it saw, the inner nginx appended the outer proxy."""
    r = Req(PROXY, x_forwarded_for=f"1.2.3.4, 198.51.100.9, {OUTER}")
    assert clientip.client_ip(r) == "198.51.100.9"


def test_x_real_ip_is_used_when_there_is_no_forwarded_for():
    assert clientip.client_ip(Req(PROXY, x_real_ip="198.51.100.9")) == "198.51.100.9"


def test_forwarded_for_wins_over_a_real_ip_header_that_a_client_could_have_sent():
    r = Req(PROXY, x_forwarded_for="198.51.100.9", x_real_ip="6.6.6.6")
    assert clientip.client_ip(r) == "198.51.100.9"


def test_an_all_private_chain_uses_the_leftmost_address():
    assert clientip.client_ip(Req(PROXY, x_forwarded_for="10.1.2.3, 172.19.0.2")) == "10.1.2.3"


def test_garbage_in_the_chain_is_not_believed():
    r = Req(PROXY, x_forwarded_for="198.51.100.9, not-an-ip", x_real_ip="198.51.100.77")
    assert clientip.client_ip(r) == "198.51.100.77"
    assert clientip.client_ip(Req(PROXY, x_forwarded_for="not-an-ip")) == PROXY


def test_ipv6_clients_and_brackets():
    assert clientip.client_ip(Req(PROXY, x_forwarded_for="2001:db8::5")) == "2001:db8::5"
    assert clientip.client_ip(Req(PROXY, x_real_ip="[2001:db8::6]")) == "2001:db8::6"


def test_the_peer_may_be_the_test_clients_name_and_a_missing_client_is_a_question_mark():
    assert clientip.client_ip(Req("testclient", x_forwarded_for="198.51.100.9")) == "testclient"
    assert clientip.client_ip(Req(None)) == "?"


def test_trusted_proxy_cidrs_is_configurable(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "203.0.113.0/24")
    assert clientip.client_ip(Req("203.0.113.7", x_forwarded_for="198.51.100.9")) == "198.51.100.9"
    assert clientip.client_ip(Req(PROXY, x_forwarded_for="198.51.100.9")) == PROXY          # the Docker range is no longer trusted


def test_an_empty_setting_trusts_nobody(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "")
    assert clientip.client_ip(Req(PROXY, x_forwarded_for="198.51.100.9")) == PROXY


def test_a_bad_cidr_is_skipped_and_logged_by_name_only(monkeypatch, caplog):
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "nonsense,172.16.0.0/12")
    with caplog.at_level(logging.WARNING, logger="anatovision.clientip"):
        assert clientip.client_ip(Req(PROXY, x_forwarded_for="198.51.100.9")) == "198.51.100.9"
    assert "trusted_proxy_cidr_ignored" in caplog.text


def test_a_trusted_proxy_that_sends_no_address_warns_once(caplog):
    with caplog.at_level(logging.WARNING, logger="anatovision.clientip"):
        assert clientip.client_ip(Req(PROXY)) == PROXY
        assert clientip.client_ip(Req(PROXY)) == PROXY
    assert caplog.text.count("proxy_sent_no_client_address") == 1


# ---- through the real login route ---------------------------------------------------------------------------------------------------------

@pytest.fixture
def login_app(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("LOGIN_IP_MAX", "2")
    monkeypatch.setenv("ANATOVISION_API_SESSIONS_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setattr(auth, "USERS_PATH", tmp_path / "users.json")
    auth.save_users({"p": auth.new_record("P", "professor", "a-long-enough-password")})
    auth_router._fails.clear()
    auth._fails.clear()
    return create_app(warm_runtime=False)


def _fail(client, username, **headers):
    return client.post("/api/auth/login", json={"username": username, "password": "wrong-password-x"}, headers=headers).status_code


def test_the_login_limit_is_per_real_student_behind_the_proxy(login_app):
    client = TestClient(login_app, client=(PROXY, 50000))
    a = {"X-Forwarded-For": "203.0.113.5"}
    b = {"X-Forwarded-For": "198.51.100.9"}
    assert [_fail(client, f"u{i}", **a) for i in range(3)] == [401, 401, 429]        # student A: blocked after LOGIN_IP_MAX failures
    assert _fail(client, "other", **b) == 401                                          # student B behind the same proxy: own counter
    assert _fail(client, "again", **a) == 429                                          # A is still blocked


def test_a_spoofed_header_from_the_internet_does_not_move_the_counter(login_app):
    """An attacker connecting directly changes X-Forwarded-For on every guess: all guesses still count against the attacker's own address."""
    client = TestClient(login_app, client=("203.0.113.66", 50000))
    results = [_fail(client, f"u{i}", **{"X-Forwarded-For": f"198.51.100.{i + 1}"}) for i in range(3)]
    assert results == [401, 401, 429]


def test_a_spoofed_header_cannot_block_another_student(login_app):
    """The attacker spoofs the VICTIM's address on a direct connection: the victim is not locked out."""
    attacker = TestClient(login_app, client=("203.0.113.66", 50000))
    for i in range(3):
        _fail(attacker, f"u{i}", **{"X-Forwarded-For": "198.51.100.9", "X-Real-IP": "198.51.100.9"})
    victim = TestClient(login_app, client=(PROXY, 50001))
    assert _fail(victim, "x", **{"X-Forwarded-For": "198.51.100.9"}) == 401


def test_without_the_trusted_setting_everyone_behind_the_proxy_shares_one_counter(login_app, monkeypatch):
    """The failure this fix exists for, shown on purpose: with nobody trusted, student B is blocked by student A's wrong passwords."""
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "")
    client = TestClient(login_app, client=(PROXY, 50000))
    assert [_fail(client, f"u{i}", **{"X-Forwarded-For": "203.0.113.5"}) for i in range(2)] == [401, 401]
    assert _fail(client, "other", **{"X-Forwarded-For": "198.51.100.9"}) == 429
