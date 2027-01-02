# =============================================================================
# SentinelFlow - Transaction Repository (persistent account history, SF-605)
# =============================================================================
"""
Stores ingested transactions in ``transactions_summary`` and rebuilds the fs-1
account history from them when a service starts (ADR 0003 §4).

What is stored for the history (id, time, accounts, amount) is what the history
itself recorded, so a rebuilt history gives the same feature vectors. Times are
kept to the microsecond, the resolution of PostgreSQL.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from loguru import logger
from sqlalchemy import ColumnElement, Subquery, delete, func, not_, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from sentinelflow.database.models import TransactionSummaryModel
from sentinelflow.ml.features import AccountHistory, canonicalize
from sentinelflow.ml.features.spec import MAX_WINDOW_NS
from sentinelflow.ml.serving import ScoreResult, TransactionScorer, canonical_transaction

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_WINDOW = timedelta(microseconds=MAX_WINDOW_NS // 1000)
PURGE_BATCH = 1000

# The oldest database transaction that is still open, or the next one. Everything
# before it is finished: a later read sees its rows, if it has any.
_POSITION = "CAST(CAST(pg_snapshot_xmin(pg_current_snapshot()) AS text) AS bigint)"

# By the database transaction that wrote the row (``xmin``) and not by a time: a commit
# can take long, and then a row appears behind rows with a later time. ``age`` compares
# two transaction ids also after their numbers start again.
_SAVED_SINCE = text(f"""
    SELECT here.position, t.transaction_id, t.timestamp, t.sender_iban, t.receiver_iban,
           t.amount, t.currency
    FROM (SELECT {_POSITION} AS position) AS here
    LEFT JOIN transactions_summary AS t
      ON (t.sender_iban = ANY(:accounts) OR t.receiver_iban = ANY(:accounts))
     AND age(t.xmin) <= age(CAST(CAST(:position AS xid8) AS xid))
    ORDER BY t.timestamp, t.transaction_id COLLATE "C"
""")


def _text(tx: Mapping[str, Any], field: str, default: str = "") -> str:
    """A display field cut to its column; Kafka messages are not length-checked."""
    length = getattr(TransactionSummaryModel.__table__.c[field].type, "length", None)
    return str(tx.get(field) or default)[:length]


def _history_rows() -> tuple[Subquery, ColumnElement[bool]]:
    """The stored rows, and the condition for those that a restarted service needs.

    The window ends at each account's own last event, like the pruning of
    ``AccountHistory``, not at the current time: the last event before a long
    pause still counts for ``sender_seconds_since_prev``. A row that is not needed
    stays that way, because the last event of an account only moves forward.
    """
    t = TransactionSummaryModel
    rows = select(
        t.transaction_id,
        t.timestamp,
        t.sender_iban,
        t.receiver_iban,
        t.amount,
        t.currency,
        t.processed_at,
        func.max(t.timestamp).over(partition_by=t.sender_iban).label("last_sent"),
        func.max(t.timestamp).over(partition_by=t.receiver_iban).label("last_received"),
    ).subquery()
    c = rows.c
    return rows, or_(c.timestamp >= c.last_sent - _WINDOW, c.timestamp >= c.last_received - _WINDOW)


def account_payments(session: Session, iban: str, limit: int) -> list[TransactionSummaryModel]:
    """The latest stored payments that an account sent or received, newest first."""
    t = TransactionSummaryModel
    query = (
        select(t)
        .where(or_(t.sender_iban == iban, t.receiver_iban == iban))
        .order_by(t.timestamp.desc(), t.transaction_id)
        .limit(limit)
    )
    return list(session.scalars(query))


class TransactionRepository:
    """History store of a :class:`TransactionScorer`."""

    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

    @contextmanager
    def _one_statement(self) -> Iterator[Session]:
        """A session without BEGIN and COMMIT around its statement.

        For what runs with every transaction: each message to the database counts
        when many requests wait for their turn.
        """
        with self._session_factory() as session:
            session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
            yield session

    def save(self, tx: Mapping[str, Any], result: ScoreResult | None) -> None:
        """Store one ingested transaction; an id that is already stored is left as it is.

        ``detector_versions`` is empty when no model scored the transaction; the
        ``fraud_score`` column cannot be null. A row the table can never hold (an
        account longer than its column, a character PostgreSQL cannot store) is
        logged and skipped: trying it again would not help. Any other error is raised.
        """
        tid, ts_ns, sender, receiver, amount, *_ = canonicalize(canonical_transaction(tx))
        row = {
            "transaction_id": tid,
            "timestamp": _EPOCH + timedelta(microseconds=ts_ns // 1000),
            "sender_iban": sender,
            "receiver_iban": receiver,
            "amount": amount,
            "currency": _text(tx, "currency", "TRY"),
            "sender_name": _text(tx, "sender_name"),
            "sender_city": _text(tx, "sender_city"),
            "receiver_name": _text(tx, "receiver_name"),
            "receiver_city": _text(tx, "receiver_city"),
            "description": _text(tx, "description"),
            "channel": _text(tx, "channel", "web"),
        }
        if result is not None:
            row["is_fraud"] = result.is_fraud
            row["fraud_score"] = result.score
            row["detector_versions"] = {"ml_model": result.model_version}
        with self._one_statement() as session:
            try:
                session.execute(
                    insert(TransactionSummaryModel).values(**row).on_conflict_do_nothing()
                )
            except (DataError, ValueError) as e:  # ValueError: psycopg2 on a NUL character
                reason = e.orig if isinstance(e, DataError) else e
                logger.error(f"Transaction {tid!r} does not fit the history table: {reason}")

    def restore(self, history: AccountHistory) -> None:
        """Record every stored event that the running service would still hold."""
        rows, needed = _history_rows()
        query = (
            select(rows)
            .where(needed)
            # The history orders ids by code point, not by the database locale.
            .order_by(rows.c.timestamp, rows.c.transaction_id.collate("C"))
            .execution_options(yield_per=5000)
        )
        with self._session_factory() as session:
            # Loading a large table may take longer than a request is allowed to.
            session.execute(text("SET LOCAL statement_timeout = 0"))
            for row in session.execute(query).mappings():
                history.record(canonical_transaction(dict(row)))

    def position(self) -> int:
        """Where a read that starts now stands; for ``saved_since``."""
        with self._session_factory() as session:
            return session.scalars(text(f"SELECT {_POSITION}")).one()

    def saved_since(
        self, accounts: Sequence[str], position: int
    ) -> tuple[int, list[dict[str, Any]]]:
        """What a read at ``position`` may have missed of these accounts, and the next position."""
        with self._one_statement() as session:
            values = {"accounts": list(accounts), "position": str(position)}
            rows = session.execute(_SAVED_SINCE, values).mappings().all()
        # The first row is there without a payment too, only for the position.
        events = [canonical_transaction(dict(row)) for row in rows if row["transaction_id"]]
        return rows[0]["position"], events

    def purge(self, stored_before: datetime, *, dry_run: bool = False) -> int:
        """Delete the rows that no restart needs and that were stored before a time.

        Safe while the services run: rows go in small transactions, by primary key.
        Returns the number of rows (with ``dry_run`` only counted).
        """
        rows, needed = _history_rows()
        query = select(rows.c.transaction_id).where(
            not_(needed), rows.c.processed_at < stored_before
        )
        count = 0
        with self._session_factory() as reader, self._session_factory() as writer:
            reader.execute(text("SET LOCAL statement_timeout = 0"))
            result = reader.scalars(query.execution_options(yield_per=PURGE_BATCH))
            for ids in result.partitions():
                if not dry_run:
                    t = TransactionSummaryModel
                    writer.execute(delete(t).where(t.transaction_id.in_(ids)))
                    writer.commit()
                count += len(ids)
        return count


def persist_history(scorer: TransactionScorer, *, shared: bool = False) -> bool:
    """Load the stored history into ``scorer`` and store what it ingests from now on.

    ``shared``: keep up with what other processes store (see ``TransactionScorer``).
    Called once at startup, after the database is ready. A failed load is logged
    and leaves the history empty; new transactions are still stored.
    """
    from sentinelflow.database.postgres import get_session_factory

    try:
        scorer.attach_store(TransactionRepository(get_session_factory()), shared=shared)
    except Exception as e:
        logger.error(f"Account history could not be loaded, starting empty: {e}")
        return False
    logger.info(f"Account history loaded: {scorer.history.recorded} transactions")
    return True
