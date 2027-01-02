# =============================================================================
# SentinelFlow - Transaction scorer (ML-06)
# =============================================================================
"""
Joins the fs-1 account history with the loaded fraud model for the API.

``score(tx, record=False)`` is the ``risk/score`` path: it reads the history and
never changes it. ``score(tx, record=True)`` is the ingestion path: features are
computed against the history *before* the transaction, then it is recorded
(ADR 0003 §4). The history is recorded even when no model is loaded, so that a
model loaded later sees the same history it would have seen from the start.

With a store attached, every recorded transaction is also saved, and the history
is rebuilt from the store at startup. A transaction whose save failed waits in
memory: it is tried again when it is resent and with the next ingested ones.
With a ``shared`` store, what another process (the detector) saved about the two
accounts since then is loaded before each score.

A duplicate ``transaction_id`` on the ingestion path gets the vector of the
original (contract §2) while it is in a bounded cache; past the cache it is
scored against the current history. Whether a transaction is a duplicate is
decided by the history (``record`` returns False), not by the cache.
"""

from __future__ import annotations

import contextlib
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from loguru import logger

from sentinelflow.ml.features import AccountHistory, canonicalize

from .service import FraudModelService, ModelNotLoadedError, ScoreResult

DEFAULT_DUPLICATE_CACHE_SIZE = 10_000

# Transactions kept while the store fails, and how many of them one ingestion
# saves afterwards, so that no single request pays for the whole backlog.
MAX_UNSAVED = 10_000
UNSAVED_PER_INGESTION = 20

# Seconds fraction of 1-6 digits, before an offset or at the end of the string.
_ISO_FRACTION = re.compile(r"\.(\d{1,6})(?=[+-]|$)")


def parse_iso_timestamp(value: str) -> datetime:
    """``datetime.fromisoformat`` that also takes ``Z`` and short fractions on 3.10.

    Python 3.10 accepts only what ``isoformat()`` writes (0, 3 or 6 fraction
    digits, no ``Z``); 3.11 parses both. Raises ``ValueError`` like the original.
    """
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    text = _ISO_FRACTION.sub(lambda m: "." + m.group(1).ljust(6, "0"), text)
    return datetime.fromisoformat(text)


def canonical_transaction(tx: Mapping[str, Any]) -> dict[str, Any]:
    """Map a ``TransactionCreate`` dump to the canonical record (contract §1).

    Missing optional fields stay ``None``; the feature module applies defaults.
    """
    timestamp = tx.get("timestamp")
    if isinstance(timestamp, str):
        # Kafka messages carry ISO strings; unparseable ones are left to the feature module.
        with contextlib.suppress(ValueError):
            timestamp = parse_iso_timestamp(timestamp)
    if isinstance(timestamp, datetime) and timestamp.tzinfo is None:
        # Naive timestamps are UTC (contract §4: dates are UTC).
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return {
        "transaction_id": tx.get("transaction_id"),
        "timestamp": timestamp,
        "sender_account": tx.get("sender_iban"),
        "receiver_account": tx.get("receiver_iban"),
        "amount": tx.get("amount"),
        "payment_currency": tx.get("currency"),
        "received_currency": tx.get("received_currency"),
        "sender_country": tx.get("sender_country"),
        "receiver_country": tx.get("receiver_country"),
        "payment_type": tx.get("payment_type"),
    }


@dataclass(frozen=True)
class ScoredTransaction:
    """Model output for one transaction plus history context."""

    transaction_id: str
    result: ScoreResult
    history_cold_start: bool
    latency_ms: float
    duplicate: bool = False


class HistoryStore(Protocol):
    """Durable copy of the account history (``repository.TransactionRepository``)."""

    def save(self, tx: Mapping[str, Any], result: ScoreResult | None) -> None: ...

    def restore(self, history: AccountHistory) -> None: ...

    def position(self) -> int: ...

    def saved_since(
        self, accounts: Sequence[str], position: int
    ) -> tuple[int, list[dict[str, Any]]]: ...


class TransactionScorer:
    """Thread-safe history + model pair shared by the API routes."""

    def __init__(
        self,
        service: FraudModelService,
        history: AccountHistory | None = None,
        *,
        duplicate_cache_size: int = DEFAULT_DUPLICATE_CACHE_SIZE,
    ) -> None:
        self.service = service
        self.history = history if history is not None else AccountHistory()
        self._lock = threading.Lock()
        self._vectors: OrderedDict[str, tuple[np.ndarray, bool]] = OrderedDict()
        self._cache_size = duplicate_cache_size
        self._store: HistoryStore | None = None
        # Position in a shared store up to which an account is loaded; None: not shared.
        self._loaded_until: dict[str, int] | None = None
        self._restored_at = 0
        self.failed_saves = 0
        self._unsaved: OrderedDict[str, tuple[dict[str, Any], ScoreResult | None]] = OrderedDict()

    def attach_store(self, store: HistoryStore, *, shared: bool = False) -> None:
        """Save what is ingested from now on and replace the history by the stored one.

        ``shared``: another process saves transactions to the same store.
        If loading fails the error is raised and the history stays as it was.
        """
        self._store = store
        self._loaded_until = {} if shared else None
        self._restored_at = 0  # if loading fails, each account is loaded when it is scored
        restored_at = store.position() if shared else 0
        history = AccountHistory()
        store.restore(history)
        with self._lock:
            self.history = history
            self._restored_at = restored_at
            if shared:  # what was loaded until now went into the history before
                self._loaded_until = {}

    def score(self, tx: Mapping[str, Any], *, record: bool) -> ScoredTransaction | None:
        """Score ``tx`` (a ``TransactionCreate`` dump with defaults applied).

        Returns ``None`` when no model is loaded; with ``record=True`` the
        transaction is still added to the history. ``duplicate`` is True when the
        history already had this transaction and did not record it again.

        Raises:
            FeatureInputError: the transaction violates contract §1.
        """
        start = time.perf_counter()
        canonical = canonical_transaction(tx)
        tid = str(canonical["transaction_id"])
        if self._store is not None and self._loaded_until is not None:
            self._load_shared(self._store, self._loaded_until, canonical)

        duplicate = False
        recorded = False
        with self._lock:
            vector = self.history.features_for(canonical)
            cold_start = self.history.is_cold_start(canonical)
            if record:
                recorded = self.history.record(canonical)
                if recorded:
                    self._remember(tid, vector, cold_start)
                else:
                    duplicate = True
                    cached = self._vectors.get(tid)
                    if cached is not None:
                        vector, cold_start = cached

        result: ScoreResult | None = None
        try:
            result = self.service.score(vector)
        except ModelNotLoadedError:
            return None
        finally:
            latency_ms = (time.perf_counter() - start) * 1000
            # Whatever the model did, the stored history must match the live one.
            if recorded:
                self._save(tid, dict(tx), result)
            elif duplicate:
                self._save_again(tid)
        return ScoredTransaction(
            transaction_id=tid,
            result=result,
            history_cold_start=cold_start,
            latency_ms=latency_ms,
            duplicate=duplicate,
        )

    def _load_shared(
        self, store: HistoryStore, loaded_until: dict[str, int], canonical: Mapping[str, Any]
    ) -> None:
        """Add what others saved about the two accounts; without the store, score anyway."""
        _, _, *accounts = canonicalize(canonical)[:4]
        since = min(loaded_until.get(account, self._restored_at) for account in accounts)
        try:
            position, events = store.saved_since(accounts, since)
        except Exception as e:
            logger.error(f"Scoring without the latest transactions of other services: {e}")
            return
        with self._lock:
            for event in events:
                if event["transaction_id"] not in self.history:
                    self.history.record(event)
            loaded_until.update(dict.fromkeys(accounts, position))

    def _save(self, tid: str, tx: dict[str, Any], result: ScoreResult | None) -> None:
        """Store one transaction, then some of those whose save failed before."""
        if self._store is None or not self._try_save(self._store, tid, tx, result):
            return
        for _ in range(UNSAVED_PER_INGESTION):
            with self._lock:
                if not self._unsaved:
                    return
                tid, (tx, result) = self._unsaved.popitem(last=False)
            if not self._try_save(self._store, tid, tx, result):
                return

    def _save_again(self, tid: str) -> None:
        """A resent transaction is saved now if its first save failed."""
        with self._lock:
            unsaved = self._unsaved.pop(tid, None)
        if unsaved is not None:
            self._save(tid, *unsaved)

    def _try_save(
        self, store: HistoryStore, tid: str, tx: dict[str, Any], result: ScoreResult | None
    ) -> bool:
        """False when the save failed; scoring goes on and the transaction is kept.

        It joins the end of the queue, so one that keeps failing does not block
        the others.
        """
        try:
            store.save(tx, result)
            return True
        except Exception as e:
            logger.error(f"Transaction {tid} not stored for the history, will retry: {e}")
        with self._lock:
            self.failed_saves += 1
            self._unsaved[tid] = (tx, result)
            dropped = None
            if len(self._unsaved) > MAX_UNSAVED:
                dropped, _ = self._unsaved.popitem(last=False)
        if dropped is not None:
            logger.error(f"Transaction {dropped} will be missing from the history after a restart")
        return False

    def _remember(self, tid: str, vector: np.ndarray, cold_start: bool) -> None:
        self._vectors[tid] = (vector, cold_start)
        if len(self._vectors) > self._cache_size:
            self._vectors.popitem(last=False)


def build_scorer(model_dir: str | Path | None = None) -> TransactionScorer:
    """The scorer of a serving process (API or detector): one model, empty history.

    ``model_dir`` defaults to ``SENTINELFLOW_MODEL_DIR``. The model is not loaded
    yet; call ``scorer.service.load()`` at startup.
    """
    from sentinelflow.config import get_settings
    from sentinelflow.ml.features import FEATURE_NAMES, FEATURE_SET_VERSION

    service = FraudModelService(
        model_dir if model_dir is not None else get_settings().serving.dir,
        feature_set_version=FEATURE_SET_VERSION,
        feature_names=FEATURE_NAMES,
    )
    return TransactionScorer(service)
