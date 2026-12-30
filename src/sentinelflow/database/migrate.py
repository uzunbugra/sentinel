"""
Schema upgrades (SF-607).

``upgrade_schema`` runs before the API, the detector and the seed scripts use the
database, and brings it to the newest migration:

- empty database: every migration runs;
- versioned database: the missing migrations run;
- tables without a version (v2.4 and older created them with ``create_all``): the
  schema is compared with migration 002, marked as 002, then upgraded.

All of it is one transaction, so a failed upgrade leaves the database as it was.

    python -m sentinelflow.database.migrate    # upgrade now, print the version
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from loguru import logger
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine

MIGRATIONS = Path(__file__).parent / "migrations"
# What ``create_all`` built in every release that did not write a version.
LEGACY_REVISION = "002"
# Any constant: processes that start together wait for each other on it.
_LOCK_KEY = 607_607


class SchemaError(RuntimeError):
    """The database is reachable, but its schema cannot be brought to this version."""


def upgrade_schema(engine: Engine) -> str:
    """Upgrade to the newest migration and return its revision."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    script = ScriptDirectory.from_config(config)
    head = script.get_current_head()

    with engine.connect() as connection, connection.begin():
        # The limit of a request (postgres.py) is too short for a migration.
        connection.execute(text("SET LOCAL statement_timeout = 0"))
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})
        config.attributes["connection"] = connection

        current = MigrationContext.configure(connection).get_current_revision()
        if current == head:
            return head
        if current is not None:
            _require_known(script, current)
        try:
            if current is None and _has_tables(connection):
                _require_legacy_schema(connection, config)
                command.stamp(config, LEGACY_REVISION)
                logger.info(f"Existing database without a version marked as {LEGACY_REVISION}")
            command.upgrade(config, "head")
        except SchemaError:
            raise
        except Exception as e:
            raise SchemaError(f"Schema upgrade {current} -> {head} failed: {e}") from e
    logger.info(f"Database schema upgraded: {current} -> {head}")
    return head


def _require_known(script: ScriptDirectory, revision: str) -> None:
    try:
        script.get_revision(revision)
    except CommandError as e:
        raise SchemaError(
            f"The database has schema version {revision}, which this release does not know. "
            "It was upgraded by a newer release: start that one, or restore the backup "
            "made before the upgrade (deploy/README.md §5)."
        ) from e


def _has_tables(connection: Connection) -> bool:
    from sentinelflow.database.models import Base

    return bool(set(inspect(connection).get_table_names()) & set(Base.metadata.tables))


def _columns(connection: Connection, schema: str) -> set[tuple[str, str, str]]:
    rows = connection.execute(
        text(
            "SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod) "
            "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = :schema AND c.relkind = 'r' "
            "AND a.attnum > 0 AND NOT a.attisdropped AND c.relname <> 'alembic_version'"
        ),
        {"schema": schema},
    )
    return {tuple(row) for row in rows}


def _require_legacy_schema(connection: Connection, config: Config) -> None:
    """Compare with what the migrations build, in a scratch schema dropped again."""
    current, search_path = connection.execute(
        text("SELECT current_schema(), current_setting('search_path')")
    ).one()
    connection.execute(text("CREATE SCHEMA sentinelflow_baseline"))
    connection.execute(text("SET LOCAL search_path TO sentinelflow_baseline"))
    command.upgrade(config, LEGACY_REVISION)
    missing = _columns(connection, "sentinelflow_baseline") - _columns(connection, current)
    connection.execute(text("SELECT set_config('search_path', :path, true)"), {"path": search_path})
    connection.execute(text("DROP SCHEMA sentinelflow_baseline CASCADE"))
    if missing:
        names = ", ".join(f"{table}.{column} {kind}" for table, column, kind in sorted(missing))
        raise SchemaError(
            "The database has tables but no schema version, and does not match version "
            f"{LEGACY_REVISION}. Missing or different: {names}. Nothing was changed."
        )


if __name__ == "__main__":
    from sentinelflow.database.postgres import get_engine

    print(upgrade_schema(get_engine()))
