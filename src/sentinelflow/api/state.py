# =============================================================================
# SentinelFlow API - Application State
# =============================================================================
"""
Process-wide API state: counters, WebSocket clients and the fraud model
scorer. ``state`` is the single shared instance.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections import OrderedDict

from fastapi import WebSocket
from loguru import logger

from sentinelflow.ml.serving import TransactionScorer, build_scorer

# Alert ids remembered to keep an alert from being broadcast twice.
MAX_BROADCAST_IDS = 10_000

# Time a client has to take an alert.
SEND_TIMEOUT_SECONDS = 5.0


class AppState:
    """Holds application-wide state."""

    def __init__(self) -> None:
        self.start_time = time.time()
        self.transactions_processed = 0
        self.fraud_detected = 0
        self.errors = 0

        # WebSocket connections for real-time alerts
        self.ws_clients: list[WebSocket] = []

        self._broadcast_ids: OrderedDict[str, None] = OrderedDict()

        # Schema and account history are loaded; the database answered when last asked
        self.db_initialized = False
        self.db_answers = True

        # Fraud model + fs-1 account history (ADR 0003 §8-9)
        self.scorer: TransactionScorer = build_scorer()

    def init_database(self) -> bool:
        """Connect to the database and upgrade its schema.

        Without a database the API runs degraded and tries again (``database_watch``).
        A ``SchemaError`` is raised: running on a schema the code does not fit would
        fail request by request.
        """
        from sentinelflow.database.migrate import SchemaError
        from sentinelflow.database.postgres import init_db

        try:
            init_db()
            self.db_initialized = True
            logger.info("Database initialized successfully")
            return True
        except SchemaError:
            raise
        except Exception as e:
            logger.error(f"Database initialization failed: {e}")
            return False

    def load_fraud_model(self) -> bool:
        """Load the fraud model artifact; the API keeps running without it."""
        self.scorer.service.load()
        return self.scorer.service.is_loaded

    async def broadcast_alert(self, alert_data: dict) -> None:
        """Broadcast alert to all WebSocket clients, once per ``alert_id``.

        The same alert can arrive again: Kafka redelivers, and a transaction sent
        to both the API and the detector gets one stored alert.
        """
        alert_id = alert_data.get("alert_id")
        if alert_id:
            if alert_id in self._broadcast_ids:
                return
            self._broadcast_ids[alert_id] = None
            if len(self._broadcast_ids) > MAX_BROADCAST_IDS:
                self._broadcast_ids.popitem(last=False)

        message = json.dumps(alert_data, ensure_ascii=False, default=str)
        await asyncio.gather(*(self._send(ws, message) for ws in self.ws_clients))

    async def _send(self, ws: WebSocket, message: str) -> None:
        """Send to one client; drop it if it is gone or does not read.

        A client that stops reading (a laptop that went to sleep) must not hold
        up the other clients or the transaction that raised the alert.
        """
        try:
            await asyncio.wait_for(ws.send_text(message), SEND_TIMEOUT_SECONDS)
            return
        except asyncio.TimeoutError:
            logger.warning("WebSocket client does not read its alerts, disconnected")
        except Exception as e:
            logger.debug(f"WebSocket client is gone: {e!r}")
        if ws in self.ws_clients:
            self.ws_clients.remove(ws)
        # Its page reconnects and reloads the list. If even the close does not get
        # through, the server's ping timeout ends the connection.
        with contextlib.suppress(Exception):
            await asyncio.wait_for(ws.close(1013), 1)


# Module-level state
state = AppState()
