# SentinelFlow - Detector alerts on the live stream (SF-602)

import asyncio
import json
import threading

import pytest

pytest.importorskip("confluent_kafka")

from sentinelflow.api import alert_stream as module  # noqa: E402
from sentinelflow.api import state as state_module  # noqa: E402
from sentinelflow.api.alert_stream import AlertStream, _alert_id  # noqa: E402
from sentinelflow.api.state import AppState  # noqa: E402


class FakeMessage:
    def __init__(self, value, error=None):
        self._value, self._error = value, error

    def value(self):
        return self._value

    def error(self):
        return self._error


class FakeConsumer:
    """Hands out the given messages, then idles; ``drained`` tells the test."""

    def __init__(self, messages):
        self._messages = list(messages)
        self.drained = threading.Event()
        self.closed = False

    def subscribe(self, topics, on_assign=None):
        self.topics = topics

    def poll(self, timeout):
        if self._messages:
            return self._messages.pop(0)
        self.drained.set()
        return threading.Event().wait(0.01) or None

    def close(self):
        self.closed = True


class FakeSocket:
    def __init__(self):
        self.received = []

    async def send_text(self, text):
        self.received.append(json.loads(text))


def _message(alert_id):
    # Shape of FraudAlert.to_dict(): `evidence` is an object, not the API's list.
    return FakeMessage(json.dumps({"alert_id": alert_id, "evidence": {"x": 1}}).encode())


@pytest.fixture()
def stored(monkeypatch):
    alerts = {f"ALT-{n}": {"alert_id": f"ALT-{n}", "evidence": []} for n in (1, 2)}
    monkeypatch.setattr(module, "_stored_alert", alerts.get)
    return alerts


def _run(monkeypatch, messages):
    """Runs the stream over ``messages``; returns what a WebSocket client got."""
    consumer = FakeConsumer(messages)
    monkeypatch.setattr(AlertStream, "_consumer", lambda self: consumer)
    app_state, socket = AppState(), FakeSocket()
    app_state.ws_clients.append(socket)

    async def main():
        stream = AlertStream("kafka:29092", "alerts", app_state)
        stream.start()
        assert await asyncio.to_thread(consumer.drained.wait, 5)
        await stream.stop()

    asyncio.run(main())
    assert consumer.topics == ["alerts"]
    assert consumer.closed
    return socket.received


def test_detector_alert_is_broadcast_as_stored(stored, monkeypatch):
    assert _run(monkeypatch, [_message("ALT-1")]) == [stored["ALT-1"]]


def test_same_alert_is_broadcast_once(stored, monkeypatch):
    received = _run(monkeypatch, [_message("ALT-1"), _message("ALT-2"), _message("ALT-1")])
    assert [a["alert_id"] for a in received] == ["ALT-1", "ALT-2"]


def test_bad_messages_do_not_stop_the_stream(stored, monkeypatch):
    received = _run(
        monkeypatch,
        [
            FakeMessage(b"not json"),
            FakeMessage(None),
            FakeMessage(b"[1]"),
            FakeMessage(None, error="partition gone"),
            _message("ALT-UNKNOWN"),
            _message("ALT-1"),
        ],
    )
    assert [a["alert_id"] for a in received] == ["ALT-1"]


def test_database_error_skips_only_that_alert(monkeypatch):
    def _lookup(alert_id):
        if alert_id == "ALT-1":
            raise RuntimeError("database is down")
        return {"alert_id": alert_id}

    monkeypatch.setattr(module, "_stored_alert", _lookup)
    received = _run(monkeypatch, [_message("ALT-1"), _message("ALT-2")])
    assert received == [{"alert_id": "ALT-2"}]


def test_alert_id_of_both_message_formats():
    assert _alert_id(b'{"alert_id": "A"}') == "A"
    assert _alert_id(b'{"event_type": "alert_created", "alert": {"alert_id": "B"}}') == "B"
    assert _alert_id(b'{"alert_id": 5}') is None


def test_broadcast_ids_are_bounded(monkeypatch):
    monkeypatch.setattr(state_module, "MAX_BROADCAST_IDS", 3)
    app_state = AppState()
    for n in range(10):
        asyncio.run(app_state.broadcast_alert({"alert_id": f"ALT-{n}"}))
    assert list(app_state._broadcast_ids) == ["ALT-7", "ALT-8", "ALT-9"]


def test_api_starts_and_stops_without_a_broker(monkeypatch):
    """The real Kafka client against a closed port: startup must not wait or fail."""
    from fastapi.testclient import TestClient

    from sentinelflow.api import lifecycle
    from sentinelflow.api.app import app

    stream = AlertStream("127.0.0.1:1", "alerts")
    monkeypatch.setattr(lifecycle, "create_alert_stream", lambda: stream)
    monkeypatch.setattr(lifecycle.state, "init_database", lambda: True)
    monkeypatch.setattr(lifecycle.state, "load_fraud_model", lambda: False)
    with TestClient(app) as client:
        assert client.get("/api/v1/system/health").status_code == 200
        thread = stream._thread
        assert thread is not None and thread.is_alive()
    assert not thread.is_alive()


def test_empty_bootstrap_servers_turns_the_reader_off(monkeypatch):
    from types import SimpleNamespace

    settings = SimpleNamespace(kafka=SimpleNamespace(bootstrap_servers=" ", topic_alerts="alerts"))
    monkeypatch.setattr(module, "get_settings", lambda: settings)
    assert module.create_alert_stream() is None


class _Client:
    """A WebSocket client that never takes, refuses or takes its alerts."""

    def __init__(self, kind: str = "ok") -> None:
        self.kind = kind
        self.received: list[str] = []
        self.closed = False

    async def send_text(self, message: str) -> None:
        if self.kind == "stuck":
            await asyncio.Event().wait()
        if self.kind == "gone":
            raise RuntimeError("closed")
        self.received.append(message)

    async def close(self, code: int) -> None:
        self.closed = True


def test_a_client_that_does_not_read_holds_up_nobody(monkeypatch):
    monkeypatch.setattr(state_module, "SEND_TIMEOUT_SECONDS", 0.2)
    app_state = AppState()
    stuck, gone, first, last = _Client("stuck"), _Client("gone"), _Client(), _Client()
    app_state.ws_clients = [first, stuck, gone, last]

    async def scenario() -> None:
        sending = asyncio.ensure_future(app_state.broadcast_alert({"alert_id": "ALT-1"}))
        await asyncio.sleep(0.05)
        # The others have the alert before the stuck one runs out of time.
        assert len(first.received) == len(last.received) == 1
        await sending
        assert app_state.ws_clients == [first, last]
        await asyncio.wait_for(app_state.broadcast_alert({"alert_id": "ALT-2"}), 0.1)

    asyncio.run(scenario())
    assert len(first.received) == len(last.received) == 2
    assert stuck.closed
