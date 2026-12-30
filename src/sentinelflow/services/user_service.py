# =============================================================================
# SentinelFlow - User Administration Service (SF-604)
# =============================================================================
"""
Account management for admins: list, create, change role, close/reopen and
reset the password.

At least one active admin always remains. Every change first locks the active
admin rows, so two admins who demote each other at the same moment cannot both
succeed. Closing an account and resetting its password revoke its refresh
tokens. Passwords are never logged or returned.
"""

from __future__ import annotations

from typing import Any

from loguru import logger
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sentinelflow.auth.password import hash_password
from sentinelflow.auth.service import AuthService
from sentinelflow.contracts import User, UserCreate, UserRole, UserStatus
from sentinelflow.database.models import UserModel


class UserServiceError(Exception):
    """Base error; ``status_code`` and ``detail()`` map 1:1 to the HTTP response."""

    status_code = 409
    code = "user_error"

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self)}


class UserNotFoundError(UserServiceError):
    status_code = 404
    code = "user_not_found"


class UsernameTakenError(UserServiceError):
    code = "username_taken"


class EmailTakenError(UserServiceError):
    code = "email_taken"


class LastAdminError(UserServiceError):
    code = "last_admin"


class UserService:
    """Each method commits on success; ``actor`` is the admin's username for the log."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._auth = AuthService(session)

    def list_users(self) -> list[User]:
        users = self._session.scalars(select(UserModel).order_by(UserModel.username))
        return [User.model_validate(user.to_dict()) for user in users]

    def create(self, data: UserCreate, *, actor: str) -> User:
        self._require_free(data)
        try:
            user = self._auth.register(data)
            self._session.commit()
        except IntegrityError:
            # Another request took the name or the address in the meantime.
            self._session.rollback()
            self._require_free(data)
            raise
        logger.info(f"User {user.username} created as {user.role} by {actor}")
        return user

    def update_access(
        self, user_id: str, *, role: UserRole | None, active: bool | None, actor: str
    ) -> User:
        """Change the role and/or close or reopen the account."""
        admins = self._lock_active_admins()
        user = self._locked_user(user_id)

        new_role = UserRole(role).value if role is not None else user.role
        new_status = user.status
        if active is not None:
            new_status = (UserStatus.ACTIVE if active else UserStatus.INACTIVE).value

        stays_admin = new_role == UserRole.ADMIN.value and new_status == UserStatus.ACTIVE.value
        if admins == {user_id} and not stays_admin:
            self._session.rollback()
            raise LastAdminError("The last active admin cannot be closed or demoted")

        user.role = new_role
        user.status = new_status
        if new_status != UserStatus.ACTIVE.value:
            self._auth.logout(user_id)
        self._session.commit()
        logger.info(f"User {user.username} set to {new_role}/{new_status} by {actor}")
        return User.model_validate(user.to_dict())

    def reset_password(self, user_id: str, new_password: str, *, actor: str) -> None:
        user = self._locked_user(user_id)
        user.password_hash = hash_password(new_password)
        user.failed_login_attempts = 0
        user.locked_until = None
        self._auth.logout(user_id)
        self._session.commit()
        logger.info(f"Password of user {user.username} reset by {actor}")

    # -------------------------------------------------------------------------

    def _require_free(self, data: UserCreate) -> None:
        if self._auth._get_user_by_username(data.username):
            raise UsernameTakenError(f"Username '{data.username}' already exists")
        if self._auth._get_user_by_email(data.email):
            raise EmailTakenError(f"Email '{data.email}' already registered")

    def _lock_active_admins(self) -> set[str]:
        """Ids of the active admins, their rows locked in a fixed order."""
        query = (
            select(UserModel.user_id)
            .where(
                UserModel.role == UserRole.ADMIN.value,
                UserModel.status == UserStatus.ACTIVE.value,
            )
            .order_by(UserModel.user_id)
            .with_for_update()
        )
        return set(self._session.scalars(query))

    def _locked_user(self, user_id: str) -> UserModel:
        # populate_existing: the acting admin's own row was read before the lock.
        query = (
            select(UserModel)
            .where(UserModel.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        user = self._session.scalars(query).one_or_none()
        if user is None:
            self._session.rollback()
            raise UserNotFoundError(f"User {user_id} not found")
        return user
