# =============================================================================
# SentinelFlow - Alert Writer Service
# =============================================================================
"""
Centralized alert persistence service.

Writes alerts to:
1. PostgreSQL (primary store)
2. Kafka (event streaming)
3. WebSocket broadcast (optional)

Features:
- Idempotent writes (no duplicates)
- Metrics collection
"""

from __future__ import annotations

import json
import os
import time
from collections import deque
from typing import TYPE_CHECKING, Any, Callable

from loguru import logger
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError

from sentinelflow.contracts import (
    Alert,
    AlertCreate,
    FraudType,
    Severity,
)
from sentinelflow.contracts.alert import Evidence
from sentinelflow.database.models import AlertModel

# The database does not answer. Any other error would only happen again.
_UNAVAILABLE = (InterfaceError, OperationalError, TimeoutError, ConnectionError)

# Alerts kept while the database does not answer, and the pause between attempts.
MAX_UNSAVED = 10_000
RETRY_SECONDS = 10.0

if TYPE_CHECKING:
    from confluent_kafka import Producer
    from sqlalchemy.orm import Session, sessionmaker


class AlertWriter:
    """
    Service for persisting alerts to database and Kafka.

    Usage:
        writer = AlertWriter()
        writer.init_postgres()  # Call once at startup

        # In detector loop:
        alert = writer.write(alert_data)
    """

    def __init__(
        self,
        *,
        enable_postgres: bool = True,
        enable_kafka: bool = True,
        kafka_topic: str = "alerts",
        kafka_servers: str | None = None,
    ):
        """
        Initialize alert writer.

        Args:
            enable_postgres: Enable PostgreSQL writes
            enable_kafka: Enable Kafka publishing
            kafka_topic: Kafka topic for alerts
            kafka_servers: Kafka bootstrap servers
        """
        self._enable_postgres = enable_postgres
        self._enable_kafka = enable_kafka
        self._kafka_topic = kafka_topic
        self._kafka_servers = kafka_servers or os.getenv(
            "KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"
        )

        self._db_session_factory: sessionmaker[Session] | None = None
        self._kafka_producer: Producer | None = None

        # Metrics
        self._alerts_written = 0
        self._errors = 0

        # Alerts that wait for the database, oldest first, and how to announce them
        self._unsaved: deque[tuple[Alert, Callable[[Alert], None]]] = deque()
        self._next_attempt = 0.0

        # Callbacks for WebSocket broadcast
        self._broadcast_callbacks: list[Callable[[Alert], None]] = []

    # =========================================================================
    # Initialization
    # =========================================================================

    def init_postgres(self) -> bool:
        """Initialize PostgreSQL connection and ensure tables exist."""
        if not self._enable_postgres:
            return True

        from sentinelflow.database.migrate import SchemaError
        from sentinelflow.database.postgres import get_session_factory, init_db

        try:
            init_db()

            # Get session factory
            self._db_session_factory = get_session_factory()

            logger.info("AlertWriter: PostgreSQL initialized")
            return True

        except SchemaError:
            raise  # stop, instead of running on without storing alerts
        except Exception as e:
            logger.error(f"AlertWriter: PostgreSQL init failed: {e}")
            self._enable_postgres = False
            return False

    def init_kafka(self) -> bool:
        """Initialize Kafka producer."""
        if not self._enable_kafka:
            return True

        try:
            from confluent_kafka import Producer

            config = {
                "bootstrap.servers": self._kafka_servers,
                "client.id": "sentinelflow-alert-writer",
                "acks": "all",
                "retries": 3,
                "linger.ms": 5,
                "compression.type": "snappy",
            }

            self._kafka_producer = Producer(config)

            logger.info(f"AlertWriter: Kafka producer ready for {self._kafka_topic}")
            return True

        except Exception as e:
            logger.error(f"AlertWriter: Kafka init failed: {e}")
            self._enable_kafka = False
            return False

    def add_broadcast_callback(self, callback: Callable[[Alert], None]) -> None:
        """Add callback for WebSocket broadcast."""
        self._broadcast_callbacks.append(callback)

    # =========================================================================
    # Write Operations
    # =========================================================================

    def write(
        self,
        alert_data: AlertCreate | dict[str, Any],
        *,
        tx_data: dict[str, Any] | None = None,
        announce: Callable[[Alert], None] | None = None,
    ) -> Alert | None:
        """
        Write alert to PostgreSQL, then announce it on Kafka.

        Args:
            alert_data: Alert data to persist
            tx_data: Original transaction data (for context)
            announce: Called instead of the writer's own Kafka message and callbacks

        Returns:
            The alert, or None if it cannot be stored. While the database does not
            answer, the alert is kept and stored by ``save_waiting`` under the
            returned id. It is announced after that: a reader of the announcement
            looks the alert up in the database.
        """
        announce = announce or self._announce
        start_time = time.perf_counter()

        # Convert to AlertCreate if dict
        if isinstance(alert_data, dict):
            alert_data = AlertCreate(**alert_data)

        alert: Alert | None = None
        waits = False

        # Step 1: Write to PostgreSQL (idempotent)
        if self._enable_postgres and self._db_session_factory:
            new = Alert.from_create(alert_data)
            if self._unsaved:
                # Trying now would hold up the detector for every alert of an outage.
                alert, waits = self._keep(new, announce), True
            else:
                try:
                    alert = self._write_to_postgres(new)
                except _UNAVAILABLE as e:
                    logger.error(f"AlertWriter: database not available, alert kept: {e}")
                    self._errors += 1
                    alert, waits = self._keep(new, announce), True
                except Exception as e:
                    logger.error(f"AlertWriter: Postgres write failed: {e}")
                    self._errors += 1
        else:
            # Create alert without DB (for testing/degraded mode)
            alert = Alert.from_create(alert_data)

        # Step 2: Announce it
        if alert and not waits:
            announce(alert)

        elapsed = (time.perf_counter() - start_time) * 1000

        if alert:
            self._alerts_written += 1
            logger.info(
                f"Alert written: {alert.alert_id} | {alert.fraud_type} | "
                f"{alert.severity} | {elapsed:.1f}ms"
            )

        return alert

    def _announce(self, alert: Alert) -> None:
        """Publish to Kafka and broadcast to the WebSocket callbacks."""
        if self._enable_kafka and self._kafka_producer:
            try:
                self._publish_to_kafka(alert)
            except Exception as e:
                logger.error(f"AlertWriter: Kafka publish failed: {e}")
                self._errors += 1

        for callback in self._broadcast_callbacks:
            try:
                callback(alert)
            except Exception as e:
                logger.error(f"AlertWriter: Broadcast callback failed: {e}")

    def _keep(self, alert: Alert, announce: Callable[[Alert], None]) -> Alert:
        """Keep an alert until the database answers again."""
        if not self._unsaved:
            self._next_attempt = time.monotonic() + RETRY_SECONDS
        self._unsaved.append((alert, announce))
        if len(self._unsaved) > MAX_UNSAVED:
            dropped, announce_dropped = self._unsaved.popleft()
            logger.error(f"AlertWriter: too many waiting alerts, not stored: {dropped.alert_id}")
            self._errors += 1
            announce_dropped(dropped)  # Kafka at least has it
        return alert

    def save_waiting(self, *, now: bool = False) -> None:
        """Store the alerts that wait for the database, every ``RETRY_SECONDS`` or ``now``."""
        if not self._unsaved or not (now or time.monotonic() >= self._next_attempt):
            return
        saved = 0
        while self._unsaved:
            alert, announce = self._unsaved[0]
            try:
                # The stored one: a transaction that came twice has an alert already.
                alert = self._write_to_postgres(alert)
                saved += 1
            except _UNAVAILABLE as e:
                self._next_attempt = time.monotonic() + RETRY_SECONDS
                logger.warning(f"AlertWriter: {len(self._unsaved)} alerts still wait: {e}")
                break
            except Exception as e:
                logger.error(f"AlertWriter: alert {alert.alert_id} cannot be stored: {e}")
                self._errors += 1
            self._unsaved.popleft()
            announce(alert)
        if saved:
            logger.info(f"AlertWriter: stored {saved} waiting alerts")

    def _write_to_postgres(self, alert: Alert) -> Alert:
        """Write alert to PostgreSQL (idempotent)."""
        from sentinelflow.repository import AlertRepository

        session = self._db_session_factory()
        try:
            repo = AlertRepository(session)
            stored = repo.create(
                AlertCreate(**alert.model_dump(include=set(AlertCreate.model_fields))),
                alert_id=alert.alert_id,
                detected_at=alert.detected_at,
            )
            session.commit()
            return stored
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _publish_to_kafka(self, alert: Alert) -> None:
        """Publish alert to Kafka."""
        from sentinelflow.contracts.alert import AlertKafkaMessage

        message = AlertKafkaMessage(alert=alert)
        value = json.dumps(message.to_kafka_dict()).encode("utf-8")
        key = alert.alert_id.encode("utf-8")

        self._kafka_producer.produce(
            topic=self._kafka_topic,
            key=key,
            value=value,
        )
        self._kafka_producer.poll(0)

    # =========================================================================
    # Batch Operations
    # =========================================================================

    def write_batch(
        self,
        alerts: list[AlertCreate | dict[str, Any]],
    ) -> list[Alert]:
        """Write multiple alerts."""
        results = []
        for alert_data in alerts:
            alert = self.write(alert_data)
            if alert:
                results.append(alert)
        return results

    # =========================================================================
    # Metrics
    # =========================================================================

    @property
    def stats(self) -> dict[str, int]:
        """Get writer statistics."""
        return {
            "alerts_waiting": len(self._unsaved),
            "alerts_written": self._alerts_written,
            "errors": self._errors,
        }

    # =========================================================================
    # Cleanup
    # =========================================================================

    def close(self) -> None:
        """Close connections."""
        self.save_waiting(now=True)
        if self._unsaved:
            logger.error(f"AlertWriter: {len(self._unsaved)} alerts could not be stored")
        while self._unsaved:
            alert, announce = self._unsaved.popleft()
            announce(alert)

        if self._kafka_producer:
            self._kafka_producer.flush(timeout=10)
            self._kafka_producer = None

        logger.info("AlertWriter: Closed")


# =============================================================================
# Helper Functions
# =============================================================================


def create_alert_from_detection(
    fraud_type: FraudType | str,
    severity: Severity | str,
    confidence: float,
    tx_data: dict[str, Any],
    description: str,
    evidence: list[Evidence] | None = None,
    related_transactions: list[str] | None = None,
) -> AlertCreate:
    """
    Create AlertCreate from detection result.

    Convenience function for detector engines.
    """
    ft = fraud_type if isinstance(fraud_type, FraudType) else FraudType(fraud_type)
    sev = severity if isinstance(severity, Severity) else Severity(severity)

    def text(field: str) -> str:
        """Cut to its column: Kafka messages are not length-checked, and an alert
        with a cut name is better than none."""
        length = getattr(AlertModel.__table__.c[field].type, "length", None)
        return str(tx_data.get(field) or "")[:length]

    return AlertCreate(
        fraud_type=ft,
        severity=sev,
        confidence=confidence,
        transaction_id=text("transaction_id"),
        sender_iban=text("sender_iban"),
        sender_name=text("sender_name"),
        sender_city=text("sender_city"),
        receiver_iban=text("receiver_iban"),
        receiver_name=text("receiver_name"),
        receiver_city=text("receiver_city"),
        amount=float(tx_data.get("amount", 0)),
        currency=tx_data.get("currency", "TRY"),
        title=f"{ft.value.replace('_', ' ').title()} Detected",
        description=description,
        evidence=evidence or [],
        related_transactions=related_transactions or [],
    )
