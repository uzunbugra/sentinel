"""deploy/backup/pg_restore.sh: a broken dump leaves the production database alone."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "deploy" / "backup" / "pg_restore.sh"
# Stands in for docker: writes the SQL it gets to $LOG instead of running it.
DOCKER = """#!/usr/bin/env bash
case "$*" in
  ps*) echo "$RUNNING" ;;
  *POSTGRES_DB*) printf %s "$PROD" ;;
  *pg_restore*) cat >/dev/null; echo "restore: $*" >> "$LOG"; exit "$RESTORE_EXIT" ;;
  *) cat >> "$LOG" ;;
esac
"""

pytestmark = pytest.mark.skipif(
    os.name == "nt" or shutil.which("bash") is None, reason="needs bash on Linux or macOS"
)


@pytest.fixture
def restore(tmp_path):
    (tmp_path / "docker").write_text(DOCKER)
    (tmp_path / "docker").chmod(0o755)
    (tmp_path / "x.dump").write_text("PGDMP")
    log = tmp_path / "log"

    def _restore(*args: str, restore_exit: int = 0, running: str = "", prod: str = "prod", **other):
        environment = {
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "LOG": str(log),
            "RESTORE_EXIT": str(restore_exit),
            "RUNNING": running,
            "PROD": prod,
        }
        log.write_text("")
        result = subprocess.run(
            ["bash", str(SCRIPT), str(tmp_path / "x.dump"), *args],
            env=environment,
            input=other.get("answer", prod[:63]) + "\n",
            capture_output=True,
            text=True,
        )
        return result, log.read_text()

    return _restore


def dropped(sql: str) -> list[str]:
    """Names in DROP DATABASE as PostgreSQL reads them: cut to 63 bytes."""
    return [name[:63] for name in re.findall(r'DROP DATABASE (?:IF EXISTS )?"(\w+)"', sql)]


def created(sql: str) -> str:
    (name,) = re.findall(r'CREATE DATABASE "(\w+)"', sql)
    assert len(name) <= 63
    return name


# PostgreSQL cuts "<63 characters>_restoring" back to the production name.
@pytest.mark.parametrize("prod", ["prod", "p" * 63, "p" * 70])
def test_a_broken_dump_does_not_touch_production(restore, prod) -> None:
    result, sql = restore("--replace", restore_exit=1, prod=prod)
    assert result.returncode == 1
    assert f"'{prod[:63]}' was not changed" in result.stderr
    assert prod[:63] not in sql
    assert dropped(sql) == [created(sql)]
    # Nothing is dropped before the run has created something.
    assert sql.index("CREATE DATABASE") < sql.index("restore:") < sql.index("DROP DATABASE")


@pytest.mark.parametrize("prod", ["prod", "p" * 63])
def test_the_databases_are_swapped_after_the_restore(restore, prod) -> None:
    result, sql = restore("--replace", prod=prod)
    assert result.returncode == 0, result.stderr
    new = created(sql)
    (old,) = dropped(sql)
    assert len({prod, new, old}) == 3
    steps = [
        f'--dbname="{new}"',
        f'ALTER DATABASE "{prod}" RENAME TO "{old}"',
        f'ALTER DATABASE "{new}" RENAME TO "{prod}"',
        f'DROP DATABASE "{old}"',
    ]
    places = [sql.index(step) for step in steps]
    assert places == sorted(places)


@pytest.mark.parametrize("mode", [["--replace"], []])
def test_two_restores_do_not_touch_each_others_databases(restore, mode) -> None:
    names = []
    for _ in range(2):
        result, sql = restore(*mode)
        assert result.returncode == 0, result.stderr
        names.append({created(sql), *dropped(sql)})
    assert not names[0] & names[1]


def test_a_named_database_stays_after_the_restore(restore) -> None:
    result, sql = restore("--into", "trial")
    assert (result.returncode, created(sql), dropped(sql)) == (0, "trial", [])
    result, sql = restore("--into", "trial", restore_exit=1)
    assert (result.returncode, dropped(sql)) == (1, ["trial"])
    result, sql = restore("--into", "t" * 64)
    assert (result.returncode, sql) == (2, "")


@pytest.mark.parametrize("service", ["sentinelflow-api", "sentinelflow-detector"])
def test_a_running_service_stops_the_replacement(restore, service) -> None:
    result, sql = restore("--replace", running=service)
    assert (result.returncode, sql) == (1, "")
    assert f"{service} is running" in result.stderr


def test_a_wrong_name_stops_the_replacement(restore) -> None:
    result, sql = restore("--replace", answer="other")
    assert (result.returncode, sql) == (1, "")
