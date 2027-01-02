"""The detector starts before its services do, as after a restart of the computer."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import redis
from neo4j.exceptions import ServiceUnavailable
from sqlalchemy.exc import OperationalError

from sentinelflow.processor.detector import FraudDetectorService, service


class Starting:
    """A service that refuses the first ``refusals`` connections."""

    def __init__(self, refusals: float) -> None:
        self.refusals = refusals
        self.attempts = 0

    def connect(self, *_args: object, **_kwargs: object) -> SimpleNamespace:
        self.attempts += 1
        if self.attempts <= self.refusals:
            raise OperationalError("connect", None, ConnectionRefusedError())
        return SimpleNamespace(setup_constraints=lambda: None, close=lambda: None)


@pytest.fixture()
def start(monkeypatch):
    """Starts a detector; time passes only while it sleeps."""
    clock = SimpleNamespace(now=1000.0)
    clock.monotonic = lambda: clock.now
    clock.sleep = lambda seconds: setattr(clock, "now", clock.now + seconds)
    monkeypatch.setattr(service, "time", clock)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg2://a:b@localhost/c")

    def run(graph: float = 0, redis: float = 0, database: float = 0):
        parts = SimpleNamespace(
            graph=Starting(graph), redis=Starting(redis), database=Starting(database), clock=clock
        )
        monkeypatch.setattr(service, "GraphEngine", parts.graph.connect)
        monkeypatch.setattr(service, "RedisGeoClient", parts.redis.connect)
        monkeypatch.setattr("sentinelflow.database.postgres.init_db", parts.database.connect)
        detector = FraudDetectorService()
        detector._running = True
        detector._init_services()
        return detector, parts

    return run


def test_it_waits_for_services_that_are_still_starting(start) -> None:
    detector, parts = start(graph=7, redis=1, database=4)
    assert detector._graph_engine and detector._redis_client and detector._alert_writer
    assert (parts.graph.attempts, parts.redis.attempts, parts.database.attempts) == (8, 2, 5)


def test_neo4j_that_comes_late_is_used_without_a_restart(start) -> None:
    detector, parts = start(graph=25)
    assert detector._graph_engine is None  # it works without the ring check by now
    assert parts.clock.now == 1000 + service.STARTUP_WAIT_SECONDS
    tries = parts.graph.attempts
    for _ in range(100):  # transactions that come quickly: not one attempt for each
        detector._retry_engines()
    assert parts.graph.attempts == tries
    while detector._graph_engine is None:
        parts.clock.sleep(service.RETRY_SECONDS)
        detector._retry_engines()
    assert parts.graph.attempts == 26
    assert parts.redis.attempts == 1


@pytest.mark.parametrize(
    ("name", "error"),
    [("graph", ServiceUnavailable("gone")), ("geo", redis.TimeoutError("slow"))],
)
def test_a_service_that_goes_away_is_reported_until_it_answers(start, name, error) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    def up() -> float:
        family = next(f for f in detector.metrics.collect() if f.name.endswith("component_up"))
        return {s.labels["component"]: s.value for s in family.samples}[name]

    detector, parts = start()
    engine = detector._graph_engine if name == "graph" else detector._redis_client
    engine.add_transaction = engine.check_impossible_travel = fail
    engine.is_connected = False
    assert up() == 1
    transaction = {"sender_iban": "TR1", "sender_city": "Ankara", "amount": 1}
    detector._check_circular_ring(transaction)
    detector._check_impossible_travel(transaction)
    assert up() == 0

    for answers in (False, True):
        engine.is_connected = answers
        parts.clock.sleep(service.RETRY_SECONDS)
        detector._retry_engines()
        assert up() == answers


def test_it_reads_nothing_without_the_database(start) -> None:
    """However long it takes: an alert that is not stored can be found by nobody."""
    detector, parts = start(database=1000)
    assert detector._alert_writer is not None
    assert parts.database.attempts == 1001


def test_a_database_that_is_not_configured_is_not_waited_for(start, monkeypatch) -> None:
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    detector, parts = start(database=1)
    assert detector._alert_writer is None
    assert parts.clock.now == 1000


def test_a_signal_ends_the_wait(start, monkeypatch) -> None:
    def stop(detector: FraudDetectorService) -> None:
        detector._running = False

    monkeypatch.setattr(FraudDetectorService, "_connect_engines", stop)
    detector, _ = start(database=float("inf"))
    assert detector._alert_writer is None
