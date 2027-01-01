# =============================================================================
# SentinelFlow - Authentication Service
# =============================================================================
"""
Core authentication service for user login, token management.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from typing import cast

import jwt
from loguru import logger
from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.orm import Session

from sentinelflow.auth.config import auth_config
from sentinelflow.auth.password import hash_password, verify_password
from sentinelflow.contracts import (
    TokenPayload,
    TokenResponse,
    User,
    UserCreate,
    UserRole,
)
from sentinelflow.database.models import RefreshTokenModel, UserModel


def _as_utc(value: datetime) -> datetime:
    """Treat naive datetimes (e.g. from SQLite) as UTC so comparisons never raise."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class AuthService:
    """
    Authentication service.

    Handles:
    - User registration
    - Login/logout
    - Token creation and validation
    - Password management
    """

    def __init__(self, session: Session):
        self._session = session

    # =========================================================================
    # User Registration
    # =========================================================================

    def register(self, user_data: UserCreate) -> User:
        """
        Register a new user.

        Raises:
            ValueError: If username or email already exists
        """
        # Check existing username
        if self._get_user_by_username(user_data.username):
            raise ValueError(f"Username '{user_data.username}' already exists")

        # Check existing email
        if self._get_user_by_email(user_data.email):
            raise ValueError(f"Email '{user_data.email}' already registered")

        # Create user
        user_model = UserModel(
            username=user_data.username,
            email=user_data.email,
            password_hash=hash_password(user_data.password),
            full_name=user_data.full_name,
            role=user_data.role.value if isinstance(user_data.role, UserRole) else user_data.role,
            status="active",
            team=user_data.team,
        )

        self._session.add(user_model)
        self._session.flush()

        logger.info(f"User registered: {user_model.username} ({user_model.user_id})")

        return User.model_validate(user_model.to_dict())

    # =========================================================================
    # Login
    # =========================================================================

    def login(
        self,
        username: str,
        password: str,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> TokenResponse:
        """
        Authenticate user and return tokens.

        Args:
            username: Username or email
            password: Plain text password
            user_agent: Client user agent
            ip_address: Client IP

        Returns:
            TokenResponse with access and refresh tokens

        Raises:
            ValueError: Invalid credentials or inactive account
        """
        # Find user by username or email
        user = self._get_user_by_username(username)
        if not user:
            user = self._get_user_by_email(username)

        # Only someone with the password learns that an account exists or is closed:
        # neither the message nor the time may differ before it is checked.
        correct = verify_password(password, user.password_hash if user else None)
        if not user or not correct:
            raise ValueError("Invalid username or password")
        if user.status != "active":
            raise ValueError(f"Account is {user.status}")
        self._lock_if_unchanged(user)

        # Update last login
        self._update_last_login(user)

        self._delete_expired_sessions(user)

        # Create tokens
        access_token = self._create_access_token(user)
        refresh_token = self._create_refresh_token(user, user_agent, ip_address)

        logger.info(f"User logged in: {user.username}")

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=auth_config.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    def logout(self, user_id: str | None, refresh_token: str | None = None) -> bool:
        """
        Logout user by revoking tokens.

        If refresh_token provided, revoke only that token.
        Otherwise, revoke all tokens for the user.
        """
        if refresh_token is not None:
            token_hash = self._hash_token(refresh_token)
            stmt = (
                update(RefreshTokenModel)
                .where(RefreshTokenModel.token_hash == token_hash)
                .values(is_revoked=True)
            )
        else:
            stmt = (
                update(RefreshTokenModel)
                .where(RefreshTokenModel.user_id == user_id)
                .values(is_revoked=True)
            )

        result = self._session.execute(stmt)
        self._session.flush()

        logger.info(f"User logged out: {user_id or 'by refresh token'}")
        return cast(CursorResult, result).rowcount > 0

    # =========================================================================
    # Token Management
    # =========================================================================

    def refresh_tokens(
        self,
        refresh_token: str,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> TokenResponse:
        """
        Refresh access token using refresh token.

        Raises:
            ValueError: Invalid or expired refresh token
        """
        # Find token in database
        token_hash = self._hash_token(refresh_token)
        # Lock the account before the token, in the order of a password reset; the
        # other way round the two could deadlock.
        user_id = self._session.scalar(
            select(RefreshTokenModel.user_id).where(RefreshTokenModel.token_hash == token_hash)
        )
        user = (
            self._session.get(UserModel, user_id, with_for_update=True, populate_existing=True)
            if user_id
            else None
        )

        # Locked, so that two requests at once cannot both use the token.
        stmt = (
            select(RefreshTokenModel)
            .where(
                RefreshTokenModel.token_hash == token_hash,
                RefreshTokenModel.is_revoked.is_(False),
            )
            .with_for_update()
        )
        result = self._session.execute(stmt)
        token_model = result.scalar_one_or_none()

        if not token_model:
            raise ValueError("Invalid refresh token")

        if _as_utc(token_model.expires_at) < datetime.now(timezone.utc):
            raise ValueError("Refresh token expired")

        if not user or user.status != "active":
            raise ValueError("User not found or inactive")

        # Revoke old refresh token
        token_model.is_revoked = True

        # Create new tokens
        access_token = self._create_access_token(user)
        new_refresh_token = self._create_refresh_token(user, user_agent, ip_address)

        self._session.flush()

        return TokenResponse(
            access_token=access_token,
            refresh_token=new_refresh_token,
            expires_in=auth_config.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    def validate_token(self, token: str) -> TokenPayload | None:
        """
        Validate JWT access token.

        Returns:
            TokenPayload if valid, None otherwise
        """
        try:
            payload = jwt.decode(
                token,
                auth_config.SECRET_KEY,
                algorithms=[auth_config.ALGORITHM],
            )

            return TokenPayload(
                sub=payload["sub"],
                username=payload["username"],
                role=payload["role"],
                exp=payload["exp"],
                iat=payload["iat"],
                type=payload.get("type", "access"),
            )

        except jwt.PyJWTError as e:
            logger.debug(f"Token validation failed: {e}")
            return None

    def get_user_from_token(self, token: str) -> User | None:
        """Get user from access token."""
        payload = self.validate_token(token)
        if not payload:
            return None

        user = self._get_user_by_id(payload.sub)
        if not user or user.status != "active":
            return None

        return User.model_validate(user.to_dict())

    # =========================================================================
    # Password Management
    # =========================================================================

    def change_password(
        self,
        user_id: str,
        current_password: str,
        new_password: str,
    ) -> bool:
        """
        Change user password.

        Raises:
            ValueError: Invalid current password
        """
        user = self._get_user_by_id(user_id)
        if not user:
            raise ValueError("User not found")

        if not verify_password(current_password, user.password_hash):
            raise ValueError("Invalid current password")
        self._lock_if_unchanged(user)

        user.password_hash = hash_password(new_password)
        self._session.flush()

        # Revoke all refresh tokens
        self.logout(user_id)

        logger.info(f"Password changed for user: {user.username}")
        return True

    # =========================================================================
    # Helper Methods
    # =========================================================================

    def _lock_if_unchanged(self, user: UserModel) -> None:
        """Lock the account whose password was just checked.

        The check is slow. An admin who resets the password or closes the account
        meanwhile must win, or the old password would still open a session.
        """
        checked = user.password_hash
        self._session.refresh(user, with_for_update=True)
        if user.password_hash != checked or user.status != "active":
            raise ValueError("Invalid username or password")

    def _get_user_by_id(self, user_id: str) -> UserModel | None:
        stmt = select(UserModel).where(UserModel.user_id == user_id)
        result = self._session.execute(stmt)
        return result.scalar_one_or_none()

    def _get_user_by_username(self, username: str) -> UserModel | None:
        stmt = select(UserModel).where(UserModel.username == username)
        result = self._session.execute(stmt)
        return result.scalar_one_or_none()

    def _get_user_by_email(self, email: str) -> UserModel | None:
        stmt = select(UserModel).where(UserModel.email == email)
        result = self._session.execute(stmt)
        return result.scalar_one_or_none()

    def _create_access_token(self, user: UserModel) -> str:
        """Create JWT access token."""
        now = datetime.now(timezone.utc)
        expire = now + auth_config.access_token_expire

        payload = {
            "sub": user.user_id,
            "username": user.username,
            "role": user.role,
            "iat": int(now.timestamp()),
            "exp": int(expire.timestamp()),
            "type": "access",
        }

        return jwt.encode(payload, auth_config.SECRET_KEY, algorithm=auth_config.ALGORITHM)

    def _create_refresh_token(
        self,
        user: UserModel,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> str:
        """Create and store refresh token."""
        token = secrets.token_urlsafe(32)
        token_hash = self._hash_token(token)

        expires_at = datetime.now(timezone.utc) + auth_config.refresh_token_expire

        refresh_model = RefreshTokenModel(
            user_id=user.user_id,
            token_hash=token_hash,
            expires_at=expires_at,
            user_agent=user_agent,
            ip_address=ip_address,
        )

        self._session.add(refresh_model)
        return token

    def _delete_expired_sessions(self, user: UserModel) -> None:
        """Remove the user's expired tokens: they hold an IP address and have no use."""
        self._session.execute(
            delete(RefreshTokenModel).where(
                RefreshTokenModel.user_id == user.user_id,
                RefreshTokenModel.expires_at < datetime.now(timezone.utc),
            ),
            execution_options={"synchronize_session": False},
        )

    def _hash_token(self, token: str) -> str:
        """Hash refresh token for storage."""
        return hashlib.sha256(token.encode()).hexdigest()

    def _update_last_login(self, user: UserModel) -> None:
        """Update last login timestamp."""
        user.last_login = datetime.now(timezone.utc)
        self._session.flush()
