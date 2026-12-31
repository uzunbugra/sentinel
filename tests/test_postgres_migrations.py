"""Schema upgrades on a real PostgreSQL (SF-607).

Same disposable database and rules as ``test_postgres_cases.py``.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from case_db import add_alert
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from test_postgres_cases import POSTGRES_URL, _reset_schema, pytestmark  # noqa: F401

from sentinelflow.contracts import CaseCreate, UserCreate
from sentinelflow.database import migrate, postgres
from sentinelflow.database.migrate import SchemaError, upgrade_schema

V2_4_0 = Path(__file__).parent / "fixtures" / "db" / "schema_v2_4_0.sql"
HEAD = "003"
MIGRATION = """
import sqlalchemy as sa
from alembic import op
revision, down_revision, branch_labels, depends_on = "004", "003", None, None
def upgrade():
    op.add_column("alerts", sa.Column("note", sa.String(20), server_default="-"))
    {extra}
def downgrade():
    op.drop_column("alerts", "note")
"""


@pytest.fixture()
def engine() -> Iterator[Engine]:
    engine = create_engine(POSTGRES_URL)
    _reset_schema(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def v2_4_0(engine: Engine) -> Engine:
    """A database that v2.4.0 created, with an account, alerts and a case in it."""
    from sentinelflow.auth.service import AuthService
    from sentinelflow.services import CaseService

    loader = create_engine(POSTGRES_URL)  # the dump changes settings of its connection
    with loader.begin() as connection:
        connection.exec_driver_sql("DROP EXTENSION IF EXISTS pg_trgm")
        connection.exec_driver_sql('DROP EXTENSION IF EXISTS "uuid-ossp"')
        connection.exec_driver_sql(V2_4_0.read_text(encoding="utf-8"))
    loader.dispose()
    with Session(engine) as session:
        AuthService(session).register(
            UserCreate(
                username="viewer1",
                email="viewer@example.com",
                password="Viewer123",
                full_name="View User",
            )
        )
        session.commit()
        for number in range(3):
            add_alert(session, f"ALT-{number}")
        session.commit()
        CaseService(session).create_from_alerts(
            CaseCreate(title="Before the upgrade", alert_ids=["ALT-0"]), actor="viewer1"
        )
    return engine


def _version(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def _counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table: connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one()
            for table in inspect(connection).get_table_names()
            if table != "alembic_version"
        }


@pytest.fixture()
def new_migration(tmp_path, monkeypatch):
    """Add a migration 004, as a later release would."""

    def add(extra: str = "pass") -> None:
        target = tmp_path / "migrations"
        shutil.copytree(migrate.MIGRATIONS, target)
        (target / "versions" / "004_note.py").write_text(MIGRATION.format(extra=extra))
        monkeypatch.setattr(migrate, "MIGRATIONS", target)

    return add


def test_empty_database_gets_every_table_and_a_second_start_changes_nothing(engine) -> None:
    assert upgrade_schema(engine) == HEAD
    before = _counts(engine)
    assert {"users", "alerts", "cases", "transactions_summary"} <= set(before)
    assert upgrade_schema(engine) == HEAD
    assert _version(engine) == HEAD


def test_processes_that_start_together_upgrade_once(engine) -> None:
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(lambda _: upgrade_schema(engine), range(4))) == [HEAD] * 4


def test_v2_4_0_database_keeps_its_rows_and_the_api_works(v2_4_0, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from sentinelflow.api import lifecycle
    from sentinelflow.api.app import app
    from sentinelflow.api.state import state
    from sentinelflow.ml.serving import build_scorer

    before = _counts(v2_4_0)
    assert before["alerts"] == 3 and before["cases"] == 1 and before["users"] == 1
    assert _version(v2_4_0) is None

    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)
    monkeypatch.setattr(postgres, "_engine", None)
    monkeypatch.setattr(postgres, "_session_factory", None)
    monkeypatch.setattr(lifecycle, "create_alert_stream", lambda: None)
    monkeypatch.setattr(state, "db_initialized", False)
    monkeypatch.setattr(state, "scorer", build_scorer(Path("no-model")))
    with TestClient(app) as client:
        assert _version(v2_4_0) == HEAD
        assert _counts(v2_4_0) == before
        login = {"username": "viewer1", "password": "Viewer123"}
        token = client.post("/api/v1/auth/login", json=login).json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        assert client.get("/api/v1/alerts").json()["total"] == 3
        cases = client.get("/api/v1/cases").json()
        assert [c["title"] for c in cases["cases"]] == ["Before the upgrade"]
    postgres.get_engine().dispose()


def test_later_migration_reaches_a_v2_4_0_database(v2_4_0, new_migration) -> None:
    before = _counts(v2_4_0)
    new_migration()
    assert upgrade_schema(v2_4_0) == "004"
    assert _counts(v2_4_0) == before
    with v2_4_0.connect() as connection:
        notes = connection.execute(text("SELECT note FROM alerts")).scalars().all()
    assert notes == ["-"] * 3


def test_failed_migration_leaves_the_database_as_it_was(v2_4_0, new_migration) -> None:
    new_migration(extra='op.execute("SELECT 1/0")')
    with pytest.raises(SchemaError, match="division by zero"):
        upgrade_schema(v2_4_0)
    assert _version(v2_4_0) is None
    assert "note" not in {c["name"] for c in inspect(v2_4_0).get_columns("alerts")}


def test_unversioned_database_with_another_schema_is_refused(v2_4_0) -> None:
    with v2_4_0.begin() as connection:
        connection.execute(text("ALTER TABLE users DROP COLUMN team"))
        connection.execute(text("ALTER TABLE alerts ALTER COLUMN currency TYPE varchar(5)"))
    before = _counts(v2_4_0)
    with pytest.raises(SchemaError) as refused:
        upgrade_schema(v2_4_0)
    assert "users.team character varying(100)" in str(refused.value)
    assert "alerts.currency character varying(3)" in str(refused.value)
    assert _version(v2_4_0) is None
    assert _counts(v2_4_0) == before
    assert inspect(v2_4_0).get_schema_names() == ["information_schema", "public"]


# The rules that each statement below takes away, by the name in the refusal.
LOST_RULES = {
    "users PRIMARY KEY (user_id)": "ALTER TABLE users DROP CONSTRAINT users_pkey CASCADE",
    "users UNIQUE (username)": "DROP INDEX ix_users_username",
    "users.email NOT NULL": "ALTER TABLE users ALTER COLUMN email DROP NOT NULL",
    "refresh_tokens FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE": (
        "ALTER TABLE refresh_tokens DROP CONSTRAINT refresh_tokens_user_id_fkey"
    ),
    "alerts FOREIGN KEY (case_id) REFERENCES cases (case_id) ON DELETE SET NULL": (
        "ALTER TABLE alerts DROP CONSTRAINT alerts_case_id_fkey, ADD CONSTRAINT "
        "alerts_case_id_fkey FOREIGN KEY (case_id) REFERENCES cases (case_id)"
    ),
}


@pytest.mark.parametrize(("rule", "statement"), LOST_RULES.items(), ids=LOST_RULES)
def test_unversioned_database_without_an_integrity_rule_is_refused(v2_4_0, rule, statement) -> None:
    with v2_4_0.begin() as connection:
        connection.execute(text(statement))
    before = _counts(v2_4_0)
    with pytest.raises(SchemaError) as refused:
        upgrade_schema(v2_4_0)
    assert rule in str(refused.value)
    assert _version(v2_4_0) is None
    assert _counts(v2_4_0) == before


def test_required_columns(v2_4_0) -> None:
    """Version 002 does not have this rule, so 003 has to bring it back."""
    with v2_4_0.begin() as connection:
        connection.execute(text("ALTER TABLE alerts ALTER COLUMN title DROP NOT NULL"))
        connection.execute(text("UPDATE alerts SET title = NULL WHERE alert_id = 'ALT-0'"))
    with pytest.raises(SchemaError, match='column "title".* contains null values'):
        upgrade_schema(v2_4_0)
    assert _version(v2_4_0) is None

    with v2_4_0.begin() as connection:
        connection.execute(text("UPDATE alerts SET title = '' WHERE title IS NULL"))
    assert upgrade_schema(v2_4_0) == HEAD
    columns = {c["name"]: c for c in inspect(v2_4_0).get_columns("alerts")}
    assert not columns["title"]["nullable"]


def test_a_unique_constraint_is_as_good_as_a_unique_index(v2_4_0) -> None:
    with v2_4_0.begin() as connection:
        connection.execute(text("DROP INDEX ix_users_username"))
        connection.execute(text("ALTER TABLE users ADD CONSTRAINT one_name UNIQUE (username)"))
    assert upgrade_schema(v2_4_0) == HEAD


def test_a_partial_unique_index_is_not_enough(v2_4_0) -> None:
    with v2_4_0.begin() as connection:
        connection.execute(text("DROP INDEX ix_users_username"))
        connection.execute(text("CREATE UNIQUE INDEX p ON users (username) WHERE role = 'admin'"))
    with pytest.raises(SchemaError, match=r"users UNIQUE \(username\)"):
        upgrade_schema(v2_4_0)


def test_database_of_a_newer_release_stops_the_api(engine, new_migration, monkeypatch) -> None:
    from sentinelflow.api.state import AppState

    original = migrate.MIGRATIONS
    new_migration()
    upgrade_schema(engine)
    monkeypatch.setattr(migrate, "MIGRATIONS", original)
    monkeypatch.setattr(postgres, "_engine", engine)
    with pytest.raises(SchemaError, match="newer release"):
        AppState().init_database()
    assert _version(engine) == "004"


def test_detector_stops_instead_of_dropping_alerts(monkeypatch) -> None:
    from sentinelflow.processor.detector import FraudDetectorService

    def refuse() -> None:
        raise SchemaError("not this schema")

    monkeypatch.setattr(postgres, "init_db", refuse)
    with pytest.raises(SchemaError):
        FraudDetectorService()._init_alert_writer()
