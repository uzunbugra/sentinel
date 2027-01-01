"""An alert survives a database outage and whatever its transaction contains."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from confluent_kafka import OFFSET_INVALID, TopicPartition
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from sentinelflow.api import alert_stream
from sentinelflow.database.models import Base
from sentinelflow.ml.serving import build_scorer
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

    def __init__(self, sessions: sessionmaker | None = None) -> None:
        if sessions is None:
            engine = create_engine(
                "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
            )
            Base.metadata.create_all(engine)
            sessions = sessionmaker(bind=engine)
        self._sessions = sessions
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


class Topic:
    """One Kafka partition and its consumer; a new consumer starts at ``committed``.

    As in Kafka, ``store_offsets`` only notes the position; it is committed some
    seconds later (``auto_commit``) or when the consumer closes.
    """

    def __init__(self, *ids: str) -> None:
        self.values = [json.dumps({**TX, "transaction_id": i}).encode() for i in ids]
        self.first: int | None = None
        self.start()

    def start(self) -> None:
        # Without a committed position the detector starts at the end (``latest``).
        self.position = len(self.values) if self.first is None else self.first
        self.stored: int | None = None
        self.paused = False

    def assign(self, detector: FraudDetectorService) -> None:
        """What happens when a detector gets the partition."""
        detector._keep_start(self, self.assignment())
        self.start()

    def committed(self, partitions: list[TopicPartition], timeout: float) -> list:
        for partition in partitions:
            partition.offset = OFFSET_INVALID if self.first is None else self.first
        return partitions

    def get_watermark_offsets(self, partition: TopicPartition, timeout: float) -> tuple:
        return 0, len(self.values)

    def commit(self, offsets: list[TopicPartition], asynchronous: bool) -> None:
        self.first = offsets[0].offset

    def auto_commit(self) -> None:
        if self.stored is not None:
            self.first = self.stored

    def poll(self, timeout: float) -> SimpleNamespace | None:
        if self.paused or self.position >= len(self.values):
            return None
        offset = self.position
        self.position += 1
        return SimpleNamespace(
            value=lambda: self.values[offset],
            error=lambda: None,
            topic=lambda: "transactions",
            partition=lambda: 0,
            offset=lambda: offset,
        )

    def assignment(self) -> list[TopicPartition]:
        return [TopicPartition("transactions", 0)]

    def pause(self, partitions: list[TopicPartition]) -> None:
        self.paused = True

    def resume(self, partitions: list[TopicPartition]) -> None:
        self.paused = False

    def seek(self, position: TopicPartition) -> None:
        self.position = position.offset

    def store_offsets(self, offsets: list[TopicPartition]) -> None:
        self.stored = offsets[0].offset

    def close(self) -> None:
        self.auto_commit()


@pytest.fixture()
def database() -> Database:
    return Database()


@pytest.fixture()
def detector(tmp_path, database) -> FraudDetectorService:
    return _detector(tmp_path, database)


def _detector(tmp_path, database) -> FraudDetectorService:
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


def _read(detector: FraudDetectorService, topic: Topic, times: int = 10) -> None:
    detector._consumer = topic
    for _ in range(times):
        detector._handle_next_message()


def test_nothing_more_is_read_until_the_database_has_the_alert(detector, database, monkeypatch):
    topic = Topic("T-1", "T-2", "T-3")
    topic.position = 0
    database.up = False
    _read(detector, topic)
    writer = detector._alert_writer
    assert database.attempts == 1  # the next one is too early
    assert writer.stats["alerts_waiting"] == 1
    assert detector.sent == []  # nobody could look it up yet
    assert topic.stored is None

    database.up = True
    monkeypatch.setattr(writer, "_next_attempt", 0.0)
    _read(detector, topic)
    # Kafka got the same ids.
    assert database.alerts() == {m["transaction_id"]: m["alert_id"] for m in detector.sent}
    assert [m["transaction_id"] for m in detector.sent] == ["T-1", "T-2", "T-3"]
    assert writer.stats["alerts_waiting"] == 0
    assert topic.stored == 3


@pytest.mark.parametrize("stop", ["killed", "closed"])
def test_a_detector_that_stops_in_an_outage_loses_no_alert(tmp_path, database, stop):
    topic = Topic("before the detector")
    first = _detector(tmp_path, database)
    topic.assign(first)  # a new consumer group, which was there before the transactions
    topic.values += [json.dumps({**TX, "transaction_id": f"T-{n}"}).encode() for n in range(5)]
    database.up = False
    _read(first, topic)
    if stop == "closed":
        first._close_connections()
    assert first.sent == []
    assert database.alerts() == {}

    database.up = True
    second = _detector(tmp_path, database)
    topic.assign(second)
    _read(second, topic)
    assert set(database.alerts()) == {f"T-{n}" for n in range(5)}
    assert len(second.sent) == 5


def test_a_waiting_alert_is_stored_at_shutdown(detector, database):
    topic = Topic("T-1", "T-2")
    topic.position = 0
    database.up = False
    _read(detector, topic)
    database.up = True
    detector._close_connections()
    assert set(database.alerts()) == {"T-1"}
    assert len(detector.sent) == 1
    assert topic.first == 1


def test_the_pause_survives_a_new_assignment_of_the_partitions(detector, database):
    topic = Topic("T-1", "T-2", "T-3")
    topic.position = 0
    database.up = False
    _read(detector, topic)
    topic.paused = False  # as Kafka does
    _read(detector, topic)
    assert (topic.paused, topic.position, topic.stored) == (True, 1, None)


def test_a_message_that_cannot_be_read_is_not_read_again(detector, database):
    topic = Topic("T-1")
    topic.values.insert(0, b"{")
    topic.position = 0
    _read(detector, topic)
    assert topic.stored == 2
    assert set(database.alerts()) == {"T-1"}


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


def test_an_alert_that_can_never_be_stored_does_not_block_the_others(detector, database):
    database.up = False
    _process(detector, "T-1", "T-2")
    detector._alert_writer._unsaved[0][0].sender_name = object()  # no database type
    database.up = True
    detector._alert_writer.save_waiting(now=True)
    assert set(database.alerts()) == {"T-2"}
    assert [m["transaction_id"] for m in detector.sent] == ["T-1", "T-2"]
    assert detector._alert_writer.stats == {"alerts_written": 2, "alerts_waiting": 0, "errors": 2}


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
