"""The graph marks what the detector found, not what the generator wrote on a payment."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from case_db import add_alert, make_engine, make_session
from fastapi.testclient import TestClient

from sentinelflow.api.app import app
from sentinelflow.api.deps import get_db_session
from sentinelflow.api.routes import graph
from sentinelflow.auth.dependencies import require_viewer
from sentinelflow.generator.patterns import CircularRingGenerator, ImpossibleTravelGenerator

A, B, C, D, E = (f"TR{n:024d}" for n in range(5))
# Payment id, sender, receiver. T3 closes the ring A -> B -> C -> A.
PAYMENTS = [("T1", A, B), ("T2", B, C), ("T3", C, A), ("T4", A, D), ("T5", D, E)]
URLS = ["/api/v1/graph/data", f"/api/v1/graph/account/{A}"]


class Engine:
    """Gives all payments, newest last in PAYMENTS, or only those among ``accounts``."""

    def query(self, _cypher: str, params: dict) -> list[dict]:
        among = params.get("accounts")
        payments = [p for p in PAYMENTS if among is None or {*p[1:]} <= {*among}]
        return [
            {
                "transaction_id": tid,
                "sender": sender,
                "receiver": receiver,
                "sender_name": None,
                "receiver_name": None,
                "sender_city": None,
                "receiver_city": None,
                "amount": 100.0,
                "currency": "TRY",
                "timestamp": "2026-12-31T10:00:00Z",
                "fraud_type": "circular_ring",
            }
            for tid, sender, receiver in payments[::-1][: params.get("limit")]
        ]


@pytest.fixture()
def api(monkeypatch):
    engine = make_engine()
    session = make_session(engine)
    monkeypatch.setattr(graph, "_graph_engine", Engine())
    monkeypatch.setitem(app.dependency_overrides, get_db_session, lambda: session)
    monkeypatch.setitem(app.dependency_overrides, require_viewer, lambda: None)
    client = TestClient(app)
    client.session = session
    yield client
    session.close()
    engine.dispose()


def _marked(data: dict) -> tuple[set[str], list[tuple[str, str]]]:
    return (
        {node["id"] for node in data["nodes"] if node["is_fraud"]},
        [(link["source"], link["target"]) for link in data["links"] if link["is_fraud"]],
    )


@pytest.mark.parametrize("url", URLS)
def test_without_alerts_nothing_is_marked(api, url) -> None:
    add_alert(api.session, "ELSEWHERE", transaction_id="T99")
    add_alert(api.session, "DISMISSED", transaction_id="T4", dismissed=True)
    assert _marked(api.get(url).json()) == (set(), [])


@pytest.mark.parametrize("url", URLS)
def test_a_payment_with_an_alert_is_marked_with_its_accounts(api, url) -> None:
    add_alert(api.session, "TRAVEL", transaction_id="T5", fraud_type="impossible_travel")
    data = api.get(url).json()
    assert _marked(data) == ({D, E}, [(D, E)])
    assert {n["id"] for n in data["nodes"] if n["group"] == 1} == {D, E}


def test_every_account_of_a_ring_is_marked(api) -> None:
    alert = add_alert(api.session, "RING", transaction_id="T3")
    alert.evidence = [{"details": {"ring_path": [C, A, B, C]}}, {"details": None}]
    api.session.commit()
    assert _marked(api.get(URLS[0]).json()) == ({A, B, C}, [(C, A)])


def test_the_payments_of_a_ring_are_drawn_before_later_ones(api) -> None:
    alert = add_alert(api.session, "RING", transaction_id="T3")
    alert.evidence = [{"details": {"ring_path": [C, A, B, C]}}]
    alert.detected_at = datetime.now(timezone.utc)
    api.session.commit()
    data = api.get(f"{URLS[0]}?limit=6").json()  # 3 of them for alerts
    links = [(link["source"], link["target"]) for link in data["links"]]
    assert links == [(C, A), (B, C), (A, B), (D, E), (A, D)]

    alert.detected_at = datetime.now(timezone.utc) - timedelta(days=2)
    api.session.commit()
    assert len(api.get(f"{URLS[0]}?limit=2").json()["links"]) == 2


@pytest.mark.parametrize(
    "pattern", [CircularRingGenerator(size) for size in (3, 4, 5)] + [ImpossibleTravelGenerator()]
)
def test_the_generator_makes_no_payment_in_the_future(pattern) -> None:
    for _ in range(30):
        assert all(tx.timestamp <= datetime.now(timezone.utc) for tx in pattern.generate())
