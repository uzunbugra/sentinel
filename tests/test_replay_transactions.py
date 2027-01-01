"""Tests for scripts/replay_transactions.py, without services."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "replay_transactions", ROOT / "scripts" / "replay_transactions.py"
)
assert _spec and _spec.loader
replay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(replay)


def _answer(status: int, body: dict, **headers: str) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(body).encode()
    response.headers.update(headers)
    return response


@pytest.fixture()
def api(monkeypatch):
    """The answers the API will give, the transactions it got, and the waits."""
    answers: list[requests.Response] = []
    sent: list[dict] = []
    waits: list[float] = []

    def post(_url, json, **_):
        sent.append(dict(json))
        return answers.pop(0)

    monkeypatch.setattr(replay.requests, "post", post)
    monkeypatch.setattr(replay.time, "sleep", waits.append)
    return answers, sent, waits


def test_ibans_are_valid() -> None:
    for _ in range(200):
        iban = replay.generate_iban()
        assert len(iban) == 26 and iban.startswith("TR")
        digits = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
        assert int(digits) % 97 == 1


def test_a_refused_transaction_is_not_successful(api) -> None:
    answers, _, _ = api
    answers += [
        _answer(401, {"detail": "Authentication required"}),
        _answer(200, {"is_fraud": False}),
    ]
    stats = replay.replay_transactions([replay.generate_transaction() for _ in range(2)], delay=0)
    assert (stats["successful"], stats["failed"]) == (1, 1)
    assert stats["errors"] == {"HTTP 401: Authentication required": 1}


def test_a_busy_api_gets_the_same_transaction_again(api) -> None:
    answers, sent, waits = api
    answers += [
        _answer(429, {"detail": "Too many"}, **{"Retry-After": "7"}),
        _answer(503, {"detail": "Alert not saved"}),
        _answer(200, {"is_fraud": False}),
    ]
    stats = replay.replay_transactions([replay.generate_transaction()], delay=0)
    assert (stats["successful"], stats["failed"]) == (1, 0)
    assert len(sent) == 3 and len({tx["transaction_id"] for tx in sent}) == 1
    assert waits[:2] == [7, 1]


def test_it_gives_up_on_an_api_that_stays_busy(api) -> None:
    answers, sent, _ = api
    detail = {"message": "Alert not saved", "transaction_id": "TX-1"}
    answers += [_answer(503, {"detail": detail}) for _ in range(replay.MAX_TRIES)]
    stats = replay.replay_transactions([replay.generate_transaction()], delay=0)
    assert stats["errors"] == {"HTTP 503: Alert not saved": 1}
    assert len(sent) == replay.MAX_TRIES


def test_the_exit_code_tells_a_failed_replay(api, monkeypatch) -> None:
    answers, _, _ = api
    monkeypatch.setattr(replay.sys, "argv", ["replay", "--generate", "1", "--delay", "0"])
    answers.append(_answer(200, {"is_fraud": False}))
    replay.main()
    answers.append(_answer(422, {"detail": [{"msg": "IBAN [too] short"}]}))
    with pytest.raises(SystemExit) as exit_info:
        replay.main()
    assert exit_info.value.code == 1


def test_kafka_counts_what_was_delivered() -> None:
    class Producer:
        def __init__(self) -> None:
            self.queue: list = []

        def produce(self, *, topic, key, value, on_delivery) -> None:
            self.queue.append((json.loads(value), key, on_delivery))

        def poll(self, _timeout) -> None: ...

    outcomes: list = []
    producer = Producer()
    tx = replay.generate_transaction()
    replay.send_to_kafka(tx, producer, lambda error, _message: outcomes.append(error))
    assert outcomes == []
    value, key, on_delivery = producer.queue[0]
    assert (value, key) == (tx, tx["sender_iban"])
    on_delivery(None, object())
    assert outcomes == [None]
