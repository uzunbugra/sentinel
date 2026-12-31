# =============================================================================
# SentinelFlow API - Application State
# =============================================================================
"""
Process-wide API state: counters, WebSocket clients and the fraud model
scorer. ``state`` is the single shared instance.
"""

from __future__ import annotations

import json
import time
from collections import OrderedDict

from fastapi import WebSocket
from loguru import logger

from sentinelflow.ml.serving import TransactionScorer, build_scorer

# Alert ids remembered to keep an alert from being broadcast twice.
MAX_BROADCAST_IDS = 10_000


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

        # Database initialized flag
        self.db_initialized = False

        # Fraud model + fs-1 account history (ADR 0003 §8-9)
        self.scorer: TransactionScorer = build_scorer()

    def init_database(self) -> bool:
        """Connect to the database and upgrade its schema.

        Without a database the API runs degraded. A ``SchemaError`` is raised:
        running on a schema the code does not fit would fail request by request.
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

        disconnected: list[WebSocket] = []
        message = json.dumps(alert_data, ensure_ascii=False, default=str)

        # A copy: clients come and go while a send is awaited.
        for ws in list(self.ws_clients):
            try:
                await ws.send_text(message)
            except Exception:
                disconnected.append(ws)

        for ws in disconnected:
            if ws in self.ws_clients:
                self.ws_clients.remove(ws)


# Module-level state
state = AppState()
