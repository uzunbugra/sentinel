"""The generator does not call a run successful that Kafka never received."""

from __future__ import annotations

import sys

import pytest
from confluent_kafka import KafkaError, KafkaException

from sentinelflow.generator import main as generator
from sentinelflow.generator.models import FraudType


class FakeKafka:
    """A producer queue of ``room`` messages; ``poll`` delivers them unless Kafka is down."""

    def __init__(self, room: int = 5, up: bool = True) -> None:
        self.room, self.up = room, up
        self.queue: list = []
        self.delivered: list[bytes] = []

    def produce(self, *, topic, key, value, callback) -> None:
        if len(self.queue) >= self.room:
            raise BufferError("Local: Queue full")
        self.queue.append((value, callback))

    def poll(self, timeout: float) -> None:
        if timeout:  # as in send(): poll(0) finds nothing yet
            self.flush(timeout)

    def flush(self, _timeout: float) -> None:
        while self.up and self.queue:
            value, callback = self.queue.pop(0)
            self.delivered.append(value)
            callback(None, None)


@pytest.fixture
def run(monkeypatch):
    def _run(kafka: FakeKafka, *args: str, wait: float = 5.0) -> int:
        monkeypatch.setattr(generator, "Producer", lambda _config: kafka)
        monkeypatch.setattr(generator, "QUEUE_WAIT_SECONDS", wait if kafka.up else 0.0)
        monkeypatch.setattr(generator.signal, "signal", lambda *_: None)
        monkeypatch.setattr(sys, "argv", ["generate", "-m", "1", "-d", "0", *args])
        try:
            generator.main()
        except SystemExit as stop:
            return int(stop.code or 0)
        return 0

    return _run


@pytest.mark.parametrize("display", [[], ["--no-dashboard"]])
def test_a_full_queue_waits_and_loses_nothing(run, display, capsys) -> None:
    kafka = FakeKafka(room=5)
    assert run(kafka, "-b", "23", *display) == 0
    assert len(kafka.delivered) >= 23  # a fraud pattern can add a few more
    assert "completed successfully" in capsys.readouterr().out


@pytest.mark.parametrize("size", ["3", "40"])  # the queue has room, and it has not
def test_without_kafka_the_run_fails(run, size, capsys) -> None:
    assert run(FakeKafka(room=20, up=False), "-b", size, "--no-dashboard") == 1
    output = capsys.readouterr()
    assert "did not reach Kafka" in output.err
    assert "completed successfully" not in output.out


class LateKafka(FakeKafka):
    """Takes nothing more while the generator waits; delivers the queue at the end."""

    def poll(self, timeout: float) -> None:
        pass


class RefusingKafka(FakeKafka):
    """Refuses one message at once, as for a message that is too large."""

    refused = False

    def produce(self, **message) -> None:
        if len(self.queue) == 2 and not self.refused:
            self.refused = True
            raise KafkaException(KafkaError(KafkaError.MSG_SIZE_TOO_LARGE))
        super().produce(**message)


@pytest.mark.parametrize("kafka", [LateKafka(room=5), RefusingKafka(room=100)])
def test_a_transaction_that_was_never_queued_fails_the_run(run, kafka, capsys) -> None:
    """All queued ones are delivered, so that only the one outside the queue is missing."""
    assert run(kafka, "-b", "8", "-f", "0", "--no-dashboard", wait=0.0) == 1
    assert kafka.queue == []
    missing = 8 - len(kafka.delivered)
    assert missing == (3 if isinstance(kafka, LateKafka) else 1)
    output = capsys.readouterr()
    assert f"{missing} of 8 transactions did not reach Kafka" in output.err
    assert "completed successfully" not in output.out


def test_only_normal_payments_become_high_amounts(run, monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(generator, "WHALE_RATIO", 1.0)
    monkeypatch.setattr(generator.TransactionProducer, "send", lambda _self, tx: sent.append(tx))
    run(FakeKafka(), "-b", "60", "-f", "0.5", "--no-dashboard")
    assert FraudType.NONE not in {tx.fraud_type for tx in sent}
    whales = [tx for tx in sent if tx.fraud_type == FraudType.HIGH_VALUE_ANOMALY]
    assert whales and all(tx.amount >= 150_000 for tx in whales)
    assert len(whales) < len(sent)
