# =============================================================================
# SentinelFlow - Fraud Detector Service (The Brain)
# =============================================================================
"""
The core fraud detection service that processes transactions in real-time.

Consumes transactions from Kafka, orchestrates the detection engines from the
sibling modules (graph, geo, blacklist, fraud model) and publishes alerts.

Architecture:
    [Kafka: transactions] → [Detector Service] → [Kafka: alerts]
                                    ↓
                            [Neo4j + Redis + PostgreSQL]
"""

from __future__ import annotations

import time

from confluent_kafka import Consumer, Producer
from loguru import logger
from rich.console import Console

from sentinelflow.config import get_settings
from sentinelflow.ml.serving import TransactionScorer, build_scorer
from sentinelflow.processor.graph_engine import GraphEngine
from sentinelflow.processor.redis_geo import RedisGeoClient
from sentinelflow.repository.transaction_repository import persist_history

from .metrics import DetectorMetrics
from .runtime import RuntimeMixin
from .types import DetectorStats

# Neo4j and Redis may be starting when the detector does: after a restart of the
# computer Docker starts all containers at once, whatever ``depends_on`` says.
STARTUP_WAIT_SECONDS = 60.0
STARTUP_RETRY_SECONDS = 5.0
# After that the detector works without them and keeps trying.
RETRY_SECONDS = 30.0


class FraudDetectorService(RuntimeMixin):
    """
    The main fraud detection service.

    Consumes transactions from Kafka, runs multiple fraud detection engines,
    and publishes alerts to a separate Kafka topic.

    Fraud Detection Engines:
    1. Graph Analysis (Neo4j) - Circular transaction rings
    2. Geo Analysis (Redis) - Impossible travel detection
    3. NLP Analysis - Blacklisted keyword detection
    4. Fraud model (the same LightGBM artifact and fs-1 history as the API)

    Example:
        detector = FraudDetectorService()
        detector.start()  # Runs until interrupted
    """

    def __init__(
        self,
        kafka_servers: str | None = None,
        kafka_topic_in: str | None = None,
        kafka_topic_out: str | None = None,
        consumer_group: str = "sentinelflow-detectors",
        scorer: TransactionScorer | None = None,
    ) -> None:
        """
        Initialize the fraud detector service.

        Args:
            kafka_servers: Kafka bootstrap servers
            kafka_topic_in: Topic to consume transactions from (default: from config)
            kafka_topic_out: Topic to publish alerts to (default: from config)
            consumer_group: Kafka consumer group ID
            scorer: Fraud model scorer (default: ``build_scorer()``)
        """
        self.settings = get_settings()

        # Kafka configuration
        self.kafka_servers = kafka_servers or self.settings.kafka.bootstrap_servers
        self.topic_in = kafka_topic_in or self.settings.kafka.topic_transactions
        self.topic_out = kafka_topic_out or self.settings.kafka.topic_alerts
        self.consumer_group = consumer_group

        # Statistics
        self.stats = DetectorStats()

        # Control flags
        self._running = False
        self._consumer: Consumer | None = None
        self._producer: Producer | None = None

        # Detection engines (initialized lazily)
        self._graph_engine: GraphEngine | None = None
        self._redis_client: RedisGeoClient | None = None
        self._last_attempt = 0.0
        # Connected once ("graph", "geo") but gone since; the client reconnects by itself
        self._unreachable: set[str] = set()

        # Fraud model (ADR 0003 §8): same artifact and feature set as the API.
        # In a Kafka deployment the detector is the only ingestion path, so it
        # records the account history (§4).
        self._scorer: TransactionScorer = scorer if scorer is not None else build_scorer()

        # Console for rich output
        self.console = Console()

        # Alert writer for PostgreSQL persistence
        self._alert_writer = None
        self._enable_postgres = True

        self.metrics = DetectorMetrics(self)

        logger.info("FraudDetectorService initialized")

    # =========================================================================
    # Connection Management
    # =========================================================================

    def _init_kafka_consumer(self) -> None:
        """Initialize Kafka consumer."""
        config = {
            "bootstrap.servers": self.kafka_servers,
            "group.id": self.consumer_group,
            "auto.offset.reset": "latest",
            "enable.auto.commit": True,
            "auto.commit.interval.ms": 5000,
            "session.timeout.ms": 30000,
            "max.poll.interval.ms": 300000,
        }

        self._consumer = Consumer(config)
        self._consumer.subscribe([self.topic_in])
        logger.info(f"Kafka consumer subscribed to: {self.topic_in}")

    def _init_kafka_producer(self) -> None:
        """Initialize Kafka producer for alerts."""
        config = {
            "bootstrap.servers": self.kafka_servers,
            "client.id": "sentinelflow-detector",
            "acks": "all",
            "retries": 3,
            "linger.ms": 5,
            "compression.type": "snappy",
        }

        self._producer = Producer(config)
        logger.info(f"Kafka producer ready for: {self.topic_out}")

    def _init_fraud_model(self) -> None:
        """Load the fraud model; without it the other engines keep running."""
        service = self._scorer.service
        service.load()
        if service.is_loaded and service.metadata is not None:
            logger.info(f"Fraud model loaded: {service.metadata.model_version}")
        else:
            logger.warning(
                f"Fraud model not loaded ({service.status.value}): {service.error}. "
                "ML detection is disabled; no score is produced without a valid model."
            )

    def _init_services(self) -> None:
        """Connect to PostgreSQL, Neo4j and Redis; wait for those that are still starting.

        For PostgreSQL as long as it takes: without it no alert is stored, and Kafka
        keeps the transactions meanwhile.
        """
        start = time.monotonic()
        while self._running:
            if self._alert_writer is None:
                self._init_alert_writer()
            self._connect_engines()
            waited = time.monotonic() - start >= STARTUP_WAIT_SECONDS
            engines = self._graph_engine is not None and self._redis_client is not None
            if (self._alert_writer or not self._enable_postgres) and (engines or waited):
                return
            time.sleep(STARTUP_RETRY_SECONDS)

    def _connect_engines(self) -> None:
        """Connect to Neo4j and Redis if they are missing."""
        self._last_attempt = time.monotonic()
        if self._graph_engine is None:
            self._init_graph_engine()
        if self._redis_client is None:
            self._init_redis_client()

    def _retry_engines(self) -> None:
        """Between two transactions: try again to connect to what is missing."""
        missing = self._graph_engine is None or self._redis_client is None
        if not (missing or self._unreachable):
            return
        if time.monotonic() - self._last_attempt >= RETRY_SECONDS:
            self._connect_engines()
            if (
                "graph" in self._unreachable
                and self._graph_engine
                and self._graph_engine.is_connected
            ):
                self._unreachable.discard("graph")
            if (
                "geo" in self._unreachable
                and self._redis_client
                and self._redis_client.is_connected
            ):
                self._unreachable.discard("geo")

    def _init_history(self) -> None:
        """Load the stored account history; needs PostgreSQL (``_init_alert_writer``)."""
        if self._alert_writer is None:
            logger.warning("No PostgreSQL: the account history starts empty and is not stored")
            return
        persist_history(self._scorer)

    def _init_graph_engine(self) -> None:
        """Initialize Neo4j graph engine."""
        engine = None
        try:
            engine = GraphEngine()
            engine.setup_constraints()
            self._graph_engine = engine
            logger.info("Neo4j GraphEngine connected")
        except Exception as e:
            logger.error(f"Failed to connect to Neo4j: {e}")
            logger.warning("No money ring detection until Neo4j answers")
            if engine is not None:
                engine.close()

    def _init_redis_client(self) -> None:
        """Initialize Redis geo client."""
        try:
            self._redis_client = RedisGeoClient()
            logger.info("Redis GeoClient connected")
        except Exception as e:
            logger.error(f"Failed to connect to Redis: {e}")
            logger.warning("No impossible travel detection until Redis answers")
            self._redis_client = None

    def _init_alert_writer(self) -> None:
        """Initialize alert writer for PostgreSQL persistence."""
        if not self._enable_postgres:
            logger.info("PostgreSQL persistence disabled")
            return

        from sentinelflow.database.migrate import SchemaError
        from sentinelflow.database.postgres import get_database_url

        try:
            from sentinelflow.processor.alert_writer import AlertWriter

            self._alert_writer = AlertWriter(
                enable_postgres=True,
                enable_kafka=False,  # We handle Kafka separately
                kafka_topic=self.topic_out,
                kafka_servers=self.kafka_servers,
            )

            if self._alert_writer.init_postgres():
                logger.info("Alert writer initialized with PostgreSQL")
                return

        except SchemaError:
            raise  # stop, instead of running on without storing alerts
        except Exception as e:
            logger.error(f"Failed to initialize alert writer: {e}")

        self._alert_writer = None
        try:
            get_database_url()
            logger.warning("No transactions are read until PostgreSQL answers")
        except ValueError:  # not configured: nothing to wait for
            logger.warning("Alerts are not stored: PostgreSQL is not configured")
            self._enable_postgres = False

    def _close_connections(self) -> None:
        """Close all connections gracefully."""
        if self._consumer:
            self._consumer.close()
            self._consumer = None

        if self._producer:
            self._producer.flush(timeout=10)
            self._producer = None

        if self._graph_engine:
            self._graph_engine.close()
            self._graph_engine = None

        if self._redis_client:
            self._redis_client.close()
            self._redis_client = None

        logger.info("All connections closed")
