"""Refresh-token rotation under parallel requests, on a real PostgreSQL.

Same disposable database and rules as ``test_postgres_cases.py``.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from sqlalchemy.orm import Session, sessionmaker
from test_postgres_cases import pytestmark  # noqa: F401
from test_postgres_history import factory  # noqa: F401  (fixture)

from sentinelflow.auth.service import AuthService
from sentinelflow.contracts import UserCreate


def test_a_refresh_token_works_once(factory: sessionmaker[Session]) -> None:  # noqa: F811
    with factory() as session:
        service = AuthService(session)
        service.register(
            UserCreate(
                username="viewer1",
                email="viewer@example.com",
                password="Viewer123",
                full_name="View User",
            )
        )
        session.commit()

    for _ in range(5):
        with factory() as session:
            token = AuthService(session).login("viewer1", "Viewer123").refresh_token
            session.commit()
        together = Barrier(4, timeout=10)

        def use(_: int, token: str = token, together: Barrier = together) -> bool:
            with factory() as session:
                session.connection()
                together.wait()
                try:
                    AuthService(session).refresh_tokens(token)
                except ValueError:
                    return False
                session.commit()
                return True

        with ThreadPoolExecutor(4) as pool:
            assert sum(pool.map(use, range(4))) == 1
