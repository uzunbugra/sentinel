"""A database that does not answer must not stop the whole API (#120 review)."""

from __future__ import annotations

import socket
import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("sqlalchemy")

from fastapi.testclient import TestClient  # noqa: E402

from sentinelflow.api.state import state  # noqa: E402
from sentinelflow.ml.serving import build_scorer  # noqa: E402

TX = {
    "sender_iban": "TR330006100519786457841326",
    "sender_name": "Gonderen",
    "receiver_iban": "TR110006400000468521793064",
    "receiver_name": "Alici",
    "amount": 100.0,
}


class HangingStore:
    """``save`` returns only when the test says so."""

    def __init__(self) -> None:
        self.saving = threading.Event()
        self.release = threading.Event()

    def save(self, tx, result) -> None:
        self.saving.set()
        self.release.wait(timeout=10)

    def restore(self, history) -> None:
        pass


def test_health_answers_while_a_transaction_waits_for_the_database(
    mock_db_session, monkeypatch, tmp_path
) -> None:
    from sentinelflow.api.app import app

    store = HangingStore()
    scorer = build_scorer(tmp_path)
    scorer.attach_store(store)
    monkeypatch.setattr(state, "scorer", scorer)
    # If the event loop is blocked, health returns only after this release.
    safety = threading.Timer(5, store.release.set)

    # One portal, so both requests share an event loop as they do in uvicorn.
    client = TestClient(app)
    with client._portal_factory() as portal:
        client.portal = portal
        sent = threading.Thread(
            target=client.post, args=("/api/v1/transactions",), kwargs={"json": TX}
        )
        sent.start()
        safety.start()
        try:
            assert store.saving.wait(timeout=5)
            assert client.get("/api/v1/system/health").status_code == 200
            assert not store.release.is_set()
        finally:
            store.release.set()
            safety.cancel()
            sent.join(timeout=10)
        client.portal = None


def test_connecting_to_a_silent_server_gives_up(monkeypatch) -> None:
    from sqlalchemy.exc import OperationalError

    from sentinelflow.database import postgres

    monkeypatch.setattr(postgres, "_engine", None)
    monkeypatch.setitem(postgres._PSYCOPG2_TIMEOUTS, "connect_timeout", 2)
    with socket.create_server(("127.0.0.1", 0)) as silent:
        port = silent.getsockname()[1]
        monkeypatch.setenv("DATABASE_URL", f"postgresql+psycopg2://u:p@127.0.0.1:{port}/d")
        start = time.monotonic()
        with pytest.raises(OperationalError):
            postgres.get_engine().connect()
        assert time.monotonic() - start < 8


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/v1/auth/login", {"username": "admin", "password": "secret"}),
        ("POST", "/api/v1/auth/refresh", {"refresh_token": "anything"}),
        ("GET", "/api/v1/alerts", None),
    ],
)
def test_without_the_database_the_answer_is_503(monkeypatch, method, path, body) -> None:
    from sentinelflow.api.app import app
    from sentinelflow.auth.service import AuthService
    from sentinelflow.database import postgres

    monkeypatch.setattr(postgres, "_engine", None)
    monkeypatch.setattr(postgres, "_session_factory", None)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg2://u:secret@127.0.0.1:1/d")
    user = SimpleNamespace(user_id="U-1", username="admin", role="admin", permissions=[])
    token = AuthService(None)._create_access_token(user)
    headers = {"Authorization": f"Bearer {token}"}
    response = TestClient(app).request(method, path, json=body, headers=headers)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "database_unavailable"
    assert response.headers["retry-after"] == "5"
    assert "127.0.0.1" not in response.text


def test_nul_character_is_a_validation_error(mock_db_session) -> None:
    from sentinelflow.api.app import app

    response = TestClient(app).post("/api/v1/transactions", json={**TX, "description": "a\x00b"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "description"]


def test_routes_with_a_database_session_are_not_coroutines() -> None:
    """An ``async def`` route or dependency would run its queries in the event loop."""
    import inspect
    import pkgutil
    from importlib import import_module

    from sentinelflow.api import routes
    from sentinelflow.api.deps import get_db_session

    names = [f"{routes.__name__}.{m.name}" for m in pkgutil.iter_modules(routes.__path__)]
    names += ["sentinelflow.api.risk_scoring.routes", "sentinelflow.auth.dependencies"]
    found = {
        function
        for name in names
        for _, function in inspect.getmembers(import_module(name), inspect.isfunction)
        for parameter in inspect.signature(function).parameters.values()
        if getattr(parameter.default, "dependency", None) is get_db_session
    }
    assert len(found) > 15
    assert [f.__name__ for f in found if inspect.iscoroutinefunction(f)] == []
