# =============================================================================
# SentinelFlow - JWT & Refresh Token Lifecycle Tests
# =============================================================================
"""
Unit tests for AuthService token handling: creation, validation, expiry,
tampering, algorithm confusion and the refresh/rotation flow. Runs against an
in-memory SQLite database; no external services.
"""

import base64
import json
from datetime import datetime, timedelta, timezone

import pytest

from sentinelflow.auth.config import auth_config
from sentinelflow.auth.password import verify_password
from sentinelflow.auth.service import AuthService
from sentinelflow.contracts import UserCreate, UserRole


@pytest.fixture()
def auth_service():
    from sqlalchemy import create_engine
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from sentinelflow.database.models import RefreshTokenModel, UserModel

    def _visit_jsonb(self, type_, **kw):
        return self.visit_JSON(type_, **kw)

    SQLiteTypeCompiler.visit_JSONB = _visit_jsonb  # UserModel uses PostgreSQL JSONB
    assert JSONB  # imported for the compiler patch above

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    UserModel.__table__.create(engine)
    RefreshTokenModel.__table__.create(engine)
    session = sessionmaker(bind=engine)()

    svc = AuthService(session)
    svc.register(
        UserCreate(
            username="analyst1",
            email="analyst@example.com",
            password="Analyst123",
            full_name="Analyst User",
            role=UserRole.ANALYST,
        )
    )
    session.commit()
    yield svc
    session.close()
    engine.dispose()


def _b64(data: dict) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _encode(payload: dict) -> str:
    import jwt

    return jwt.encode(payload, auth_config.SECRET_KEY, algorithm=auth_config.ALGORITHM)


def _claims(**overrides) -> dict:
    now = datetime.now(timezone.utc)
    claims = {
        "sub": "user-1",
        "username": "analyst1",
        "role": "analyst",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        "type": "access",
    }
    claims.update(overrides)
    return claims


class TestAccessToken:
    def test_login_issues_valid_access_token(self, auth_service):
        tokens = auth_service.login("analyst1", "Analyst123")
        payload = auth_service.validate_token(tokens.access_token)

        assert payload is not None
        assert payload.username == "analyst1"
        assert payload.role == "analyst"
        assert payload.type == "access"
        assert payload.exp - payload.iat == auth_config.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        assert tokens.expires_in == auth_config.ACCESS_TOKEN_EXPIRE_MINUTES * 60

    def test_token_header_uses_configured_algorithm(self, auth_service):
        tokens = auth_service.login("analyst1", "Analyst123")
        header = json.loads(base64.urlsafe_b64decode(tokens.access_token.split(".")[0] + "=="))
        assert header["alg"] == auth_config.ALGORITHM

    def test_get_user_from_token(self, auth_service):
        tokens = auth_service.login("analyst1", "Analyst123")
        user = auth_service.get_user_from_token(tokens.access_token)
        assert user is not None and user.username == "analyst1"

    def test_expired_token_rejected(self, auth_service):
        past = datetime.now(timezone.utc) - timedelta(minutes=10)
        token = _encode(
            _claims(
                iat=int(past.timestamp()),
                exp=int((past + timedelta(minutes=1)).timestamp()),
            )
        )
        assert auth_service.validate_token(token) is None

    def test_tampered_payload_rejected(self, auth_service):
        token = auth_service.login("analyst1", "Analyst123").access_token
        header, _, signature = token.split(".")
        forged = f"{header}.{_b64(_claims(role='admin'))}.{signature}"
        assert auth_service.validate_token(forged) is None

    def test_wrong_secret_rejected(self, auth_service):
        import jwt

        token = jwt.encode(_claims(), "x" * 48, algorithm=auth_config.ALGORITHM)
        assert auth_service.validate_token(token) is None

    def test_unsigned_none_algorithm_rejected(self, auth_service):
        token = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(_claims(role='admin'))}."
        assert auth_service.validate_token(token) is None

    @pytest.mark.parametrize("garbage", ["", "not-a-jwt", "a.b.c", "a.b"])
    def test_malformed_token_rejected(self, auth_service, garbage):
        assert auth_service.validate_token(garbage) is None


class TestRefreshFlow:
    def test_refresh_rotates_tokens(self, auth_service):
        first = auth_service.login("analyst1", "Analyst123")
        second = auth_service.refresh_tokens(first.refresh_token)

        assert second.refresh_token != first.refresh_token
        assert auth_service.validate_token(second.access_token) is not None

    def test_used_refresh_token_cannot_be_replayed(self, auth_service):
        first = auth_service.login("analyst1", "Analyst123")
        auth_service.refresh_tokens(first.refresh_token)
        with pytest.raises(ValueError, match="Invalid refresh token"):
            auth_service.refresh_tokens(first.refresh_token)

    def test_unknown_refresh_token_rejected(self, auth_service):
        with pytest.raises(ValueError, match="Invalid refresh token"):
            auth_service.refresh_tokens("never-issued")

    def test_revoked_refresh_token_rejected(self, auth_service):
        tokens = auth_service.login("analyst1", "Analyst123")
        user = auth_service.get_user_from_token(tokens.access_token)
        assert auth_service.logout(user.user_id, tokens.refresh_token) is True
        with pytest.raises(ValueError, match="Invalid refresh token"):
            auth_service.refresh_tokens(tokens.refresh_token)

    def test_expired_refresh_token_rejected(self, auth_service):
        from sentinelflow.database.models import RefreshTokenModel

        tokens = auth_service.login("analyst1", "Analyst123")
        session = auth_service._session
        stored = session.query(RefreshTokenModel).one()
        stored.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.flush()

        with pytest.raises(ValueError, match="Refresh token expired"):
            auth_service.refresh_tokens(tokens.refresh_token)

    def test_sign_in_removes_the_users_expired_sessions(self, auth_service):
        """They keep an IP address and a browser name that nobody needs any more."""
        from sqlalchemy import select

        from sentinelflow.database.models import RefreshTokenModel

        other = auth_service.register(
            UserCreate(
                username="analyst2",
                email="analyst2@example.com",
                password="Analyst123",
                full_name="Other User",
            )
        )
        for username in ("analyst1", "analyst1", "analyst1", "analyst2"):
            auth_service.login(username, "Analyst123", ip_address="192.0.2.1")
        session = auth_service._session
        session.flush()
        mine = list(
            session.scalars(
                select(RefreshTokenModel).where(RefreshTokenModel.user_id != other.user_id)
            )
        )
        theirs = session.scalars(
            select(RefreshTokenModel).where(RefreshTokenModel.user_id == other.user_id)
        ).one()
        past = datetime.now(timezone.utc) - timedelta(seconds=1)
        for token in (mine[0], mine[1], theirs):
            token.expires_at = past
        kept = {mine[2].token_id, theirs.token_id}
        session.commit()

        auth_service.login("analyst1", "Analyst123")
        session.commit()
        ids = set(session.scalars(select(RefreshTokenModel.token_id)))
        assert kept < ids and len(ids) == 3


class TestLogin:
    def test_wrong_password_rejected(self, auth_service):
        with pytest.raises(ValueError, match="Invalid username or password"):
            auth_service.login("analyst1", "wrong-password")

    def test_wrong_passwords_do_not_lock_the_owner_out(self, auth_service):
        """Guesses are limited per client address; a lock would let anyone shut an account."""
        for _ in range(20):
            with pytest.raises(ValueError, match="Invalid username or password"):
                auth_service.login("analyst1", "wrong-password")
        assert auth_service.login("analyst1", "Analyst123").access_token

    def test_wrong_password_tells_nothing_about_the_account(self, auth_service, monkeypatch):
        """The same message, and always the slow check: a quick answer means "no such account"."""
        from sentinelflow.auth import service
        from sentinelflow.database.models import UserModel

        checked = []

        def verify(password, password_hash):
            checked.append(password_hash)
            return verify_password(password, password_hash)

        monkeypatch.setattr(service, "verify_password", verify)
        auth_service._session.query(UserModel).one().status = "inactive"
        for username in ("analyst1", "analyst@example.com", "nobody"):
            with pytest.raises(ValueError, match="^Invalid username or password$"):
                auth_service.login(username, "wrong-password")
        assert len(checked) == 3

        # The owner learns why the sign-in does not work.
        with pytest.raises(ValueError, match="^Account is inactive$"):
            auth_service.login("analyst1", "Analyst123")

    def test_a_missing_account_costs_a_password_check(self, monkeypatch):
        from sentinelflow.auth.password import pwd_context

        calls = []
        monkeypatch.setattr(type(pwd_context), "dummy_verify", lambda self: calls.append(1))
        assert verify_password("x", None) is False
        assert calls == [1]


class TestAuthConfig:
    def test_refresh_expiry_days_property(self):
        days = auth_config.JWT_REFRESH_TOKEN_EXPIRE_DAYS
        assert days == auth_config.REFRESH_TOKEN_EXPIRE_DAYS
        assert auth_config.refresh_token_expire == timedelta(days=days)
