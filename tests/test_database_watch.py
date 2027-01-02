"""The database comes late, goes away and comes back while the API runs."""

from __future__ import annotations

import asyncio
import signal
import threading
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sentinelflow.api import database_watch, lifecycle
from sentinelflow.api.app import app
from sentinelflow.api.routes.transactions import require_ingest_auth
from sentinelflow.api.state import state
from sentinelflow.database.migrate import SchemaError
from sentinelflow.ml.serving import build_scorer

STORED = {
    "transaction_id": "OLD",
    "sender_iban": "TR1",
    "receiver_iban": "TR2",
    "amount": 10.0,
    "currency": "TRY",
    "timestamp": datetime.now(timezone.utc) - timedelta(hours=1),
}


class Database:
    """PostgreSQL as the API uses it; refuses everything while it is down."""

    def __init__(self) -> None:
        self.up = False
        self.saved: list[str] = []

    def _answer(self) -> None:
        if not self.up:
            raise ConnectionRefusedError("database is down")

    def init_db(self) -> None:
        self._answer()

    def connect(self):
        self._answer()
        return nullcontext(SimpleNamespace(execute=lambda _: None))

    def save(self, tx, _result) -> None:
        self._answer()
        self.saved.append(tx["transaction_id"])

    def position(self) -> int:  # this and the next one: for a shared store (#183)
        self._answer()
        return 0

    def saved_since(self, _accounts, _position) -> tuple[int, list]:
        self._answer()
        return 0, []

    def restore(self, history) -> None:
        from sentinelflow.ml.serving import canonical_transaction

        self._answer()
        history.record(canonical_transaction(STORED))


@pytest.fixture()
def database(monkeypatch, tmp_path) -> Database:
    fake = Database()
    monkeypatch.setattr("sentinelflow.database.postgres.init_db", fake.init_db)
    monkeypatch.setattr("sentinelflow.database.postgres.get_session_factory", lambda: None)
    monkeypatch.setattr(
        "sentinelflow.repository.transaction_repository.TransactionRepository", lambda _: fake
    )
    monkeypatch.setattr(
        "sentinelflow.database.postgres.get_engine",
        lambda: SimpleNamespace(connect=fake.connect),
    )
    monkeypatch.setattr(state, "scorer", build_scorer(tmp_path))
    monkeypatch.setattr(state, "db_initialized", False)
    monkeypatch.setattr(state, "db_answers", True)
    monkeypatch.setattr(lifecycle, "create_alert_stream", lambda: None)
    monkeypatch.setitem(app.dependency_overrides, require_ingest_auth, lambda: None)
    return fake


def _status(client: TestClient) -> str:
    return client.get("/api/v1/system/health").json()["components"]["database"]["status"]


def test_a_database_that_comes_late_is_prepared(database, monkeypatch) -> None:
    monkeypatch.setattr(database_watch, "CHECK_SECONDS", 3600)  # the test asks by itself
    with TestClient(app) as client:
        assert _status(client) == "degraded"
        tx = {
            "transaction_id": "NEW",
            "sender_iban": "TR330006100519786457841326",
            "sender_name": "Ali",
            "receiver_iban": "TR320010009999901234567890",
            "receiver_name": "Ayşe",
            "amount": 5,
        }
        assert client.post("/api/v1/transactions", json=tx).is_success
        client.portal.call(database_watch.check_database)
        assert _status(client) == "degraded"

        database.up = True
        client.portal.call(database_watch.check_database)
        assert _status(client) == "healthy"
        # The stored history and what came in meanwhile, which is stored now too.
        assert "OLD" in state.scorer.history and "NEW" in state.scorer.history
        tx["transaction_id"] = "NEXT"
        assert client.post("/api/v1/transactions", json=tx).is_success
        assert database.saved == ["NEXT", "NEW"]


def test_health_shows_a_database_that_went_away(database, monkeypatch) -> None:
    database.up = True
    monkeypatch.setattr(database_watch, "CHECK_SECONDS", 0.01)
    with TestClient(app) as client:
        assert _status(client) == "healthy"
        for database.up, expected in ((False, "degraded"), (True, "healthy")):
            client.portal.call(asyncio.sleep, 0.2)
            assert _status(client) == expected


def test_health_shows_a_database_that_is_frozen(database, monkeypatch) -> None:
    thawed = threading.Event()
    database.up = True
    monkeypatch.setattr(database_watch, "CHECK_SECONDS", 0.01)
    with TestClient(app) as client:
        monkeypatch.setattr(database_watch, "ANSWER_SECONDS", 0.05)
        monkeypatch.setattr(database_watch, "_ping", lambda: thawed.wait(10))
        client.portal.call(asyncio.sleep, 0.3)
        assert _status(client) == "degraded"
        thawed.set()
        client.portal.call(asyncio.sleep, 0.2)
        assert _status(client) == "healthy"


def test_a_history_that_could_not_be_loaded_is_loaded_again(database, monkeypatch) -> None:
    database.up = True
    restore = database.restore
    monkeypatch.setattr(database, "restore", lambda _: 1 / 0)
    asyncio.run(database_watch.check_database())
    assert not state.db_initialized
    monkeypatch.setattr(database, "restore", restore)
    asyncio.run(database_watch.check_database())
    assert state.db_initialized and "OLD" in state.scorer.history


def test_a_schema_of_another_version_stops_the_api(database, monkeypatch) -> None:
    database.up = True

    def refuse() -> None:
        raise SchemaError("of a newer release")

    stopped: list[int] = []
    monkeypatch.setattr("sentinelflow.database.postgres.init_db", refuse)
    monkeypatch.setattr(signal, "raise_signal", stopped.append)
    asyncio.run(database_watch.check_database())
    assert stopped == [signal.SIGTERM]
    assert not state.db_initialized
