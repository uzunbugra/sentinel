"""The travel check with the times that real messages carry."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from sentinelflow.ml.serving import build_scorer
from sentinelflow.processor.detector import FraudDetectorService
from sentinelflow.processor.redis_geo import RedisGeoClient

IBAN = "TR330006100519786457841326"


class FakeRedis:
    """The two Redis commands the client uses."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.data.get(key)

    def set(self, key: str, value: str, ex: int) -> None:
        self.data[key] = value


@pytest.fixture()
def detector(tmp_path, monkeypatch) -> FraudDetectorService:
    monkeypatch.setattr(RedisGeoClient, "_connect", lambda self: None)
    service = FraudDetectorService(scorer=build_scorer(tmp_path))
    service._redis_client = RedisGeoClient()
    service._redis_client._client = FakeRedis()
    return service


def _alerts(detector: FraudDetectorService, *steps: tuple[str, object]) -> list[bool]:
    return [
        detector._check_impossible_travel(
            {
                "transaction_id": f"T-{number}",
                "sender_iban": IBAN,
                "sender_city": city,
                "timestamp": time,
            }
        )
        is not None
        for number, (city, time) in enumerate(steps)
    ]


@pytest.mark.parametrize(
    "first, second",
    [
        ("2026-12-01T12:00:00+00:00", "2026-12-01T12:10:00+00:00"),
        ("2026-12-01T12:00:00", "2026-12-01T12:10:00+00:00"),
        ("2026-12-01T12:00:00Z", "2026-12-01T12:10:00"),
        ("2026-12-01T15:00:00+03:00", "2026-12-01 12:10:00"),
        ("2026-12-01T12:10:00+00:00", "2026-12-01T12:00:00+00:00"),  # delivered late
    ],
)
def test_ten_minutes_to_berlin_is_impossible(detector, first, second):
    assert _alerts(detector, ("Ankara", first), ("Berlin", second)) == [False, True]
    assert detector.stats.errors == 0


@pytest.mark.parametrize(
    "first, second",
    [
        ("2026-12-01T06:00:00", "2026-12-01T12:00:00+00:00"),
        ("2026-12-01 06:00:00", "2026-12-01 12:00:00"),
        ("2026-12-01T12:00:00+00:00", "2026-12-01T06:00:00+00:00"),  # delivered late
    ],
)
def test_six_hours_to_berlin_is_possible(detector, first, second):
    assert _alerts(detector, ("Ankara", first), ("Berlin", second)) == [False, False]


def test_neighbouring_provinces_are_not_impossible(detector):
    """Somebody at the border of Kocaeli and İstanbul is in both within minutes."""
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    steps = [("Kocaeli", now), ("İstanbul", now + timedelta(minutes=3))]
    assert _alerts(detector, *steps) == [False, False]


def test_every_neighbour_counts_without_a_minimum_distance(detector, monkeypatch):
    monkeypatch.setattr(detector.settings.fraud, "min_travel_distance_km", 0)
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    steps = [("Kocaeli", now), ("İstanbul", now + timedelta(minutes=3))]
    assert _alerts(detector, *steps) == [False, True]


def test_a_province_in_the_east_is_checked(detector):
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    steps = [("Van", now), ("İzmir", now + timedelta(minutes=30))]
    assert _alerts(detector, *steps) == [False, True]


def test_a_repeated_old_transaction_does_not_replace_the_newer_location(detector):
    old = ("Ankara", "2026-12-01T06:00:00+00:00")
    new = ("Berlin", "2026-12-01T12:00:00+00:00")
    back = ("Ankara", "2026-12-01T12:10:00+00:00")
    assert _alerts(detector, old, new, old, back) == [False, False, False, True]


def test_an_unreadable_time_is_not_checked_and_changes_nothing(detector):
    steps = [
        ("Ankara", "2026-12-01T12:00:00+00:00"),
        ("Berlin", "yesterday"),
        ("Berlin", 1796126400),
        ("Ankara", "2026-12-01T12:10:00+00:00"),
    ]
    assert _alerts(detector, *steps) == [False] * 4


def test_a_location_from_the_future_does_not_block_the_next_ones(detector):
    now = datetime.now(timezone.utc)
    _alerts(
        detector, ("Ankara", (now + timedelta(days=30)).isoformat()), ("Berlin", now.isoformat())
    )
    assert detector._redis_client.get_last_location(IBAN).city == "Berlin"


def test_a_transaction_without_a_time_happened_now(detector):
    now = datetime.now(timezone.utc).isoformat()
    assert _alerts(detector, ("Ankara", now), ("Berlin", None)) == [False, True]


def test_a_transaction_that_is_read_again_raises_the_same_alert(detector):
    """After a crash Kafka delivers it again, and its city is already the last location."""
    tx = {"sender_iban": IBAN, "sender_city": "Ankara", "timestamp": "2026-12-01T12:00:00"}
    detector._check_impossible_travel({**tx, "transaction_id": "T-1"})
    berlin = {"transaction_id": "T-2", "sender_city": "Berlin", "timestamp": "2026-12-01T12:10:00"}
    first, second, third = (detector._check_impossible_travel({**tx, **berlin}) for _ in range(3))
    assert first.evidence == second.evidence == third.evidence
    assert first.evidence["from_city"] == "Ankara"
