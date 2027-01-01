# =============================================================================
# SentinelFlow API - Authentication Routes
# =============================================================================
"""
Authentication endpoints: login, logout, register, token refresh.
"""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPBearer

from sentinelflow.api.deps import get_db_session
from sentinelflow.api.rate_limit import (
    RATE_LIMITED,
    client_key,
    limit_refresh,
    login_failures,
)
from sentinelflow.auth.dependencies import get_current_active_user, get_current_user
from sentinelflow.auth.service import AuthService
from sentinelflow.contracts import (
    LoginRequest,
    TokenResponse,
    User,
    UserCreate,
    UserPublic,
    UserRole,
)
from sentinelflow.contracts.user import PasswordChangeRequest, RefreshRequest

router = APIRouter(prefix="/auth", tags=["Authentication"])
security = HTTPBearer(auto_error=False)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="User login",
    description="Authenticate with username/email and password to receive JWT tokens.",
    responses=RATE_LIMITED,
)
def login(
    login_data: LoginRequest,
    request: Request,
    session=Depends(get_db_session),
):
    """Authenticate user and return tokens."""
    client = client_key(request)
    # Before the password is checked: parallel guesses count against each other.
    login_failures.begin(client)
    failed = False

    try:
        auth_service = AuthService(session)

        # Get client info
        user_agent = request.headers.get("user-agent")
        ip_address = request.client.host if request.client else None

        tokens = auth_service.login(
            username=login_data.username,
            password=login_data.password,
            user_agent=user_agent,
            ip_address=ip_address,
        )

        session.commit()
        return tokens

    except ValueError as e:
        failed = True
        session.rollback()
        raise HTTPException(status_code=401, detail=str(e))

    finally:
        login_failures.end(client, failed=failed)


@router.post(
    "/logout",
    summary="User logout",
    description=(
        "End a session. With a refresh token in the body only that session ends, and no "
        "access token is needed, because it may have expired. Without one, every session of "
        "the signed-in user ends. An access token stays valid until it expires."
    ),
)
def logout(
    data: RefreshRequest | None = None,
    refresh_token: str | None = Query(None, deprecated=True, description="Use the body"),
    user: User | None = Depends(get_current_user),
    session=Depends(get_db_session),
):
    """Logout user by revoking tokens."""
    if data is None and user is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    AuthService(session).logout(
        user.user_id if user else None, data.refresh_token if data else refresh_token
    )
    session.commit()

    return {"message": "Logged out successfully"}


_FALSE_VALUES = {"0", "false", "no", "off"}


def registration_enabled() -> bool:
    """Whether self-service registration is open.

    SENTINELFLOW_REGISTRATION_ENABLED is read on every request so an operator
    can close it with an environment change. Defaults to open for local
    development; production deployments set it to false (SF-507).
    """
    raw = os.getenv("SENTINELFLOW_REGISTRATION_ENABLED", "true")
    return raw.strip().lower() not in _FALSE_VALUES


@router.post(
    "/register",
    response_model=UserPublic,
    summary="Register new user",
    description=(
        "Create a new user account. The account is always a 'viewer'; a "
        "'role' in the body is ignored. Returns 403 when "
        "SENTINELFLOW_REGISTRATION_ENABLED is false."
    ),
)
def register(
    user_data: UserCreate,
    session=Depends(get_db_session),
):
    """Register a new user."""
    if not registration_enabled():
        raise HTTPException(status_code=403, detail="registration_disabled")

    # Self-service accounts are always viewers: `role` comes from the client,
    # and honouring it let anyone open an admin account. Other roles are
    # created with scripts/seed_admin.py.
    user_data = user_data.model_copy(update={"role": UserRole.VIEWER})

    auth_service = AuthService(session)

    try:
        user = auth_service.register(user_data)
        session.commit()

        return UserPublic(
            user_id=user.user_id,
            username=user.username,
            full_name=user.full_name,
            role=user.role,
            team=user.team,
        )

    except ValueError as e:
        session.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh access token",
    description="Get new access token using refresh token.",
    dependencies=[Depends(limit_refresh)],
    responses=RATE_LIMITED,
)
def refresh_tokens(
    refresh_data: RefreshRequest,
    request: Request,
    session=Depends(get_db_session),
):
    """Refresh access token."""
    auth_service = AuthService(session)

    try:
        user_agent = request.headers.get("user-agent")
        ip_address = request.client.host if request.client else None

        tokens = auth_service.refresh_tokens(
            refresh_token=refresh_data.refresh_token,
            user_agent=user_agent,
            ip_address=ip_address,
        )

        session.commit()
        return tokens

    except ValueError as e:
        session.rollback()
        raise HTTPException(status_code=401, detail=str(e))


@router.get(
    "/me",
    response_model=User,
    summary="Get current user",
    description="Returns the currently authenticated user's profile.",
)
async def get_me(
    user: User = Depends(get_current_active_user),
):
    """Get current user profile."""
    return user


@router.post(
    "/change-password",
    summary="Change password",
    description="Change the current user's password.",
)
def change_password(
    password_data: PasswordChangeRequest,
    user: User = Depends(get_current_active_user),
    session=Depends(get_db_session),
):
    """Change user password."""
    auth_service = AuthService(session)

    try:
        auth_service.change_password(
            user_id=user.user_id,
            current_password=password_data.current_password,
            new_password=password_data.new_password,
        )
        session.commit()

        return {"message": "Password changed successfully"}

    except ValueError as e:
        session.rollback()
        raise HTTPException(status_code=400, detail=str(e))
