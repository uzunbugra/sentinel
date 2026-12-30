# =============================================================================
# SentinelFlow API - WebSocket Alert Stream
# =============================================================================
"""``/ws/alerts``: live alert stream (alerts are pushed via ``state.broadcast_alert``).

Browsers cannot set headers on a WebSocket, and a token in the URL would end up
in proxy logs, so the client authenticates with its first message::

    {"type": "auth", "token": "<access token>"}

Only then does the connection join ``state.ws_clients`` and receive alerts. The
server closes it when the token expires or the account is no longer active.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from loguru import logger

from sentinelflow.api.state import state
from sentinelflow.auth.service import AuthService
from sentinelflow.database.postgres import get_session

router = APIRouter()

# Close codes in the private range (4000-4999); the web client reads them.
WS_CLOSE_UNAUTHORIZED = 4401  # missing, invalid or expired token: renew it first
WS_CLOSE_AUTH_TIMEOUT = 4408  # no auth message in time: reconnecting is enough

AUTH_TIMEOUT_SECONDS = 10.0
# How often an open connection checks that its account is still active.
ACCOUNT_CHECK_SECONDS = 60.0


def _token_expiry(token: str) -> float | None:
    """Expiry (epoch seconds) of an access token of an active user, else ``None``.

    Uses its own short session: a request-scoped one would keep a pooled
    database connection busy for as long as the WebSocket stays open.
    """
    session = get_session()
    try:
        service = AuthService(session)
        payload = service.validate_token(token)
        if payload is None or service.get_user_from_token(token) is None:
            return None
        return float(payload.exp)
    finally:
        session.close()


def _token_from(message: str | None) -> str | None:
    """Token of an ``auth`` message, ``None`` for anything else."""
    try:
        data = json.loads(message or "")
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("type") != "auth":
        return None
    token = data.get("token")
    return token if isinstance(token, str) and token else None


async def _receive_text(websocket: WebSocket) -> str | None:
    """Next text frame (``None`` for a binary one)."""
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code") or 1000)
    return message.get("text")


async def _authenticate(websocket: WebSocket) -> tuple[str, float] | None:
    """Wait for the auth message; closes the socket and returns ``None`` on failure."""
    try:
        message = await asyncio.wait_for(_receive_text(websocket), AUTH_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        await websocket.close(WS_CLOSE_AUTH_TIMEOUT, "Authentication timeout")
        return None

    token = _token_from(message)
    expires_at = await run_in_threadpool(_token_expiry, token) if token else None
    if token is None or expires_at is None:
        await websocket.close(WS_CLOSE_UNAUTHORIZED, "Invalid or missing token")
        return None
    return token, expires_at


async def _serve(websocket: WebSocket, token: str, expires_at: float) -> None:
    """Answer pings until the client leaves or its token stops being valid."""
    next_check = time.time() + ACCOUNT_CHECK_SECONDS
    receiving = asyncio.ensure_future(_receive_text(websocket))
    try:
        while True:
            # The pending receive survives the timeout, so no frame is lost.
            timeout = max(0.0, min(expires_at, next_check) - time.time())
            done, _ = await asyncio.wait({receiving}, timeout=timeout)

            now = time.time()
            if now >= expires_at:
                await websocket.close(WS_CLOSE_UNAUTHORIZED, "Token expired")
                return
            if now >= next_check:
                if await run_in_threadpool(_token_expiry, token) is None:
                    await websocket.close(WS_CLOSE_UNAUTHORIZED, "Session is no longer valid")
                    return
                next_check = time.time() + ACCOUNT_CHECK_SECONDS

            if done:
                if receiving.result() == "ping":
                    await websocket.send_json({"type": "pong"})
                receiving = asyncio.ensure_future(_receive_text(websocket))
    finally:
        receiving.cancel()
        # Collect the result so an abandoned disconnect is not reported as an
        # exception that was never retrieved.
        await asyncio.gather(receiving, return_exceptions=True)


@router.websocket("/ws/alerts")
async def websocket_alerts(websocket: WebSocket):
    """
    WebSocket endpoint for real-time fraud alert streaming.

    Any active account (viewer and up) may listen, after sending its token.
    """
    await websocket.accept()

    try:
        authenticated = await _authenticate(websocket)
        if authenticated is None:
            logger.info("WebSocket client rejected: not authenticated")
            return

        await websocket.send_json(
            {
                "type": "connection",
                "message": "Connected to SentinelFlow alert stream",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        state.ws_clients.append(websocket)
        logger.info(f"WebSocket client connected (total: {len(state.ws_clients)})")

        await _serve(websocket, *authenticated)

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        try:
            await websocket.close(1011)
        except Exception:
            logger.debug("WebSocket was already closed")
    finally:
        if websocket in state.ws_clients:
            state.ws_clients.remove(websocket)
