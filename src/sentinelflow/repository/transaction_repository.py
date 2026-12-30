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

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from loguru import logger
from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from sentinelflow.database.models import TransactionSummaryModel
from sentinelflow.ml.features import AccountHistory, canonicalize
from sentinelflow.ml.features.spec import MAX_WINDOW_NS
from sentinelflow.ml.serving import ScoreResult, TransactionScorer, canonical_transaction

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_WINDOW = timedelta(microseconds=MAX_WINDOW_NS // 1000)


def _text(tx: Mapping[str, Any], field: str, default: str = "") -> str:
    """A display field cut to its column; Kafka messages are not length-checked."""
    length = getattr(TransactionSummaryModel.__table__.c[field].type, "length", None)
    return str(tx.get(field) or default)[:length]


class TransactionRepository:
    """History store of a :class:`TransactionScorer`."""

    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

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
        with self._session_factory() as session:
            try:
                session.execute(
                    insert(TransactionSummaryModel).values(**row).on_conflict_do_nothing()
                )
            except (DataError, ValueError) as e:  # ValueError: psycopg2 on a NUL character
                reason = e.orig if isinstance(e, DataError) else e
                logger.error(f"Transaction {tid!r} does not fit the history table: {reason}")
                return
            session.commit()

    def restore(self, history: AccountHistory) -> None:
        """Record every stored event that the running service would still hold.

        The window ends at each account's own last event, like the pruning of
        ``AccountHistory``, not at the current time: the last event before a long
        pause still counts for ``sender_seconds_since_prev``.
        """
        t = TransactionSummaryModel
        ranked = select(
            t.transaction_id,
            t.timestamp,
            t.sender_iban,
            t.receiver_iban,
            t.amount,
            t.currency,
            func.max(t.timestamp).over(partition_by=t.sender_iban).label("last_sent"),
            func.max(t.timestamp).over(partition_by=t.receiver_iban).label("last_received"),
        ).subquery()
        c = ranked.c
        query = (
            select(ranked)
            .where(
                or_(c.timestamp >= c.last_sent - _WINDOW, c.timestamp >= c.last_received - _WINDOW)
            )
            # The history orders ids by code point, not by the database locale.
            .order_by(c.timestamp, c.transaction_id.collate("C"))
            .execution_options(yield_per=5000)
        )
        with self._session_factory() as session:
            # Loading a large table may take longer than a request is allowed to.
            session.execute(text("SET LOCAL statement_timeout = 0"))
            for row in session.execute(query).mappings():
                history.record(canonical_transaction(dict(row)))


def persist_history(scorer: TransactionScorer) -> bool:
    """Load the stored history into ``scorer`` and store what it ingests from now on.

    Called once at startup, after the database is ready. A failed load is logged
    and leaves the history empty; new transactions are still stored.
    """
    from sentinelflow.database.postgres import get_session_factory

    try:
        scorer.attach_store(TransactionRepository(get_session_factory()))
    except Exception as e:
        logger.error(f"Account history could not be loaded, starting empty: {e}")
        return False
    logger.info(f"Account history loaded: {scorer.history.recorded} transactions")
    return True
