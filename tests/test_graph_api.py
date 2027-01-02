"""Graph routes: full account numbers, no invented data, and no blocked API."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sentinelflow.api.routes import graph

# Same bank and branch, so the first 12 characters are equal.
A = "TR330006100519786457841326"
B = "TR330006100519786457849999"
C = "TR640001200123400000000001"
URLS = ["/api/v1/graph/data", "/api/v1/graph/rings", f"/api/v1/graph/account/{A}"]


def row(sender: str, receiver: str, currency: str = "TRY") -> dict:
    return {
        "transaction_id": f"{sender}-{receiver}-{currency}",
        "sender": sender,
        "receiver": receiver,
        "sender_name": None,
        "receiver_name": None,
        "sender_city": None,
        "receiver_city": None,
        "amount": 100.0,
        "currency": currency,
        "timestamp": "2026-12-31T10:00:00Z",
    }


class FakeEngine:
    def __init__(self, rows: list[dict] | None = None, error: Exception | None = None) -> None:
        self.rows, self.error = rows or [], error

    def query(self, cypher: str, params: dict) -> list[dict]:
        if self.error:
            raise self.error
        return self.rows

    def detect_all_rings(self, **_kwargs) -> list[dict]:
        if self.error:
            raise self.error
        return [
            {
                "ring_id": "RING-1",
                "path": [A, B, C, A],
                "total_amount": 5.0,
                "amounts_by_currency": {"TRY": 3.0, "USD": 2.0},
                "severity": "high",
                "transaction_count": 3,
                "detected_at": "2026-12-31T10:00:00+00:00",
            }
        ]


@pytest.fixture
def client(mock_db_session):
    from sentinelflow.api.app import app

    return TestClient(app)


@pytest.mark.parametrize("url", URLS)
def test_without_neo4j_the_answer_is_503(client, monkeypatch, url) -> None:
    def no_engine():
        raise ValueError("Neo4j password is not configured")

    monkeypatch.setattr(graph, "get_graph_engine", no_engine)
    response = client.get(url)
    assert response.status_code == 503
    assert response.json()["detail"] == "Graph database not available"


@pytest.mark.parametrize("url", URLS)
def test_a_failed_query_is_503_without_its_details(client, monkeypatch, url) -> None:
    engine = FakeEngine(error=RuntimeError("bolt://neo4j:7687 refused"))
    monkeypatch.setattr(graph, "_graph_engine", engine)
    response = client.get(url)
    assert response.status_code == 503
    assert "bolt" not in response.text


@pytest.mark.parametrize("url", [URLS[0], URLS[2]])
def test_accounts_of_one_bank_stay_apart(client, monkeypatch, url) -> None:
    monkeypatch.setattr(graph, "_graph_engine", FakeEngine([row(A, B), row(A, C)]))
    data = client.get(url).json()
    nodes = {node["id"]: node for node in data["nodes"]}
    assert set(nodes) == {A, B, C}
    assert (nodes[A]["tx_count"], nodes[A]["amount_total"]) == (2, 200.0)
    assert [(link["source"], link["target"]) for link in data["links"]] == [(A, B), (A, C)]


def test_fraud_only_has_no_link_to_a_missing_account(client, monkeypatch) -> None:
    rows = [{**row(A, B), "transaction_id": "T1"}, {**row(B, C), "transaction_id": "T2"}]
    alert = SimpleNamespace(transaction_id="T1", evidence=[])
    monkeypatch.setattr(graph, "_open_alerts", lambda _session, _ids: [alert])
    monkeypatch.setattr(graph, "_graph_engine", FakeEngine(rows))
    data = client.get(URLS[0], params={"include_fraud_only": True}).json()
    assert {node["id"] for node in data["nodes"]} == {A, B}
    assert [(link["source"], link["target"]) for link in data["links"]] == [(A, B)]


@pytest.mark.parametrize("url", [URLS[0], URLS[2]])
def test_amounts_are_kept_apart_by_currency(client, monkeypatch, url) -> None:
    rows = [row(A, B), row(A, C), row(A, B, currency="USD")]
    monkeypatch.setattr(graph, "_graph_engine", FakeEngine(rows))
    data = client.get(url).json()
    (sender,) = (node for node in data["nodes"] if node["id"] == A)
    assert sender["amounts_by_currency"] == {"TRY": 200.0, "USD": 100.0}
    assert [link["currency"] for link in data["links"]] == ["TRY", "TRY", "USD"]


def test_rings_and_an_unknown_account(client, monkeypatch) -> None:
    monkeypatch.setattr(graph, "_graph_engine", FakeEngine())
    (ring,) = client.get(URLS[1]).json()
    assert (ring["ring_id"], ring["accounts"]) == ("RING-1", [A, B, C, A])
    assert ring["amounts_by_currency"] == {"TRY": 3.0, "USD": 2.0}
    assert ring["detected_at"] == "2026-12-31T10:00:00+00:00"
    assert client.get(URLS[2]).status_code == 404


def test_a_query_that_takes_too_long_is_504(client, monkeypatch) -> None:
    error = RuntimeError("stopped")
    error.code = "Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration"
    monkeypatch.setattr(graph, "_graph_engine", FakeEngine(error=error))
    for url in URLS:
        response = client.get(url)
        assert (response.status_code, response.json()["detail"]) == (
            504,
            "Graph query took too long",
        )


def test_health_answers_while_a_graph_query_runs(client, monkeypatch) -> None:
    started, release = threading.Event(), threading.Event()

    class SlowEngine(FakeEngine):
        def detect_all_rings(self, **kwargs) -> list[dict]:
            started.set()
            release.wait(timeout=10)
            return []

    monkeypatch.setattr(graph, "_graph_engine", SlowEngine())
    safety = threading.Timer(5, release.set)  # if the event loop is blocked
    # One portal, so both requests share an event loop as they do in uvicorn.
    with client._portal_factory() as portal:
        client.portal = portal
        rings = threading.Thread(target=client.get, args=(URLS[1],))
        rings.start()
        try:
            assert started.wait(timeout=5)
            safety.start()
            assert client.get("/api/v1/system/health").status_code == 200
            assert not release.is_set(), "health waited for the graph query"
        finally:
            safety.cancel()
            release.set()
            rings.join(timeout=10)
            client.portal = None
