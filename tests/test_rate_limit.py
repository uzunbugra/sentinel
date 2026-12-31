# SentinelFlow - Rate limit tests (SF-606)

import importlib.util
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from fastapi import HTTPException, Request
from test_api_auth import auth_client  # noqa: F401  (fixture)

from sentinelflow.api import rate_limit
from sentinelflow.api.rate_limit import FailureLimit, RateLimit, client_key
from sentinelflow.config import get_settings
from sentinelflow.contracts import TokenResponse

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("sqlalchemy") is None, reason="sqlalchemy not installed"
)

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
GOOD = {"username": "analyst1", "password": "Analyst123"}


@pytest.fixture()
def limits(monkeypatch):
    """Small limits, so a test can reach them."""
    values = get_settings().rate_limit
    monkeypatch.setattr(values, "login_failures", 3)
    monkeypatch.setattr(values, "refresh", 3)
    monkeypatch.setattr(values, "scoring", 3)
    return values


def _request(host: str | None) -> Request:
    client = (host, 1234) if host else None
    return Request({"type": "http", "headers": [], "client": client})


class TestWindow:
    def _limit(self, limit: int = 2):
        now = [100.0]
        return RateLimit("test", lambda: limit, clock=lambda: now[0]), now

    def test_blocks_until_the_oldest_event_leaves_the_window(self):
        window, now = self._limit()
        window.take("a")
        now[0] += 20
        window.take("a")
        now[0] += 0.5
        with pytest.raises(HTTPException) as blocked:
            window.take("a")
        assert blocked.value.status_code == 429
        assert blocked.value.headers == {"Retry-After": "40"}
        assert blocked.value.detail["retry_after"] == 40

        now[0] += 40
        window.take("a")

    def test_a_refused_request_does_not_extend_the_wait(self):
        window, now = self._limit(1)
        window.take("a")
        for _ in range(5):
            now[0] += 10
            with pytest.raises(HTTPException):
                window.take("a")
        now[0] += 10
        window.take("a")

    def test_keys_are_independent(self):
        window, _ = self._limit(1)
        window.take("a")
        window.take("b")

    def test_zero_turns_the_limit_off(self):
        window, _ = self._limit(0)
        for _ in range(100):
            window.take("a")

    def test_idle_keys_are_forgotten(self):
        window, now = self._limit()
        for n in range(50):
            window.take(f"client-{n}")
        now[0] += 61
        window.take("new")
        assert list(window._events) == ["new"]


@pytest.mark.parametrize(
    ("host", "key"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("testclient", "testclient"),
        (None, "unknown"),
    ],
)
def test_client_key(host, key):
    assert client_key(_request(host)) == key


class TestLogin:
    def test_repeated_failures_get_429(self, auth_client, limits):  # noqa: F811
        client, _, _ = auth_client
        for n in range(3):
            bad = {"username": f"nobody{n}", "password": "wrong"}
            assert client.post(LOGIN, json=bad).status_code == 401

        blocked = client.post(LOGIN, json=GOOD)

        assert blocked.status_code == 429
        assert 1 <= int(blocked.headers["Retry-After"]) <= 60
        assert blocked.json()["detail"]["code"] == "rate_limited"

    def test_successful_logins_do_not_count(self, auth_client, limits):  # noqa: F811
        client, _, _ = auth_client
        for _ in range(10):
            assert client.post(LOGIN, json=GOOD).status_code == 200

    def test_browser_may_read_retry_after(self, auth_client):  # noqa: F811
        client, _, _ = auth_client
        response = client.post(LOGIN, json=GOOD, headers={"Origin": "http://localhost:3000"})
        assert "Retry-After" in response.headers["access-control-expose-headers"]


def test_refresh_is_limited(auth_client, limits):  # noqa: F811
    client, _, _ = auth_client
    token = client.post(LOGIN, json=GOOD).json()["refresh_token"]
    for _ in range(3):
        response = client.post(REFRESH, json={"refresh_token": token})
        assert response.status_code == 200
        token = response.json()["refresh_token"]

    blocked = client.post(REFRESH, json={"refresh_token": token})
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers

    # The refused token was not used up.
    rate_limit.refreshes.reset()
    assert client.post(REFRESH, json={"refresh_token": token}).status_code == 200


class TestScoring:
    """The limit is taken before the body is validated, so `{}` is enough here."""

    SCORE = "/api/v1/risk/score"
    SUBMIT = "/api/v1/transactions"

    def test_both_endpoints_share_the_limit_of_the_user(self, auth_client, limits):  # noqa: F811
        client, _, token = auth_client
        headers = {"Authorization": f"Bearer {token}"}
        for path in (self.SCORE, self.SUBMIT, self.SCORE):
            assert client.post(path, json={}, headers=headers).status_code == 422
        for path in (self.SCORE, self.SUBMIT):
            blocked = client.post(path, json={}, headers=headers)
            assert blocked.status_code == 429
            assert "Retry-After" in blocked.headers

    def test_a_viewer_still_gets_403(self, auth_client, limits):  # noqa: F811
        client, token, _ = auth_client
        for _ in range(5):
            response = client.post(
                self.SCORE, json={}, headers={"Authorization": f"Bearer {token}"}
            )
            assert response.status_code == 403

    def test_the_api_key_is_not_limited(self, auth_client, limits, monkeypatch):  # noqa: F811
        client, _, _ = auth_client
        monkeypatch.setattr("sentinelflow.api.routes.transactions._INGEST_API_KEY", "test-only-key")
        for _ in range(10):
            response = client.post(self.SUBMIT, json={}, headers={"X-API-Key": "test-only-key"})
            assert response.status_code == 422


class TestClientAddress:
    """The API behind uvicorn's proxy middleware, as in the container."""

    NETWORKS = "127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"

    def _fail(self, peer: str, forwarded: str) -> int:
        from fastapi.testclient import TestClient
        from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

        from sentinelflow.api.app import app

        client = TestClient(ProxyHeadersMiddleware(app, self.NETWORKS), client=(peer, 5000))
        return client.post(
            LOGIN,
            json={"username": "nobody", "password": "wrong"},
            headers={"X-Forwarded-For": forwarded},
        ).status_code

    def test_visitors_behind_the_proxy_are_counted_apart(self, auth_client, limits):  # noqa: F811
        for _ in range(3):
            assert self._fail("172.18.0.9", "203.0.113.7, 172.18.0.1") == 401
        assert self._fail("172.18.0.9", "203.0.113.7, 172.18.0.1") == 429
        assert self._fail("172.18.0.9", "198.51.100.4, 172.18.0.1") == 401

    def test_an_address_put_in_front_by_the_visitor_is_ignored(
        self, auth_client, limits  # noqa: F811
    ):
        codes = [self._fail("172.18.0.9", f"192.0.2.{n}, 203.0.113.7") for n in range(4)]
        assert codes == [401, 401, 401, 429]

    def test_an_untrusted_peer_cannot_choose_its_address(self, auth_client, limits):  # noqa: F811
        codes = [self._fail("203.0.113.7", f"192.0.2.{n}") for n in range(4)]
        assert codes == [401, 401, 401, 429]


def test_parallel_guesses_cannot_pass_the_login_limit(
    limits,
    monkeypatch,
    auth_client,  # noqa: F811
):
    """The slot is taken before the password check, which is where requests overlap."""
    from sentinelflow.auth.service import AuthService

    together = threading.Barrier(3, timeout=5)

    def slow_wrong_password(self, **_):
        together.wait()
        raise ValueError("Invalid username or password")

    monkeypatch.setattr(AuthService, "login", slow_wrong_password)
    client, _, _ = auth_client
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: client.post(LOGIN, json=GOOD).status_code, range(6)))
    assert sorted(codes) == [401, 401, 401, 429, 429, 429]


def test_people_who_sign_in_together_are_not_refused(limits, monkeypatch):
    """More correct logins at once than the limit: the later ones wait their turn."""
    from fastapi.testclient import TestClient

    from sentinelflow.api.app import app
    from sentinelflow.api.deps import get_db_session
    from sentinelflow.auth.service import AuthService

    open_now, most = 0, 0
    lock = threading.Lock()

    def correct_password(self, **_):
        nonlocal open_now, most
        with lock:
            open_now += 1
            most = max(most, open_now)
        time.sleep(0.05)
        with lock:
            open_now -= 1
        return TokenResponse(access_token="a", refresh_token="r", expires_in=60)

    monkeypatch.setattr(AuthService, "login", correct_password)
    # No database: the session of `auth_client` cannot be shared by threads.
    monkeypatch.setitem(app.dependency_overrides, get_db_session, lambda: Mock())
    client = TestClient(app)
    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(lambda _: client.post(LOGIN, json=GOOD).status_code, range(12)))
    assert codes == [200] * 12
    assert most <= 3


class TestAttempts:
    """Attempts whose result is not known yet (``FailureLimit``)."""

    def test_failures_and_open_attempts_share_the_limit(self):
        limit = FailureLimit("test", lambda: 2, patience=0.05)
        limit.begin("a")
        limit.end("a", failed=True)
        limit.begin("a")
        with pytest.raises(HTTPException) as blocked:
            limit.begin("a")
        assert blocked.value.headers == {"Retry-After": "1"}
        limit.begin("b")

        limit.end("a", failed=False)
        limit.begin("a")
        limit.end("a", failed=True)
        with pytest.raises(HTTPException) as blocked:
            limit.begin("a")
        assert int(blocked.value.headers["Retry-After"]) > 50

    def test_only_a_few_requests_wait(self):
        limit = FailureLimit("test", lambda: 1, patience=5, max_waiting=1)
        limit.begin("a")
        with ThreadPoolExecutor(1) as pool:
            waiting = pool.submit(limit.begin, "a")
            while not limit._waiting:
                time.sleep(0.01)
            with pytest.raises(HTTPException) as blocked:
                limit.begin("a")
            assert blocked.value.headers == {"Retry-After": "1"}
            limit.end("a", failed=False)
            waiting.result(timeout=5)
        limit.end("a", failed=False)
        assert not limit._open and not limit._waiting

    def test_zero_turns_the_limit_off(self):
        limit = FailureLimit("test", lambda: 0)
        for _ in range(100):
            limit.begin("a")
