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
        self.saved: list[tuple[str, str | None]] = []

    def save(self, tx, result) -> None:
        if self.broken:
            raise RuntimeError("database is down")
        self.saved.append((tx["transaction_id"], result.model_version if result else None))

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
