# =============================================================================
# SentinelFlow API - Detector Alerts for the Live Stream
# =============================================================================
"""Kafka ``alerts`` topic → ``/ws/alerts``.

The detector is a separate process: it stores its alerts in PostgreSQL and
announces them on Kafka. A background thread reads those announcements and
broadcasts the *stored* alert, so WebSocket clients get the same payload as for
an alert of ``POST /api/v1/transactions`` and never one that is not in the list.

Kafka is optional. The client reconnects on its own, so the API starts without
a broker and the stream picks up when one appears. An empty
``KAFKA_BOOTSTRAP_SERVERS`` turns the reader off.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from typing import Any
from uuid import uuid4

from confluent_kafka import Consumer, KafkaError
from loguru import logger

from sentinelflow.api.state import AppState, state
from sentinelflow.config import get_settings
from sentinelflow.database.postgres import get_session
from sentinelflow.repository import AlertRepository

POLL_SECONDS = 0.5
BROADCAST_TIMEOUT_SECONDS = 30.0

# librdkafka logs every failed connection attempt; ``_on_error`` reports an
# outage once instead.
_kafka_logger = logging.getLogger("sentinelflow.kafka.alert_stream")
_kafka_logger.addHandler(logging.NullHandler())
_kafka_logger.propagate = False


def _alert_id(value: bytes | None) -> str | None:
    """Alert id of a detector message or an ``AlertKafkaMessage`` envelope."""
    try:
        data = json.loads(value or b"")
    except ValueError:
        return None
    if isinstance(data, dict) and isinstance(data.get("alert"), dict):
        data = data["alert"]
    alert_id = data.get("alert_id") if isinstance(data, dict) else None
    return alert_id if isinstance(alert_id, str) and alert_id else None


def _stored_alert(alert_id: str) -> dict[str, Any] | None:
    session = get_session()
    try:
        alert = AlertRepository(session).get_by_id(alert_id)
        return alert.model_dump(mode="json") if alert else None
    finally:
        session.close()


class AlertStream:
    """Background reader that forwards detector alerts to WebSocket clients."""

    def __init__(self, servers: str, topic: str, app_state: AppState = state) -> None:
        self._servers = servers
        self._topic = topic
        self._state = app_state
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._down = False

    def start(self) -> None:
        """Start the reader thread; call from the API's event loop."""
        loop = asyncio.get_running_loop()
        self._thread = threading.Thread(
            target=self._run, args=(loop,), name="alert-stream", daemon=True
        )
        self._thread.start()

    async def stop(self) -> None:
        """Stop the reader; the loop stays free so a pending broadcast can finish."""
        self._stop.set()
        if self._thread is not None:
            await asyncio.to_thread(self._thread.join, 10)
            self._thread = None

    def _consumer(self) -> Consumer:
        return Consumer(
            {
                "bootstrap.servers": self._servers,
                # Own group per process: every API instance has its own clients
                # and needs every alert. Nothing is committed; after a restart
                # the stream continues with new alerts (the list has the rest).
                "group.id": f"sentinelflow-api-live-{uuid4().hex}",
                "enable.auto.commit": False,
                "auto.offset.reset": "latest",
                # Notice a topic that is created after the API started.
                "topic.metadata.refresh.interval.ms": 10000,
                "error_cb": self._on_error,
            },
            logger=_kafka_logger,
        )

    def _run(self, loop: asyncio.AbstractEventLoop) -> None:
        try:
            consumer = self._consumer()
            consumer.subscribe([self._topic], on_assign=self._on_assign)
        except Exception as e:
            logger.error(f"Live detector alerts are off, Kafka client failed: {e}")
            return

        try:
            while not self._stop.is_set():
                message = consumer.poll(POLL_SECONDS)
                if message is None:
                    continue
                if message.error():
                    logger.debug(f"Kafka alerts: {message.error()}")
                    continue
                try:
                    self._forward(message.value(), loop)
                except Exception as e:
                    # One bad alert must not end the stream; it is still in the list.
                    logger.error(f"Could not broadcast a detector alert: {e!r}")
        finally:
            consumer.close()

    def _forward(self, value: bytes | None, loop: asyncio.AbstractEventLoop) -> None:
        alert_id = _alert_id(value)
        if alert_id is None:
            logger.warning("Kafka alerts: message without an alert_id skipped")
            return
        alert = _stored_alert(alert_id)
        if alert is None:
            logger.warning(f"Kafka alerts: {alert_id} is not in the database, skipped")
            return
        future = asyncio.run_coroutine_threadsafe(self._state.broadcast_alert(alert), loop)
        future.result(BROADCAST_TIMEOUT_SECONDS)

    def _on_error(self, error: KafkaError) -> None:
        if not self._down:
            self._down = True
            logger.warning(f"Kafka is not reachable, live detector alerts are paused: {error}")

    def _on_assign(self, _consumer: Consumer, partitions: list[Any]) -> None:
        if partitions:
            self._down = False
            logger.info(f"Live detector alerts: reading Kafka topic '{self._topic}'")


def create_alert_stream() -> AlertStream | None:
    """Reader for the configured broker, or ``None`` when Kafka is not configured."""
    kafka = get_settings().kafka
    if not kafka.bootstrap_servers.strip():
        logger.info("KAFKA_BOOTSTRAP_SERVERS is empty: no live detector alerts")
        return None
    return AlertStream(kafka.bootstrap_servers, kafka.topic_alerts)
