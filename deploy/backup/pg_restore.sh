#!/usr/bin/env bash
# =============================================================================
# SentinelFlow — restore a PostgreSQL backup (SF-508)
# =============================================================================
# Usage:
#   deploy/backup/pg_restore.sh <dump-file>                 # restore test
#   deploy/backup/pg_restore.sh <dump-file> --into <db>     # into a NEW database
#   deploy/backup/pg_restore.sh <dump-file> --replace       # REAL restore
#
# Default (restore test): creates an empty database `sentinelflow_restore_test_...`,
# restores into it, prints row counts of the main tables and the elapsed time,
# then drops it. The production database is not touched.
#
# --into restores into a database that must not exist yet; it never drops
# anything and refuses the production database (use --replace for that).
#
# --replace restores next to the production database and swaps the two only when
# the whole dump was read, so a broken dump changes nothing. It needs free disk
# space for both.
#
# A run drops only databases that it created itself: their names are its own, so
# two restores at the same time do not touch each other's. Stop the API and the detector first (docker compose ... stop
# api detector) and take a fresh backup; see deploy/README.md "Yedekten dönme".
# =============================================================================
set -euo pipefail

PG_CONTAINER="${PG_CONTAINER:-sentinelflow-postgres}"

usage() { sed -n '5,8p' "$0"; exit 2; }
[ $# -ge 1 ] || usage
dump="$1"; shift
[ -f "$dump" ] || { echo "no such file: $dump" >&2; exit 2; }

# Not derived from the production name: PostgreSQL cuts names to 63 bytes, and a
# suffix that is cut off would leave the production database itself.
run="$(date -u +%Y%m%d%H%M%S)_$$_$RANDOM"
mode=test
target="sentinelflow_restore_test_$run"
case "${1:-}" in
  "") ;;
  --into) [ -n "${2:-}" ] || usage; mode=into; target="$2" ;;
  --replace) mode=replace; target="sentinelflow_restoring_$run" ;;
  *) usage ;;
esac

psql_c() {  # run SQL against the maintenance database `postgres`
  docker exec -i "$PG_CONTAINER" sh -c 'psql -v ON_ERROR_STOP=1 -q --username="$POSTGRES_USER" --dbname=postgres' <<<"$1"
}

prod_db="$(docker exec "$PG_CONTAINER" sh -c 'printf %s "$POSTGRES_DB"')"
[ -n "$prod_db" ] || { echo "cannot read POSTGRES_DB from $PG_CONTAINER" >&2; exit 1; }
prod_db="${prod_db:0:63}"  # the server knows a longer name only by this part

if [ "$mode" = replace ]; then
  case "$prod_db" in *[!a-z0-9_]*) echo "unsupported database name: $prod_db" >&2; exit 1 ;; esac
  # Both write to the database, and both create its tables when they are missing.
  for service in sentinelflow-api sentinelflow-detector; do
    if docker ps --format '{{.Names}}' | grep -qx "$service"; then
      echo "$service is running; stop it before --replace" >&2
      exit 1
    fi
  done
  read -r -p "Replace database '$prod_db' with $(basename "$dump")? Type the database name: " answer
  [ "$answer" = "$prod_db" ] || { echo "aborted"; exit 1; }
fi

case "$target" in *[!a-z0-9_]*|"") echo "invalid database name: $target" >&2; exit 2 ;; esac
[ "${#target}" -le 63 ] || { echo "database name longer than 63 characters: $target" >&2; exit 2; }

if [ "$mode" != replace ]; then
  # Only --replace may touch the production database (it checks the API is
  # stopped and asks for the name). postgres/template* are never targets.
  case "$target" in
    "$prod_db"|postgres|template0|template1)
      echo "refusing to restore into '$target'; use --replace to restore the production database" >&2
      exit 1 ;;
  esac
fi

if [ "$mode" = into ]; then
  exists="$(docker exec -i "$PG_CONTAINER" sh -c 'psql -At --username="$POSTGRES_USER" --dbname=postgres'     <<<"SELECT 1 FROM pg_database WHERE datname = '$target';")"
  if [ -n "$exists" ]; then
    echo "database '$target' already exists; --into only creates a new database (pick another name or drop it yourself)" >&2
    exit 1
  fi
fi

started=$(date +%s)
# However the run ends, it leaves no database behind that only it needs.
mine=""
cleanup() { [ -z "$mine" ] || psql_c "DROP DATABASE IF EXISTS \"$mine\" WITH (FORCE);"; }
trap cleanup EXIT
psql_c "CREATE DATABASE \"$target\";"  # fails if it exists: never somebody else's
mine="$target"
if ! docker exec -i "$PG_CONTAINER" sh -c \
  "pg_restore --username=\"\$POSTGRES_USER\" --dbname=\"$target\" --no-owner --exit-on-error" \
  < "$dump"; then
  echo "could not restore $(basename "$dump"); '$prod_db' was not changed" >&2
  exit 1
fi
if [ "$mode" = into ]; then
  mine=""  # it is the user's now
elif [ "$mode" = replace ]; then
  old="sentinelflow_replaced_$run"
  # In one transaction: no moment without a production database. A rename needs
  # the database without connections.
  psql_c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$prod_db';
    BEGIN;
    ALTER DATABASE \"$prod_db\" RENAME TO \"$old\";
    ALTER DATABASE \"$target\" RENAME TO \"$prod_db\";
    COMMIT;" >/dev/null
  psql_c "DROP DATABASE \"$old\" WITH (FORCE);"
  target="$prod_db"
  mine=""
fi
elapsed=$(( $(date +%s) - started ))

echo "restored $(basename "$dump") into '$target' in ${elapsed}s"
docker exec -i "$PG_CONTAINER" sh -c "psql -q --username=\"\$POSTGRES_USER\" --dbname=\"$target\"" <<'SQL'
SELECT relname AS table, n_live_tup AS rows
FROM pg_stat_user_tables ORDER BY relname;
SQL
# pg_stat counters fill in lazily; exact counts for the tables that matter:
docker exec -i "$PG_CONTAINER" sh -c "psql -q -At --username=\"\$POSTGRES_USER\" --dbname=\"$target\"" <<'SQL'
SELECT 'users=' || count(*) FROM users;
SELECT 'alerts=' || count(*) FROM alerts;
SELECT 'cases=' || count(*) FROM cases;
SQL

if [ "$mode" = test ]; then
  cleanup
  mine=""
  echo "dropped restore-test database '$target'"
fi
