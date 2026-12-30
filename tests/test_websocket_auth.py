# SentinelFlow - WebSocket Authentication Tests (SF-601)
#
# /ws/alerts streams names, IBANs and amounts: nothing but a valid access token
# of an active account, sent as the first message, may open the stream.

import json
import time
from datetime import timedelta

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from sentinelflow.api import websocket as ws_module
from sentinelflow.api.app import app
from sentinelflow.api.state import state
from sentinelflow.auth.config import AuthSettings
from sentinelflow.auth.service import AuthService
from sentinelflow.contracts import UserCreate, UserRole
from sentinelflow.database.models import UserModel

UNAUTHORIZED = ws_module.WS_CLOSE_UNAUTHORIZED
ALERT = {"alert_id": "ALT-1", "sender_iban": "TR00"}


@pytest.fixture()
def viewer(monkeypatch):
    """(session, viewer account) on an in-memory database the endpoint reads."""
    from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler

    monkeypatch.setattr(
        SQLiteTypeCompiler,
        "visit_JSONB",
        lambda self, type_, **kw: self.visit_JSON(type_, **kw),
        raising=False,
    )
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    UserModel.__table__.create(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(ws_module, "get_session", factory)

    session = factory()
    service = AuthService(session)
    service.register(
        UserCreate(
            username="viewer1",
            email="viewer@example.com",
            password="Viewer123",
            full_name="View User",
            role=UserRole.VIEWER,
        )
    )
    session.commit()
    yield session, service._get_user_by_username("viewer1")
    session.close()


def _token(viewer) -> str:
    session, user = viewer
    return AuthService(session)._create_access_token(user)


def _disable(viewer) -> None:
    session, user = viewer
    user.status = "inactive"
    session.commit()


def _connect():
    return TestClient(app).websocket_connect("/ws/alerts")


def _auth(token) -> str:
    return json.dumps({"type": "auth", "token": token})


def _assert_closed(ws, code: int) -> None:
    """The next frame is the close, so no alert was sent before it."""
    with pytest.raises(WebSocketDisconnect) as closed:
        ws.receive_json()
    assert closed.value.code == code


def test_valid_viewer_receives_alerts_and_pongs(viewer):
    with _connect() as ws:
        ws.send_text(_auth(_token(viewer)))
        assert ws.receive_json()["type"] == "connection"
        ws.send_text("ping")
        assert ws.receive_json() == {"type": "pong"}
        ws.portal.call(state.broadcast_alert, ALERT)
        assert ws.receive_json() == ALERT


def test_no_alert_before_authentication(viewer):
    with _connect() as ws:
        assert state.ws_clients == []
        ws.portal.call(state.broadcast_alert, ALERT)
        ws.send_text(_auth(_token(viewer)))
        # The alert broadcast before the token arrived was not queued either.
        assert ws.receive_json()["type"] == "connection"


@pytest.mark.parametrize(
    "message",
    [
        "ping",
        "not json",
        "[]",
        json.dumps({"type": "auth"}),
        json.dumps({"type": "auth", "token": 5}),
        _auth(""),
        _auth("not-a-jwt"),
    ],
)
def test_missing_or_invalid_token_is_rejected(viewer, message):
    with _connect() as ws:
        ws.send_text(message)
        _assert_closed(ws, UNAUTHORIZED)
    assert state.ws_clients == []


def test_binary_first_message_is_rejected(viewer):
    with _connect() as ws:
        ws.send_bytes(b"\x00")
        _assert_closed(ws, UNAUTHORIZED)


def test_token_signed_with_another_key_is_rejected(viewer):
    import jwt

    claims = jwt.decode(_token(viewer), options={"verify_signature": False})
    forged = jwt.encode(claims, "another-key-that-is-long-enough-for-hs256", algorithm="HS256")
    with _connect() as ws:
        ws.send_text(_auth(forged))
        _assert_closed(ws, UNAUTHORIZED)


def test_expired_token_is_rejected(viewer, monkeypatch):
    monkeypatch.setattr(AuthSettings, "access_token_expire", timedelta(seconds=-5))
    token = _token(viewer)
    with _connect() as ws:
        ws.send_text(_auth(token))
        _assert_closed(ws, UNAUTHORIZED)


def test_disabled_account_is_rejected(viewer):
    token = _token(viewer)
    _disable(viewer)
    with _connect() as ws:
        ws.send_text(_auth(token))
        _assert_closed(ws, UNAUTHORIZED)


def test_silent_client_is_disconnected(viewer, monkeypatch):
    monkeypatch.setattr(ws_module, "AUTH_TIMEOUT_SECONDS", 0.05)
    with _connect() as ws:
        _assert_closed(ws, ws_module.WS_CLOSE_AUTH_TIMEOUT)


def test_open_connection_closes_when_token_expires(viewer, monkeypatch):
    monkeypatch.setattr(ws_module, "_token_expiry", lambda token: time.time() + 0.2)
    with _connect() as ws:
        ws.send_text(_auth(_token(viewer)))
        assert ws.receive_json()["type"] == "connection"
        _assert_closed(ws, UNAUTHORIZED)
    assert state.ws_clients == []


def test_open_connection_closes_when_account_is_disabled(viewer, monkeypatch):
    monkeypatch.setattr(ws_module, "ACCOUNT_CHECK_SECONDS", 0.1)
    with _connect() as ws:
        ws.send_text(_auth(_token(viewer)))
        assert ws.receive_json()["type"] == "connection"
        _disable(viewer)
        _assert_closed(ws, UNAUTHORIZED)
    assert state.ws_clients == []


def test_client_is_released_on_disconnect(viewer):
    with _connect() as ws:
        ws.send_text(_auth(_token(viewer)))
        ws.receive_json()
        assert len(state.ws_clients) == 1
    assert state.ws_clients == []


def test_database_failure_does_not_open_the_stream(viewer, monkeypatch):
    def _down():
        raise RuntimeError("database is down")

    monkeypatch.setattr(ws_module, "get_session", _down)
    with _connect() as ws:
        ws.send_text(_auth(_token(viewer)))
        _assert_closed(ws, 1011)
