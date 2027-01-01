"""Prometheus metrics of the detector (SF-608), served on ``--metrics-port``."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from prometheus_client import CollectorRegistry, Histogram, start_http_server
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector

if TYPE_CHECKING:
    from .service import FraudDetectorService

PREFIX = "sentinelflow_detector"


class DetectorMetrics(Collector):
    """Reads the detector's own counters when Prometheus asks for them."""

    def __init__(self, detector: FraudDetectorService) -> None:
        self._detector = detector
        # A registry per detector: the global one refuses a second detector.
        self.registry = CollectorRegistry()
        self.registry.register(self)
        self.processing_seconds = Histogram(
            f"{PREFIX}_processing_seconds",
            "Time to run all engines on one transaction and store its alerts",
            registry=self.registry,
        )

    def serve(self, port: int) -> None:
        start_http_server(port, registry=self.registry)

    def collect(self) -> Iterator[Metric]:
        detector, stats = self._detector, self._detector.stats
        writer = detector._alert_writer
        yield CounterMetricFamily(
            f"{PREFIX}_transactions_processed",
            "Transactions read from Kafka",
            value=stats.transactions_processed,
        )
        yield CounterMetricFamily(
            f"{PREFIX}_errors",
            "Unreadable messages, failed engines and failed writes",
            # The writer and the scorer count their failed database writes themselves.
            value=stats.errors
            + (writer.stats["errors"] if writer else 0)
            + detector._scorer.failed_saves,
        )
        alerts = CounterMetricFamily(f"{PREFIX}_alerts", "Alerts raised", labels=["fraud_type"])
        for fraud_type, count in {
            "circular_ring": stats.circular_rings,
            "impossible_travel": stats.impossible_travel,
            "blacklist_keyword": stats.blacklist_hits,
            "ml_model": stats.ml_model_hits,
        }.items():
            alerts.add_metric([fraud_type], count)
        yield alerts
        yield GaugeMetricFamily(
            f"{PREFIX}_alerts_waiting",
            "Alerts that wait for the database",
            value=writer.stats["alerts_waiting"] if writer else 0,
        )
        # The detector runs on without these; nothing else shows that one is missing.
        parts = GaugeMetricFamily(
            f"{PREFIX}_component_up",
            "1 if the component was ready at startup",
            labels=["component"],
        )
        for component, ready in {
            "graph": detector._graph_engine is not None,
            "geo": detector._redis_client is not None,
            "model": detector._scorer.service.is_loaded,
            "database": writer is not None,
        }.items():
            parts.add_metric([component], int(ready))
        yield parts
