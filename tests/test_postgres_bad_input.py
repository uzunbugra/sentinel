"""Values that pass the schema and that PostgreSQL cannot take: 422, not 500.

Found by fuzzing the API on a real PostgreSQL. Same disposable database and rules
as ``test_postgres_cases.py``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from test_postgres_cases import POSTGRES_URL, _reset_schema, pytestmark  # noqa: F401

from sentinelflow.api.app import app
from sentinelflow.auth import dependencies as auth
from sentinelflow.contracts import User, UserRole
from sentinelflow.database import postgres
from sentinelflow.database.models import Base


@pytest.fixture()
def client(monkeypatch) -> Iterator[TestClient]:
    """The API as it connects itself, signed in as an admin."""
    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)
    monkeypatch.setattr(postgres, "_engine", None)
    monkeypatch.setattr(postgres, "_session_factory", None)
    engine = postgres.get_engine()
    _reset_schema(engine)
    Base.metadata.create_all(engine)
    admin = User(
        user_id="USR-1", username="a", email="a@example.com", full_name="A", role=UserRole.ADMIN
    )
    monkeypatch.setitem(app.dependency_overrides, auth.get_current_active_user, lambda: admin)
    yield TestClient(app)
    engine.dispose()


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/alerts?page=1000000000000000000", None),
        ("GET", "/alerts?start_date=2026-01-01T00:00:00%2B20:00", None),
        ("GET", "/alerts/stats?end_date=2026-01-01T00:00:00-20:00", None),
        ("GET", "/alerts/A%00", None),
        ("GET", "/cases?page=1000000000000000000", None),
        ("POST", "/alerts/A/dismiss?reason=%00", None),
        ("POST", "/cases", {"title": "T", "alert_ids": ["A\x00"]}),
        ("PATCH", "/cases/C%00", {"title": "T"}),
    ],
)
def test_it_is_refused_and_the_api_goes_on(client, method: str, path: str, body) -> None:
    response = client.request(method, f"/api/v1{path}", json=body)
    assert response.status_code == 422, response.text
    (error,) = response.json()["detail"]
    assert "out of range or contains a NUL" in error["msg"]
    assert client.get("/api/v1/alerts").status_code == 200
