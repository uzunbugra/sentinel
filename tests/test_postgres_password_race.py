"""An admin's reset against requests that still use the old password (#122 review).

Same disposable database and rules as ``test_postgres_cases.py``.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker
from test_postgres_cases import pytestmark  # noqa: F401
from test_postgres_users import _new, factory  # noqa: F401  (fixture)

from sentinelflow.auth import service as auth
from sentinelflow.auth.service import AuthService
from sentinelflow.contracts import UserRole
from sentinelflow.database.models import RefreshTokenModel
from sentinelflow.services.user_service import UserService

OLD, RESET, OWN = "Parola-12", "Yeni-Parola-34", "Kendi-Parola-56"


@pytest.fixture()
def user_id(factory: sessionmaker[Session]) -> str:  # noqa: F811
    with factory() as session:
        return UserService(session).create(_new("analyst", UserRole.ANALYST), actor="t").user_id


def _live_tokens(factory) -> int:  # noqa: F811
    with factory() as session:
        live = select(func.count()).where(RefreshTokenModel.is_revoked.is_(False))
        return session.scalar(live)


def _reset(factory, user_id: str) -> None:  # noqa: F811
    with factory() as session:
        UserService(session).reset_password(user_id, RESET, actor="admin")


def _close(factory, user_id: str) -> None:  # noqa: F811
    with factory() as session:
        UserService(session).update_access(user_id, role=None, active=False, actor="admin")


def _after_the_check(monkeypatch, action) -> None:
    """Run ``action`` once, right after the old password was found correct."""
    verify, pending = auth.verify_password, [action]

    def verify_then_act(password: str, stored: str) -> bool:
        correct = verify(password, stored)
        if pending:
            pending.pop()()
        return correct

    monkeypatch.setattr(auth, "verify_password", verify_then_act)


@pytest.mark.parametrize("admin_action", [_reset, _close])
def test_login_with_the_old_password_gets_no_session(
    factory, user_id, monkeypatch, admin_action  # noqa: F811
) -> None:
    _after_the_check(monkeypatch, lambda: admin_action(factory, user_id))
    with factory() as session, pytest.raises(ValueError, match="Invalid username or password"):
        AuthService(session).login("analyst", OLD)
    assert _live_tokens(factory) == 0


def test_own_password_change_does_not_undo_the_reset(
    factory, user_id, monkeypatch  # noqa: F811
) -> None:
    _after_the_check(monkeypatch, lambda: _reset(factory, user_id))
    with factory() as session, pytest.raises(ValueError):
        AuthService(session).change_password(user_id, OLD, OWN)
    with factory() as session:
        assert AuthService(session).login("analyst", RESET).access_token


@pytest.mark.parametrize("request_kind", ["login", "refresh"])
def test_reset_during_a_request_waits_and_revokes_its_session(
    factory, user_id, monkeypatch, request_kind  # noqa: F811
) -> None:
    """Both lock the account first; in another order they would block each other."""
    with factory() as session:
        token = AuthService(session).login("analyst", OLD).refresh_token
        session.commit()
    create, resets = AuthService._create_access_token, []

    with factory() as session, ThreadPoolExecutor(1) as pool:

        def reset_starts_now(self, user):
            resets.append(pool.submit(_reset, factory, user_id))
            with pytest.raises(TimeoutError):
                resets[0].result(timeout=0.5)
            return create(self, user)

        monkeypatch.setattr(AuthService, "_create_access_token", reset_starts_now)
        service = AuthService(session)
        if request_kind == "login":
            service.login("analyst", OLD)
        else:
            service.refresh_tokens(token)
        session.commit()
        resets[0].result(timeout=10)
    assert _live_tokens(factory) == 0
