"""What the detector's mixins share; ``FraudDetectorService`` sets and defines it.

Only for type checking: at runtime this class is empty.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from confluent_kafka import Consumer, Message, Producer
    from rich.console import Console

    from sentinelflow.config.settings import Settings
    from sentinelflow.ml.serving import TransactionScorer
    from sentinelflow.processor.alert_writer import AlertWriter
    from sentinelflow.processor.graph_engine import GraphEngine
    from sentinelflow.processor.redis_geo import RedisGeoClient

    from .metrics import DetectorMetrics
    from .types import DetectorStats


class DetectorBase:
    """State and connection methods of the detector service."""

    if TYPE_CHECKING:
        settings: Settings
        kafka_servers: str
        topic_in: str
        topic_out: str
        consumer_group: str
        stats: DetectorStats
        metrics: DetectorMetrics
        console: Console

        _running: bool
        _consumer: Consumer | None
        _held: Message | None
        _scored_id: str
        _producer: Producer | None
        _graph_engine: GraphEngine | None
        _redis_client: RedisGeoClient | None
        _scorer: TransactionScorer
        _alert_writer: AlertWriter | None
        _enable_postgres: bool

        def _init_kafka_consumer(self) -> None: ...
        def _init_kafka_producer(self) -> None: ...
        def _init_graph_engine(self) -> None: ...
        def _init_redis_client(self) -> None: ...
        def _init_alert_writer(self) -> None: ...
        def _init_history(self) -> None: ...
        def _init_fraud_model(self) -> None: ...
        def _close_connections(self) -> None: ...
        def _release_held(self, *, now: bool = False) -> None: ...
