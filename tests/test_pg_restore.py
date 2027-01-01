"""deploy/backup/pg_restore.sh: a broken dump leaves the production database alone."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "deploy" / "backup" / "pg_restore.sh"
# Stands in for docker: writes the SQL it gets to $LOG instead of running it.
DOCKER = """#!/usr/bin/env bash
case "$*" in
  ps*) echo "$RUNNING" ;;
  *POSTGRES_DB*) printf prod ;;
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
    log.touch()

    def _restore(*args: str, restore_exit: int = 0, running: str = "", answer: str = "prod"):
        environment = {
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "LOG": str(log),
            "RESTORE_EXIT": str(restore_exit),
            "RUNNING": running,
        }
        result = subprocess.run(
            ["bash", str(SCRIPT), str(tmp_path / "x.dump"), *args],
            env=environment,
            input=f"{answer}\n",
            capture_output=True,
            text=True,
        )
        return result, log.read_text()

    return _restore


def test_a_broken_dump_does_not_touch_production(restore) -> None:
    result, sql = restore("--replace", restore_exit=1)
    assert result.returncode == 1
    assert "'prod' was not changed" in result.stderr
    assert '"prod"' not in sql
    assert 'DROP DATABASE "prod_restoring"' in sql


def test_the_databases_are_swapped_after_the_restore(restore) -> None:
    result, sql = restore("--replace")
    assert result.returncode == 0, result.stderr
    steps = [
        '--dbname="prod_restoring"',
        'ALTER DATABASE "prod" RENAME TO "prod_replaced"',
        'ALTER DATABASE "prod_restoring" RENAME TO "prod"',
        'DROP DATABASE "prod_replaced"',
    ]
    places = [sql.index(step) for step in steps]
    assert places == sorted(places)


@pytest.mark.parametrize("service", ["sentinelflow-api", "sentinelflow-detector"])
def test_a_running_service_stops_the_replacement(restore, service) -> None:
    result, sql = restore("--replace", running=service)
    assert (result.returncode, sql) == (1, "")
    assert f"{service} is running" in result.stderr


def test_a_wrong_name_stops_the_replacement(restore) -> None:
    result, sql = restore("--replace", answer="other")
    assert (result.returncode, sql) == (1, "")
