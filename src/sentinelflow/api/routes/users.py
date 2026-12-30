# =============================================================================
# SentinelFlow API - User Administration Routes (SF-604)
# =============================================================================
"""
Account management, admins only.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from sentinelflow.api.deps import get_db_session
from sentinelflow.auth.dependencies import require_admin
from sentinelflow.contracts import User, UserCreate
from sentinelflow.contracts.case import ApiErrorResponse
from sentinelflow.contracts.user import PasswordResetRequest, UserAccessUpdate
from sentinelflow.services import UserService, UserServiceError

router = APIRouter(prefix="/users", tags=["Users"])

_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": ApiErrorResponse, "description": "`user_not_found`"}
}


@router.get(
    "",
    response_model=list[User],
    summary="List users",
    description="Every account, ordered by username.",
)
def list_users(
    session=Depends(get_db_session),
    _admin: User = Depends(require_admin),
):
    return UserService(session).list_users()


@router.post(
    "",
    response_model=User,
    status_code=201,
    summary="Create a user",
    description=(
        "Create an account with the given role. Works while self-registration is closed. "
        "The password is not returned."
    ),
    responses={
        409: {"model": ApiErrorResponse, "description": "`username_taken` or `email_taken`"}
    },
)
def create_user(
    data: UserCreate,
    session=Depends(get_db_session),
    admin: User = Depends(require_admin),
):
    try:
        return UserService(session).create(data, actor=admin.username)
    except UserServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc


@router.patch(
    "/{user_id}",
    response_model=User,
    summary="Change role, close or reopen an account",
    description=(
        "Closing an account ends its sessions: its access tokens are refused at once, "
        "its refresh tokens are revoked. The last active admin cannot be closed or demoted."
    ),
    responses={**_NOT_FOUND, 409: {"model": ApiErrorResponse, "description": "`last_admin`"}},
)
def update_user_access(
    user_id: str,
    data: UserAccessUpdate,
    session=Depends(get_db_session),
    admin: User = Depends(require_admin),
):
    try:
        return UserService(session).update_access(
            user_id, role=data.role, active=data.active, actor=admin.username
        )
    except UserServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc


@router.post(
    "/{user_id}/reset-password",
    status_code=204,
    summary="Reset a user's password",
    description=(
        "Set a new password and revoke the user's refresh tokens. An access token that was "
        "already issued stays valid until it expires."
    ),
    responses=_NOT_FOUND,
)
def reset_password(
    user_id: str,
    data: PasswordResetRequest,
    session=Depends(get_db_session),
    admin: User = Depends(require_admin),
) -> None:
    try:
        UserService(session).reset_password(user_id, data.new_password, actor=admin.username)
    except UserServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
