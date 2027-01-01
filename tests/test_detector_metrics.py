"""Prometheus metrics of the detector and the rules that use them (SF-608)."""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import redis
import yaml
from fastapi.testclient import TestClient
from prometheus_client import generate_latest
from prometheus_client.parser import text_string_to_metric_families

from sentinelflow.ml.serving import build_scorer
from sentinelflow.processor.detector import FraudDetectorService
from sentinelflow.processor.redis_geo import RedisGeoClient

ROOT = Path(__file__).resolve().parent.parent
TX = {
    "transaction_id": "T-1",
    "sender_iban": "TR330006100519786457841326",
    "receiver_iban": "TR110006400000468521793064",
    "sender_name": "Gonderen",
    "receiver_name": "Alici",
    "amount": 10.0,
    "currency": "TRY",
    "timestamp": "2026-12-01T10:00:00+00:00",
}


class Consumer:
    def __init__(self, *values: bytes) -> None:
        self._values = list(values)

    def poll(self, timeout: float):
        if not self._values:
            return None
        value = self._values.pop(0)
        return SimpleNamespace(
            error=lambda: None,
            value=lambda: value,
            topic=lambda: "transactions",
            partition=lambda: 0,
            offset=lambda: 0,
        )

    def store_offsets(self, offsets: list) -> None:
        pass


@pytest.fixture()
def detector(tmp_path) -> FraudDetectorService:
    return FraudDetectorService(scorer=build_scorer(tmp_path))


def _samples(text: str) -> dict[str, float]:
    return {
        "|".join([s.name, *s.labels.values()]): s.value
        for family in text_string_to_metric_families(text)
        for s in family.samples
    }


def _metrics(detector) -> dict[str, float]:
    return _samples(generate_latest(detector.metrics.registry).decode())


def test_messages_are_counted_and_timed(detector) -> None:
    detector._consumer = Consumer(
        json.dumps({**TX, "description": "casino"}).encode(),
        json.dumps({**TX, "transaction_id": "T-2"}).encode(),
        b"not json",
        b"\xff",
    )
    for _ in range(5):
        detector._handle_next_message()

    metrics = _metrics(detector)
    assert metrics["sentinelflow_detector_transactions_processed_total"] == 2
    assert metrics["sentinelflow_detector_processing_seconds_count"] == 2
    assert metrics["sentinelflow_detector_alerts_total|blacklist_keyword"] == 1
    assert metrics["sentinelflow_detector_alerts_total|ml_model"] == 0
    assert metrics["sentinelflow_detector_errors_total"] == 2


def test_alert_that_the_database_refuses_is_an_error(detector) -> None:
    from sentinelflow.processor.alert_writer import AlertWriter

    def no_database():
        raise ConnectionError("no database")

    detector._alert_writer = AlertWriter(enable_postgres=True, enable_kafka=False)
    detector._alert_writer._db_session_factory = no_database
    detector._process_transaction({**TX, "description": "casino"})
    assert _metrics(detector)["sentinelflow_detector_errors_total"] == 1


def test_transaction_that_the_database_refuses_is_an_error(detector) -> None:
    class Store:
        def restore(self, history) -> None: ...

        def save(self, tx, result) -> None:
            raise ConnectionError("no database")

    detector._scorer.attach_store(Store())
    detector._process_transaction(TX)
    assert _metrics(detector)["sentinelflow_detector_errors_total"] == 1


def test_redis_that_stops_answering_is_an_error(detector, monkeypatch) -> None:
    with monkeypatch.context() as at_startup:
        at_startup.setattr(redis.Redis, "ping", lambda self: True)
        detector._redis_client = RedisGeoClient(host="127.0.0.1", port=1)
    detector._process_transaction({**TX, "sender_city": "Ankara"})
    assert _metrics(detector)["sentinelflow_detector_errors_total"] == 1


def test_alert_survives_a_location_that_cannot_be_saved(detector, monkeypatch) -> None:
    """The read worked and shows impossible travel; only the write after it fails."""
    last = {
        "iban": TX["sender_iban"],
        "city": "Berlin",
        "latitude": 52.52,
        "longitude": 13.405,
        "timestamp": "2026-12-01T09:50:00+00:00",
        "transaction_id": "T-0",
    }

    def fail(*_, **__):
        raise redis.ConnectionError("gone")

    with monkeypatch.context() as at_startup:
        at_startup.setattr(redis.Redis, "ping", lambda self: True)
        detector._redis_client = RedisGeoClient(host="127.0.0.1", port=1)
    detector._redis_client._client = SimpleNamespace(get=lambda _: json.dumps(last), set=fail)

    alert = detector._check_impossible_travel({**TX, "sender_city": "Ankara"})

    assert alert is not None and alert.evidence["from_city"] == "Berlin"
    metrics = _metrics(detector)
    assert metrics["sentinelflow_detector_alerts_total|impossible_travel"] == 1
    assert metrics["sentinelflow_detector_errors_total"] == 1


def test_missing_components_are_visible(detector) -> None:
    detector._redis_client = object()
    metrics = _metrics(detector)
    up = {
        name: metrics[f"sentinelflow_detector_component_up|{name}"]
        for name in ("graph", "geo", "model", "database")
    }
    assert up == {"graph": 0, "geo": 1, "model": 0, "database": 0}


def test_metrics_are_served_over_http(detector, monkeypatch) -> None:
    from sentinelflow.processor.detector import metrics

    started = []
    serve = metrics.start_http_server
    monkeypatch.setattr(
        metrics, "start_http_server", lambda port, **kw: started.append(serve(port, **kw))
    )
    detector.metrics.serve(0)  # any free port
    server, thread = started[0]
    try:
        url = f"http://127.0.0.1:{server.server_port}/metrics"
        with urllib.request.urlopen(url, timeout=5) as response:
            assert "sentinelflow_detector_errors_total" in _samples(response.read().decode())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_rules_and_compose_match_what_is_served(detector, mock_db_session) -> None:
    from sentinelflow.api.app import app

    served = _metrics(detector) | _samples(TestClient(app).get("/metrics").text)
    names = {name.split("|")[0] for name in served}
    rules = (ROOT / "config" / "prometheus_alerts.yml").read_text(encoding="utf-8")
    expressions = [r["expr"] for g in yaml.safe_load(rules)["groups"] for r in g["rules"]]
    used = {name for e in expressions for name in re.findall(r"\bsentinelflow_\w+", e)}
    assert used and used <= names

    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    config = yaml.safe_load((ROOT / "config" / "prometheus.yml").read_text(encoding="utf-8"))
    targets = [
        t for job in config["scrape_configs"] for s in job["static_configs"] for t in s["targets"]
    ]
    port = compose["detector"]["command"][-1]
    assert f"detector:{port}" in targets
    mounted = " ".join(compose["prometheus"]["volumes"])
    for rule_file in config["rule_files"]:
        assert f"/etc/prometheus/{rule_file}:ro" in mounted
