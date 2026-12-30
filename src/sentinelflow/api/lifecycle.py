# =============================================================================
# SentinelFlow API - Lifecycle
# =============================================================================
"""Startup/shutdown: fail-fast secret check, database, fraud model, detector alerts."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from loguru import logger

from sentinelflow.api.alert_stream import create_alert_stream
from sentinelflow.api.state import state


@asynccontextmanager
async def lifespan(app: FastAPI):
    """App startup/shutdown lifecycle."""
    logger.info("SentinelFlow API starting...")

    # Fail fast on missing secrets (no silent defaults): the app refuses to
    # start without a JWT signing key. See .env.example for required values.
    from sentinelflow.auth.config import auth_config

    auth_config.ensure_ready()

    # Initialize database
    state.init_database()

    # Load the fraud model; without it the API runs degraded (ADR 0003 §9)
    state.load_fraud_model()

    # Detector alerts for /ws/alerts; keeps retrying in the background without Kafka
    alert_stream = create_alert_stream()
    if alert_stream is not None:
        alert_stream.start()

    yield

    if alert_stream is not None:
        await alert_stream.stop()
    logger.info("SentinelFlow API shutting down...")
