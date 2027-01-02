"""Scorer with a history store (SF-605): what is saved, and that a failing store is harmless."""

from __future__ import annotations

from pathlib import Path

import pytest
from ml_artifacts import MODEL_VERSION, metadata_for, train_booster, write_artifact

from sentinelflow.ml.serving import TransactionScorer, build_scorer

pytest.importorskip("lightgbm")

TX = {
    "transaction_id": "TXN-1",
    "sender_iban": "TR330006100519786457841326",
    "receiver_iban": "TR110006400000468521793064",
    "amount": 5000.0,
    "currency": "TRY",
    "timestamp": "2026-11-05T10:00:00+00:00",
}


class FakeStore:
    def __init__(self, stored: list[dict] | None = None, broken: bool = False) -> None:
        self.stored = stored or []
        self.broken = broken
        self.rejected: set[str] = set()
        self.saved: list[tuple[str, str | None]] = []

    def save(self, tx, result) -> None:
        if self.broken or tx["transaction_id"] in self.rejected:
            raise RuntimeError("database is down")
        self.saved.append((tx["transaction_id"], result.model_version if result else None))

    def position(self) -> int:
        if self.broken:
            raise RuntimeError("database is down")
        return 0

    def saved_since(self, accounts, position) -> tuple[int, list[dict]]:
        from sentinelflow.ml.serving import canonical_transaction

        if self.broken:
            raise RuntimeError("database is down")
        return 0, [canonical_transaction(tx) for tx in self.stored]

    def restore(self, history) -> None:
        from sentinelflow.ml.serving import canonical_transaction

        for tx in self.stored:
            history.record(canonical_transaction(tx))
        if self.broken:
            raise RuntimeError("database is down")


@pytest.fixture()
def scorer(tmp_path: Path) -> TransactionScorer:
    text = train_booster().model_to_string()
    scorer = build_scorer(
        write_artifact(tmp_path / "model", model_text=text, metadata=metadata_for(text))
    )
    scorer.service.load()
    return scorer


def test_ingestion_is_saved_once_with_its_model(scorer: TransactionScorer) -> None:
    store = FakeStore()
    scorer.attach_store(store)
    scorer.score(TX, record=True)
    assert scorer.score(TX, record=True).duplicate
    assert store.saved == [("TXN-1", MODEL_VERSION)]


def test_risk_score_never_writes(scorer: TransactionScorer) -> None:
    store = FakeStore()
    scorer.attach_store(store)
    assert scorer.score(TX, record=False) is not None
    assert store.saved == []


def test_risk_score_sees_what_another_process_stored(scorer: TransactionScorer) -> None:
    store = FakeStore()
    scorer.attach_store(store, shared=True)
    assert scorer.score(TX, record=False).history_cold_start
    store.stored = [{**TX, "transaction_id": "KAFKA-1"}]
    for _ in range(2):
        assert not scorer.score(TX, record=False).history_cold_start
    assert (scorer.history.recorded, scorer.history.duplicates) == (1, 0)
    assert store.saved == []


def test_risk_score_answers_while_the_shared_store_is_down(scorer: TransactionScorer) -> None:
    store = FakeStore()
    scorer.attach_store(store, shared=True)
    store.broken = True
    assert scorer.score(TX, record=False) is not None


def test_history_is_saved_without_a_model(tmp_path: Path) -> None:
    scorer, store = build_scorer(tmp_path / "missing"), FakeStore()
    scorer.attach_store(store)
    assert scorer.score(TX, record=True) is None
    assert store.saved == [("TXN-1", None)]


def test_failing_save_does_not_stop_scoring(scorer: TransactionScorer) -> None:
    store = FakeStore()
    scorer.attach_store(store)
    store.broken = True
    assert scorer.score(TX, record=True) is not None
    assert scorer.history.recorded == 1


def _ids(store: FakeStore) -> list[str]:
    return [tid for tid, _ in store.saved]


def _ingest(scorer: TransactionScorer, *numbers: int) -> None:
    for n in numbers:
        scorer.score({**TX, "transaction_id": f"TXN-{n}"}, record=True)


def test_failed_save_is_repeated_when_the_transaction_is_resent(scorer: TransactionScorer) -> None:
    store = FakeStore()
    scorer.attach_store(store)
    store.broken = True
    _ingest(scorer, 1, 1)
    store.broken = False
    assert scorer.score(TX, record=True).duplicate
    assert scorer.score(TX, record=True).duplicate
    assert store.saved == [("TXN-1", MODEL_VERSION)]


def test_failed_saves_are_repeated_with_the_next_transactions(
    scorer: TransactionScorer, monkeypatch
) -> None:
    """The Kafka path never resends; the backlog is spread over the next ones."""
    monkeypatch.setattr("sentinelflow.ml.serving.scorer.UNSAVED_PER_INGESTION", 2)
    store = FakeStore()
    scorer.attach_store(store)
    store.broken = True
    _ingest(scorer, 1, 2, 3, 4, 5)
    store.broken = False
    _ingest(scorer, 6)
    assert _ids(store) == ["TXN-6", "TXN-1", "TXN-2"]
    _ingest(scorer, 7, 8, 9)
    assert sorted(_ids(store)) == [f"TXN-{n}" for n in range(1, 10)]


def test_a_transaction_that_keeps_failing_does_not_block_the_others(
    scorer: TransactionScorer,
) -> None:
    store = FakeStore()
    scorer.attach_store(store)
    store.broken = True
    _ingest(scorer, 1, 2, 3)
    store.broken, store.rejected = False, {"TXN-1"}
    _ingest(scorer, 4, 5)
    assert sorted(_ids(store)) == ["TXN-2", "TXN-3", "TXN-4", "TXN-5"]


def test_the_oldest_unsaved_transaction_is_dropped_first(
    scorer: TransactionScorer, monkeypatch
) -> None:
    monkeypatch.setattr("sentinelflow.ml.serving.scorer.MAX_UNSAVED", 2)
    store = FakeStore()
    scorer.attach_store(store)
    store.broken = True
    _ingest(scorer, 1, 2, 3)
    store.broken = False
    _ingest(scorer, 4)
    assert _ids(store) == ["TXN-4", "TXN-2", "TXN-3"]


def test_stored_transaction_is_a_duplicate_after_a_restart(scorer: TransactionScorer) -> None:
    scorer.attach_store(FakeStore(stored=[TX]))
    scored = scorer.score(TX, record=True)
    assert scored.duplicate
    assert scorer.history.recorded == 1


def test_failed_load_leaves_no_partial_history(scorer: TransactionScorer) -> None:
    store = FakeStore(stored=[TX], broken=True)
    with pytest.raises(RuntimeError):
        scorer.attach_store(store)
    assert scorer.history.recorded == 0
    store.broken = False
    scorer.score(TX, record=True)
    assert store.saved == [("TXN-1", MODEL_VERSION)]


@pytest.mark.parametrize("database", [True, False])
def test_detector_needs_postgres_for_the_history(monkeypatch, scorer, database: bool) -> None:
    pytest.importorskip("confluent_kafka")
    from sentinelflow.processor.detector import FraudDetectorService, service

    calls: list[TransactionScorer] = []
    monkeypatch.setattr(service, "persist_history", calls.append)
    detector = FraudDetectorService(scorer=scorer)
    detector._alert_writer = object() if database else None
    detector._init_history()
    assert calls == ([scorer] if database else [])
