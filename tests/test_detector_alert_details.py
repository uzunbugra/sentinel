"""A stored detector alert repeats its transaction and says what the rule found."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from sentinelflow.contracts import Alert
from sentinelflow.database.models import Base
from sentinelflow.ml.serving import build_scorer
from sentinelflow.processor.alert_writer import AlertWriter
from sentinelflow.processor.detector import FraudDetectorService

TX = {
    "transaction_id": "T-1",
    "sender_iban": "TR" + "1" * 24,
    "sender_name": "Ali",
    "sender_city": "Ankara",
    "receiver_iban": "TR" + "2" * 24,
    "receiver_name": "Veli",
    "receiver_city": "Berlin",
    "amount": 5000,
    "currency": "USD",
    "description": "casino",
    "timestamp": "2026-12-01T10:00:00+00:00",
}
TRAVEL = {
    "from_city": "Berlin",
    "to_city": "Ankara",
    "from_coords": (52.52, 13.4),
    "distance_km": 2000.0,
    "time_elapsed_minutes": 10.0,
    "required_speed_kmh": 12000.0,
}
RING = {"ring_id": "RING-1", "path": ["A", "B", "C"], "total_amount": 9.0, "transaction_count": 3}


@pytest.fixture()
def detector(tmp_path) -> FraudDetectorService:
    """All three rules fire; alerts go to SQLite and to a list instead of Kafka."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    writer = AlertWriter(enable_postgres=True, enable_kafka=False)
    writer._db_session_factory = sessionmaker(bind=engine)

    service = FraudDetectorService(scorer=build_scorer(tmp_path))
    service._alert_writer = writer
    service._graph_engine = SimpleNamespace(
        add_transaction=lambda tx: None, detect_fraud_rings=lambda **_: [RING]
    )
    service._redis_client = SimpleNamespace(
        check_impossible_travel=lambda **_: (True, TRAVEL), update_user_location=lambda **_: None
    )
    service.messages = []
    service._producer = SimpleNamespace(
        produce=lambda **m: service.messages.append(json.loads(m["value"])), poll=lambda _: None
    )
    return service


def _stored(detector: FraudDetectorService) -> dict[str, Alert]:
    from sentinelflow.repository import AlertRepository

    alerts, _ = AlertRepository(detector._alert_writer._db_session_factory()).list()
    return {str(alert.fraud_type): alert for alert in alerts}


def test_stored_alerts_keep_currency_cities_and_evidence(detector) -> None:
    detector._process_transaction(TX)
    stored = _stored(detector)

    assert set(stored) == {"circular_ring", "impossible_travel", "blacklist_keyword"}
    for alert in stored.values():
        assert (alert.amount, alert.currency) == (5000, "USD")
        assert (alert.sender_city, alert.receiver_city) == ("Ankara", "Berlin")
        assert alert.evidence[0].summary == alert.description
    assert {kind: alert.description for kind, alert in stored.items()} == {
        "circular_ring": "3 hesap arasında döngüsel transfer: A → B → C",
        "impossible_travel": "Berlin → Ankara: 2000 km, arada 10 dakika (12000 km/h gerekir)",
        "blacklist_keyword": "Açıklamada şüpheli kelime: casino",
    }
    details = {kind: alert.evidence[0].details for kind, alert in stored.items()}
    assert details["circular_ring"]["ring_path"] == ["A", "B", "C"]
    assert details["impossible_travel"]["from_city"] == "Berlin"
    assert details["blacklist_keyword"]["keywords_found"] == ["casino"]
    assert stored["circular_ring"].evidence[0].detector_type == "graph_analysis"


def test_kafka_message_has_them_too(detector) -> None:
    detector._process_transaction(TX)
    assert len(detector.messages) == 3
    for message in detector.messages:
        assert message["currency"] == "USD"
        assert (message["sender_city"], message["receiver_city"]) == ("Ankara", "Berlin")


@pytest.mark.parametrize(
    "change",
    [
        {"currency": None, "sender_city": None, "receiver_city": None, "receiver_name": None},
        {"sender_city": "x" * 300, "currency": "LONGER"},
        {"amount": "not a number"},
    ],
)
def test_bad_values_do_not_cost_the_alert(detector, change: dict) -> None:
    detector._process_transaction({**TX, **change})
    assert "blacklist_keyword" in _stored(detector)
    assert detector.messages
