"""Messages without the optional fields of the Kafka contract are full transactions."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from sentinelflow.database.models import AlertModel, Base
from sentinelflow.ml.serving import build_scorer
from sentinelflow.processor.alert_writer import AlertWriter
from sentinelflow.processor.detector import FraudDetectorService

REQUIRED = {
    "sender_iban": "TR" + "1" * 24,
    "sender_name": "Ali",
    "receiver_iban": "TR" + "2" * 24,
    "receiver_name": "Veli",
    "amount": 50.0,
    "description": "casino",
}


def _message(offset: int, value: dict, time: tuple[int, int] = (1, 1_796_119_200_000)):
    return SimpleNamespace(
        error=lambda: None,
        value=lambda: json.dumps(value).encode(),
        topic=lambda: "transactions",
        partition=lambda: 0,
        offset=lambda: offset,
        timestamp=lambda: time,
    )


@pytest.fixture()
def detector(tmp_path):
    """The keyword rule fires for each message; alerts go to SQLite."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    service = FraudDetectorService(scorer=build_scorer(tmp_path))
    service._alert_writer = AlertWriter(enable_postgres=True, enable_kafka=False)
    service._alert_writer._db_session_factory = sessions
    service._producer = SimpleNamespace(produce=lambda **_: None, poll=lambda _: None)

    def read(*messages) -> list[str]:
        waiting = list(messages)
        service._consumer = SimpleNamespace(
            poll=lambda timeout: waiting.pop(0), store_offsets=lambda offsets: None
        )
        for _ in messages:
            service._handle_next_message()
        return list(sessions().scalars(select(AlertModel.transaction_id)))

    service.read = read
    return service


@pytest.mark.parametrize("empty", [{}, {"transaction_id": None, "timestamp": "", "currency": None}])
def test_each_message_is_a_transaction_of_its_own(detector, empty) -> None:
    messages = [_message(offset, {**REQUIRED, **empty}) for offset in range(3)]
    ids = detector.read(*messages)
    assert len(set(ids)) == 3
    assert detector._scorer.history.recorded == 3
    assert detector.stats.errors == 0
    # Delivered again it is the same transaction.
    assert detector.read(*messages) == ids
    assert (detector._scorer.history.recorded, detector._scorer.history.duplicates) == (3, 3)


def test_a_topic_that_was_created_again_has_other_ids(detector) -> None:
    ids = detector.read(_message(0, REQUIRED), _message(0, REQUIRED, (1, 1_796_119_200_001)))
    assert len(set(ids)) == 2


def test_a_message_without_any_time_is_scored(detector) -> None:
    detector.read(_message(0, REQUIRED, (0, -1)))
    assert (detector._scorer.history.recorded, detector.stats.errors) == (1, 0)


def test_long_ids_that_begin_alike_stay_apart(detector) -> None:
    long = [{**REQUIRED, "transaction_id": "f" * 60 + end} for end in "ab"]
    messages = [_message(offset, value) for offset, value in enumerate(long)]
    ids = detector.read(*messages, *messages)
    assert len(ids) == len(set(ids)) == 2
    assert {len(i) for i in ids} == {50}
