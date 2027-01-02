"""The settings of ``.env.example`` reach the code that they name."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from sentinelflow.config.settings import get_settings


@pytest.fixture()
def env(monkeypatch, tmp_path):
    """Set variables as an ``.env`` file would, away from the real one."""
    monkeypatch.chdir(tmp_path)

    def _env(**values: str) -> None:
        (tmp_path / ".env").write_text("".join(f"{k}={v}\n" for k, v in values.items()))
        get_settings.cache_clear()

    yield _env
    get_settings.cache_clear()


@pytest.mark.parametrize("name", ["POSTGRES_PASSWORD", "NEO4J_PASSWORD", "JWT_SECRET_KEY"])
def test_a_copied_example_has_no_usable_secret(name) -> None:
    """Empty, so that compose and the app name what is missing instead of using a known value."""
    example = Path(__file__).parents[1] / ".env.example"
    lines = example.read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith(f"{name}=")] == [f"{name}="]


def test_detector_uses_the_ring_length_and_topics(env, tmp_path) -> None:
    from sentinelflow.ml.serving import build_scorer
    from sentinelflow.processor.detector import FraudDetectorService

    env(
        CIRCULAR_TRANSACTION_MIN_DEPTH="4",
        CIRCULAR_TRANSACTION_MAX_DEPTH="7",
        KAFKA_TOPIC_TRANSACTIONS="tx-in",
        KAFKA_TOPIC_ALERTS="alerts-out",
        KAFKA_CONSUMER_GROUP="removed-setting",  # still in older .env files
    )
    asked: list[dict] = []

    class Graph:
        def add_transaction(self, _tx) -> None:
            pass

        def detect_fraud_rings(self, **kwargs) -> list:
            asked.append(kwargs)
            return []

    detector = FraudDetectorService(scorer=build_scorer(tmp_path))
    detector._graph_engine = Graph()
    detector._check_circular_ring({"transaction_id": "T1", "sender_iban": "A"})

    assert (detector.topic_in, detector.topic_out) == ("tx-in", "alerts-out")
    assert (asked[0]["min_hops"], asked[0]["max_hops"]) == (4, 7)


def test_redis_uses_the_database_number(env, monkeypatch) -> None:
    from sentinelflow.processor.redis_geo import RedisGeoClient

    env(REDIS_DB="3")
    monkeypatch.setattr(RedisGeoClient, "_connect", lambda self: None)
    assert RedisGeoClient()._db == 3
    assert RedisGeoClient(db=0)._db == 0


def test_api_logs_from_the_configured_level(env, capsys) -> None:
    from loguru import logger

    from sentinelflow.api.lifecycle import configure_logging

    env(LOG_LEVEL="warning")
    try:
        configure_logging()
        logger.info("quiet")
        logger.warning("loud")
        err = capsys.readouterr().err
        assert "loud" in err and "quiet" not in err
    finally:
        logger.remove()
        logger.add(sys.__stderr__)


def test_generator_settings_are_the_defaults(env, monkeypatch) -> None:
    from sentinelflow.generator.main import parse_args

    env(GENERATOR_BATCH_SIZE="7", GENERATOR_FRAUD_RATIO="0.5")
    monkeypatch.setattr(sys, "argv", ["sentinelflow-generate"])
    args = parse_args()
    assert (args.batch_size, args.fraud_ratio) == (7, 0.5)

    monkeypatch.setattr(sys, "argv", ["sentinelflow-generate", "--batch-size", "9"])
    assert parse_args().batch_size == 9
