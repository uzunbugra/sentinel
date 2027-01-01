"""
Delete stored transactions that the account history no longer needs (#121).

``transactions_summary`` gets a row per ingested transaction. A restart reads only
the rows within 7 days of the last event of their sender or receiver (ADR 0003 §4).
This deletes the others, once they have been stored for ``--keep-days``.

    python -m sentinelflow.repository.purge_history --dry-run
    python -m sentinelflow.repository.purge_history [--keep-days 90]
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from sentinelflow.database import postgres
from sentinelflow.repository.transaction_repository import TransactionRepository

KEEP_DAYS = 90


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").strip().splitlines()[0])
    parser.add_argument(
        "--keep-days",
        type=int,
        default=KEEP_DAYS,
        help="never delete a row stored in the last DAYS days (default: %(default)s)",
        metavar="DAYS",
    )
    parser.add_argument("--dry-run", action="store_true", help="only count the rows")
    args = parser.parse_args(argv)
    if args.keep_days < 0:
        parser.error("--keep-days cannot be negative")

    stored_before = datetime.now(timezone.utc) - timedelta(days=args.keep_days)
    store = TransactionRepository(postgres.get_session_factory())
    count = store.purge(stored_before, dry_run=args.dry_run)
    print(f"{count} rows {'can be deleted' if args.dry_run else 'deleted'}")


if __name__ == "__main__":
    main()
