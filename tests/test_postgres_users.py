"""Last-admin rule under concurrency, on a real PostgreSQL (SF-604).

Same disposable database and rules as ``test_postgres_cases.py``.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from test_postgres_cases import POSTGRES_URL, _reset_schema, pytestmark  # noqa: F401

from sentinelflow.contracts import UserCreate, UserRole
from sentinelflow.database.models import Base
from sentinelflow.services.user_service import LastAdminError, UsernameTakenError, UserService


@pytest.fixture()
def factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(POSTGRES_URL)
    _reset_schema(engine)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    engine.dispose()


def _new(name: str, role: UserRole = UserRole.ADMIN) -> UserCreate:
    return UserCreate(
        username=name, email=f"{name}@example.com", password="Parola-12", full_name=name, role=role
    )


def _together(factory, actions: list) -> list[str]:
    """Run each action in its own session at the same moment."""
    barrier = threading.Barrier(len(actions))
    outcomes: list[str] = []

    def run(action) -> None:
        with factory() as session:
            service = UserService(session)
            service.list_users()  # like the request, which reads the admin's row first
            barrier.wait()
            try:
                action(service)
                outcomes.append("ok")
            except Exception as e:
                outcomes.append(type(e).__name__)

    threads = [threading.Thread(target=run, args=(action,)) for action in actions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    return sorted(outcomes)


@pytest.mark.parametrize("attempt", range(5))
def test_two_admins_cannot_demote_each_other(factory, attempt: int) -> None:
    with factory() as session:
        service = UserService(session)
        ids = [service.create(_new(name), actor="t").user_id for name in ("a_1", "b_1")]

    outcomes = _together(
        factory,
        [
            lambda s, i=user_id: s.update_access(i, role=UserRole.VIEWER, active=None, actor="t")
            for user_id in ids
        ],
    )

    assert outcomes == [LastAdminError.__name__, "ok"]
    with factory() as session:
        roles = sorted(u.role for u in UserService(session).list_users())
    assert roles == ["admin", "viewer"]


def test_same_name_at_the_same_moment_is_a_conflict(factory) -> None:
    outcomes = _together(factory, [lambda s: s.create(_new("ayni"), actor="t")] * 3)
    assert outcomes == [UsernameTakenError.__name__] * 2 + ["ok"]
