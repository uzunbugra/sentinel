"""The detector ends with an exit code that tells whether it failed."""

from __future__ import annotations

import signal
from unittest.mock import Mock

import pytest

from sentinelflow.processor.detector import FraudDetectorService


@pytest.fixture()
def detector(monkeypatch) -> FraudDetectorService:
    """A detector that connects to nothing; the signal handlers are restored."""
    service = FraudDetectorService()
    for name in (
        "_init_kafka_consumer",
        "_init_kafka_producer",
        "_init_graph_engine",
        "_init_redis_client",
        "_init_alert_writer",
        "_init_history",
        "_init_fraud_model",
    ):
        monkeypatch.setattr(service, name, Mock())
    service._consumer = Mock()
    service._graph_engine = service._redis_client = service._alert_writer = Mock()
    service.console = Mock()
    handlers = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    yield service
    for number, handler in handlers.items():
        signal.signal(number, handler)


@pytest.mark.parametrize("dashboard", [True, False])
def test_a_fatal_error_is_exit_code_1(detector, monkeypatch, dashboard: bool) -> None:
    consumer = detector._consumer
    consumer.poll.side_effect = RuntimeError("Consumer closed")
    monkeypatch.setattr("sentinelflow.processor.detector.runtime.Live", Mock(return_value=_Live()))
    with pytest.raises(SystemExit) as error:
        detector.start(show_dashboard=dashboard)
    assert error.value.code == 1
    consumer.close.assert_called_once()
    assert "gracefully" not in str(detector.console.print.call_args_list)


def test_a_signal_is_no_failure(detector) -> None:
    consumer = detector._consumer
    consumer.poll.side_effect = lambda timeout: signal.raise_signal(signal.SIGTERM)
    detector.start(show_dashboard=False)
    consumer.close.assert_called_once()
    assert "gracefully" in str(detector.console.print.call_args_list)


class _Live:
    """No terminal; an exception of the loop passes through as with the real one."""

    def __enter__(self) -> Mock:
        return Mock()

    def __exit__(self, *_: object) -> None:
        return None
