"""An alert survives a database outage and whatever its transaction contains."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from sentinelflow.api import alert_stream
from sentinelflow.database.models import Base
from sentinelflow.ml.serving import build_scorer
from sentinelflow.processor import alert_writer
from sentinelflow.processor.alert_writer import AlertWriter
from sentinelflow.processor.detector import FraudDetectorService
from sentinelflow.processor.detector.types import FraudAlert, FraudType
from sentinelflow.repository import AlertRepository

TX = {
    "transaction_id": "T-1",
    "sender_iban": "TR" + "1" * 24,
    "sender_name": "Ali",
    "receiver_iban": "TR" + "2" * 24,
    "receiver_name": "Veli",
    "amount": 50.0,
    "currency": "TRY",
    "description": "casino",
    "timestamp": "2026-12-01T10:00:00+00:00",
}


class Database:
    """Session factory of a database that can be switched off."""

    def __init__(self) -> None:
        engine = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(engine)
        self._sessions = sessionmaker(bind=engine)
        self.up = True
        self.attempts = 0

    def __call__(self):
        self.attempts += 1
        if not self.up:
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        return self._sessions()

    def alerts(self) -> dict[str, str]:
        alerts, _ = AlertRepository(self._sessions()).list(page_size=100)
        return {alert.transaction_id: alert.alert_id for alert in alerts}


@pytest.fixture()
def database() -> Database:
    return Database()


@pytest.fixture()
def detector(tmp_path, database) -> FraudDetectorService:
    """The keyword rule fires; alerts go to SQLite and to a list instead of Kafka."""
    service = FraudDetectorService(scorer=build_scorer(tmp_path))
    service._alert_writer = AlertWriter(enable_postgres=True, enable_kafka=False)
    service._alert_writer._db_session_factory = database
    service.sent = []
    service._producer = SimpleNamespace(
        produce=lambda **m: service.sent.append(json.loads(m["value"])),
        poll=lambda _: None,
        flush=lambda timeout: None,
    )
    service._consumer = SimpleNamespace(poll=lambda timeout: None, close=lambda: None)
    return service


def _process(detector: FraudDetectorService, *ids: str) -> None:
    for transaction_id in ids:
        detector._process_transaction({**TX, "transaction_id": transaction_id})


def test_alerts_of_an_outage_are_stored_when_the_database_is_back(detector, database, monkeypatch):
    database.up = False
    _process(detector, "T-1", "T-2", "T-3")
    writer = detector._alert_writer
    assert database.attempts == 1  # the others do not wait for a timeout
    assert writer.stats["alerts_waiting"] == 3
    assert detector.sent == []  # nobody could look them up yet

    database.up = True
    detector._handle_next_message()  # too early for the next attempt
    assert database.alerts() == {}
    monkeypatch.setattr(writer, "_next_attempt", 0.0)
    detector._handle_next_message()

    # Kafka got the same ids.
    assert database.alerts() == {m["transaction_id"]: m["alert_id"] for m in detector.sent}
    assert len(detector.sent) == 3
    assert writer.stats["alerts_waiting"] == 0


def test_an_alert_of_an_outage_reaches_the_live_stream(detector, database, monkeypatch):
    """The API reads each Kafka message at once and looks its alert up in the database."""
    monkeypatch.setattr(alert_stream, "get_session", database)
    shown = []

    async def broadcast_alert(alert):
        shown.append(alert["transaction_id"])

    async def run():
        loop = asyncio.get_running_loop()
        stream = alert_stream.AlertStream(
            "", "alerts", SimpleNamespace(broadcast_alert=broadcast_alert)
        )
        detector._producer.produce = lambda **m: stream._forward(m["value"], loop)
        database.up = False
        await asyncio.to_thread(_process, detector, "T-1", "T-2")
        assert shown == []
        database.up = True
        await asyncio.to_thread(detector._alert_writer.save_waiting, now=True)
        await asyncio.to_thread(_process, detector, "T-3")

    asyncio.run(run())
    assert shown == ["T-1", "T-2", "T-3"]


def test_a_waiting_alert_that_is_already_stored_is_published_under_its_stored_id(
    detector, database
):
    """Kafka delivers a transaction again during an outage; its alert is in the database."""
    _process(detector, "T-1")
    database.up = False
    _process(detector, "T-1", "T-2")
    database.up = True
    detector._alert_writer.save_waiting(now=True)
    stored = database.alerts()
    assert [m["alert_id"] for m in detector.sent] == [stored["T-1"], stored["T-1"], stored["T-2"]]


def test_waiting_alerts_keep_their_time_of_detection(detector, database):
    database.up = False
    _process(detector, "T-1")
    waiting = detector._alert_writer._unsaved[0][0].detected_at
    database.up = True
    detector._alert_writer.save_waiting(now=True)
    (stored,), _ = AlertRepository(database._sessions()).list()
    assert stored.detected_at.replace(tzinfo=None) == waiting.replace(tzinfo=None)


def test_waiting_alerts_are_stored_at_shutdown(detector, database):
    database.up = False
    _process(detector, "T-1")
    database.up = True
    detector._close_connections()
    assert set(database.alerts()) == {"T-1"}
    assert len(detector.sent) == 1


def test_alerts_that_cannot_be_stored_at_shutdown_are_still_published(detector, database):
    database.up = False
    _process(detector, "T-1")
    flushed = []
    detector._producer.flush = lambda timeout: flushed.append(len(detector.sent))
    detector._close_connections()
    assert flushed == [1]  # published before Kafka is closed


def test_an_alert_that_can_never_be_stored_does_not_block_the_others(detector, database):
    database.up = False
    _process(detector, "T-1", "T-2")
    detector._alert_writer._unsaved[0][0].sender_name = object()  # no database type
    database.up = True
    detector._alert_writer.save_waiting(now=True)
    assert set(database.alerts()) == {"T-2"}
    assert [m["transaction_id"] for m in detector.sent] == ["T-1", "T-2"]
    assert detector._alert_writer.stats == {"alerts_written": 2, "alerts_waiting": 0, "errors": 2}


def test_the_number_of_waiting_alerts_is_limited(detector, database, monkeypatch):
    monkeypatch.setattr(alert_writer, "MAX_UNSAVED", 2)
    database.up = False
    _process(detector, "T-1", "T-2", "T-3")
    database.up = True
    detector._alert_writer.save_waiting(now=True)
    assert set(database.alerts()) == {"T-2", "T-3"}
    assert [m["transaction_id"] for m in detector.sent] == ["T-1", "T-2", "T-3"]


def test_text_longer_than_its_column_is_cut(detector, database):
    detector._process_transaction({**TX, "sender_name": "A" * 300, "receiver_iban": "B" * 60})
    (stored,), _ = AlertRepository(database._sessions()).list()
    assert (stored.sender_name, stored.receiver_iban) == ("A" * 200, "B" * 34)


@pytest.mark.parametrize("name", ["Ali [/b]", "[/red]", "[link=x]", "\\[", None])
def test_no_name_hides_the_other_alerts_of_a_transaction(detector, monkeypatch, name):
    second = FraudAlert(fraud_type=FraudType.ML_MODEL, transaction_id="T-1", sender_name=name)
    monkeypatch.setattr(detector, "_check_ml_model", lambda tx: second)
    detector._process_transaction({**TX, "sender_name": name})
    assert [m["fraud_type"] for m in detector.sent] == ["blacklist_keyword", "ml_model"]


def test_a_full_kafka_queue_does_not_stop_the_detector(detector, database):
    def full(**_):
        raise BufferError("Local: Queue full")

    detector._producer.produce = full
    _process(detector, "T-1", "T-2")
    assert set(database.alerts()) == {"T-1", "T-2"}
    assert detector.stats.errors == 2
