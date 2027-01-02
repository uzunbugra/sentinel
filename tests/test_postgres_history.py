"""Persistent account history on a real PostgreSQL (SF-605).

Same disposable database and rules as ``test_postgres_cases.py``.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import create_engine, delete, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from test_postgres_cases import POSTGRES_URL, _reset_schema, pytestmark  # noqa: F401

from sentinelflow.database import postgres
from sentinelflow.database.models import Base, TransactionSummaryModel
from sentinelflow.ml.features import AccountHistory
from sentinelflow.ml.serving import (
    ScoreResult,
    TransactionScorer,
    build_scorer,
    canonical_transaction,
)
from sentinelflow.repository import purge_history, transaction_repository
from sentinelflow.repository.transaction_repository import TransactionRepository

T0 = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)
RESULT = ScoreResult(
    model_version="m-1",
    feature_set_version="fs-1",
    score=0.7,
    threshold=0.5,
    is_fraud=True,
    base_value=0.0,
    top_features=(),
)


@pytest.fixture()
def factory() -> Iterator[sessionmaker[Session]]:
    engine: Engine = create_engine(POSTGRES_URL)
    _reset_schema(engine)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    engine.dispose()


def _tx(number: int, when: datetime, sender: int = 1, receiver: int = 2, **extra) -> dict:
    return {
        "transaction_id": f"T{number}",
        "sender_iban": f"TR{sender:024d}",
        "sender_name": "Gönderen",
        "receiver_iban": f"TR{receiver:024d}",
        "receiver_name": "Alıcı",
        "amount": 10.1 + number / 3,
        "currency": "TRY",
        "timestamp": when,
        **extra,
    }


def _stream(seed: int, count: int) -> list[dict]:
    """Busy hours, pauses of up to 12 days, equal times, late arrivals and repeats."""
    rng = random.Random(seed)
    now, rows = T0, []
    for i in range(count):
        gap = rng.choice([0, 0, 40, 3600, 86_400]) if i % 60 else rng.uniform(6, 12) * 86_400
        now += timedelta(seconds=gap, microseconds=rng.randrange(1000) if gap else 0)
        late = timedelta(hours=rng.uniform(1, 400)) if rng.random() < 0.05 else timedelta()
        sender, receiver = rng.sample(range(12), 2)
        rows.append(_tx(i, now - late, sender, receiver))
        if rng.random() < 0.05:
            rows.append(rng.choice(rows))
    return rows


def _state(history: AccountHistory) -> tuple:
    def sides(accounts: dict) -> dict:
        return {k: (s.keys, s.counterparties, s.amounts, s.last_key) for k, s in accounts.items()}

    return sides(history._out), sides(history._in), history._seen, history._latest_ns


def _restarted(factory, model_dir: Path) -> TransactionScorer:
    scorer = build_scorer(model_dir)
    scorer.attach_store(TransactionRepository(factory))
    return scorer


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_restarts_do_not_change_the_feature_vectors(factory, tmp_path, seed: int) -> None:
    """Acceptance of SF-605: same stream, same vectors, with and without restarts."""
    rows = _stream(seed, 240)
    plain = build_scorer(tmp_path)
    scorer = _restarted(factory, tmp_path)
    for i, tx in enumerate(rows):
        if i % 35 == 34:
            scorer = _restarted(factory, tmp_path)
            assert _state(scorer.history) == _state(plain.history)
        canonical = canonical_transaction(tx)
        np.testing.assert_array_equal(
            scorer.history.features_for(canonical), plain.history.features_for(canonical)
        )
        assert scorer.history.is_cold_start(canonical) == plain.history.is_cold_start(canonical)
        plain.score(tx, record=True)
        scorer.score(tx, record=True)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_api_scores_with_what_the_detector_stored(factory, tmp_path, seed: int) -> None:
    """Transactions reach either service; the API sees the vectors of a single service."""
    rng = random.Random(seed)
    plain, detector = build_scorer(tmp_path), _restarted(factory, tmp_path)
    api = build_scorer(tmp_path)
    api.attach_store(TransactionRepository(factory), shared=True)
    for tx in _stream(seed, 240):
        canonical = canonical_transaction(tx)
        api.score(tx, record=False)
        np.testing.assert_array_equal(
            api.history.features_for(canonical), plain.history.features_for(canonical)
        )
        assert api.history.is_cold_start(canonical) == plain.history.is_cold_start(canonical)
        plain.score(tx, record=True)
        (api if rng.random() < 0.3 else detector).score(tx, record=True)


@pytest.mark.parametrize("loaded", ["at the start", "before a score"])
def test_the_api_sees_a_payment_whose_commit_took_long(factory, tmp_path, loaded: str) -> None:
    """Later payments of the account are stored, seen and scored in between."""
    detector, late, table = _restarted(factory, tmp_path), factory(), TransactionSummaryModel
    TransactionRepository(factory).save(_tx(1, T0), RESULT)
    with factory.begin() as session:
        row = session.execute(delete(table).returning(*table.__table__.c)).mappings().one()
    an_hour_ago = {"processed_at": datetime.now(timezone.utc) - timedelta(hours=1)}
    late.execute(insert(table).values({**row, **an_hour_ago}))  # written, but nobody sees it

    api = build_scorer(tmp_path)
    if loaded == "before a score":
        api.attach_store(TransactionRepository(factory), shared=True)
    detector.score(_tx(2, T0 + timedelta(minutes=5)), record=True)
    if loaded == "at the start":
        api.attach_store(TransactionRepository(factory), shared=True)
    for minute in (6, 7):
        api.score(_tx(9, T0 + timedelta(minutes=minute)), record=False)
    assert api.history.recorded == 1

    late.commit()
    late.close()
    api.score(_tx(9, T0 + timedelta(minutes=8)), record=False)
    assert api.history.recorded == 2


@pytest.mark.parametrize("resend", [True, False])
def test_database_outage_does_not_change_the_vectors_after_a_restart(
    factory, tmp_path, resend: bool
) -> None:
    """Outage, then a resent or simply the next transaction, then a restart (#120 review)."""
    down = False

    def flaky() -> Session:
        if down:
            raise OperationalError("INSERT", {}, Exception("server closed the connection"))
        return factory()

    rows = _stream(4, 60)
    plain = build_scorer(tmp_path)
    scorer = build_scorer(tmp_path)
    scorer.attach_store(TransactionRepository(flaky))
    for i, tx in enumerate(rows):
        down = 20 <= i < 35
        plain.score(tx, record=True)
        scorer.score(tx, record=True)
        if i == 34 and resend:
            down = False
            for lost in rows[20:35]:
                scorer.score(lost, record=True)
            break

    restarted = _restarted(factory, tmp_path)
    assert _state(restarted.history) == _state(plain.history)
    probe = canonical_transaction(_tx(9999, T0 + timedelta(days=60), 3, 4))
    np.testing.assert_array_equal(
        restarted.history.features_for(probe), plain.history.features_for(probe)
    )


@pytest.mark.parametrize("change", [{"sender_iban": "X" * 40}, {"sender_name": "a\x00b"}])
def test_row_that_never_fits_is_skipped(factory, change: dict) -> None:
    store = TransactionRepository(factory)
    store.save({**_tx(1, T0), **change}, None)
    store.save(_tx(2, T0), None)
    with factory() as session:
        assert session.scalars(select(TransactionSummaryModel.transaction_id)).all() == ["T2"]


def test_last_event_before_a_long_pause_is_loaded(factory, tmp_path) -> None:
    store = TransactionRepository(factory)
    store.save(_tx(1, T0), None)
    store.save(_tx(2, T0 + timedelta(days=30), sender=5, receiver=6), None)
    after = canonical_transaction(_tx(3, T0 + timedelta(days=30)))
    vector = _restarted(factory, tmp_path).history.features_for(after)
    assert vector[-1] == 30 * 86_400  # sender_seconds_since_prev


def test_events_no_window_can_reach_are_not_loaded(factory, tmp_path) -> None:
    store = TransactionRepository(factory)
    for i in range(20):
        store.save(_tx(i, T0 + timedelta(days=i)), None)
    assert _restarted(factory, tmp_path).history.recorded == 8


def test_future_date_does_not_hide_the_other_accounts(factory, tmp_path) -> None:
    store = TransactionRepository(factory)
    store.save(_tx(1, T0), None)
    store.save(_tx(2, T0 + timedelta(days=9000), sender=5, receiver=6), None)
    assert _restarted(factory, tmp_path).history.recorded == 2


def _stored(factory) -> set[str]:
    with factory() as session:
        return set(session.scalars(select(TransactionSummaryModel.transaction_id)))


TOMORROW = datetime.now(timezone.utc) + timedelta(days=1)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_purge_does_not_change_the_feature_vectors(factory, tmp_path, monkeypatch, seed) -> None:
    """Acceptance of #121: purge while the service runs, restart, same vectors."""
    monkeypatch.setattr(transaction_repository, "PURGE_BATCH", 7)
    store = TransactionRepository(factory)
    rows = _stream(seed, 240)
    plain = build_scorer(tmp_path)
    scorer = _restarted(factory, tmp_path)
    purged = 0
    for i, tx in enumerate(rows):
        if i % 35 == 34:
            count = store.purge(TOMORROW, dry_run=True)
            before = _stored(factory)
            assert store.purge(TOMORROW) == count == len(before) - len(_stored(factory))
            assert store.purge(TOMORROW) == 0
            purged += count
        if i % 70 == 69:
            scorer = _restarted(factory, tmp_path)
            assert _state(scorer.history) == _state(plain.history)
        canonical = canonical_transaction(tx)
        np.testing.assert_array_equal(
            scorer.history.features_for(canonical), plain.history.features_for(canonical)
        )
        plain.score(tx, record=True)
        scorer.score(tx, record=True)
    assert purged > 7


def test_purge_keeps_the_last_event_of_a_quiet_account(factory) -> None:
    store = TransactionRepository(factory)
    store.save(_tx(1, T0 - timedelta(days=400), sender=1, receiver=2), None)
    store.save(_tx(2, T0 - timedelta(days=300), sender=1, receiver=3), None)
    store.save(_tx(3, T0, sender=4, receiver=2), None)
    # T1 is neither the last one sent by 1 nor the last one received by 2.
    assert store.purge(TOMORROW) == 1
    assert _stored(factory) == {"T2", "T3"}


def test_purge_keeps_rows_stored_recently(factory, monkeypatch, capsys) -> None:
    store = TransactionRepository(factory)
    for number, days in enumerate([400, 300, 0]):
        store.save(_tx(number, T0 - timedelta(days=days)), None)
    with factory.begin() as session:
        old = session.get(TransactionSummaryModel, "T0")
        old.processed_at -= timedelta(days=91)

    monkeypatch.setattr(postgres, "get_session_factory", lambda: factory)
    purge_history.main(["--dry-run"])
    assert "1 rows can be deleted" in capsys.readouterr().out
    assert _stored(factory) == {"T0", "T1", "T2"}
    purge_history.main([])
    assert _stored(factory) == {"T1", "T2"}
    purge_history.main(["--keep-days", "0"])
    assert _stored(factory) == {"T2"}


def test_purge_does_not_block_new_transactions(factory, monkeypatch) -> None:
    """A transaction is stored between two batches, and a failure keeps what is done."""
    monkeypatch.setattr(transaction_repository, "PURGE_BATCH", 2)
    store = TransactionRepository(factory)
    for number in range(6):
        store.save(_tx(number, T0 + timedelta(days=30 * number)), None)
    opened: list[Session] = []

    def writer_fails_on_the_second_batch() -> Session:
        session = factory()
        opened.append(session)
        if len(opened) == 2:
            commit = session.commit

            def once() -> None:
                commit()
                store.save(_tx(99, T0, sender=7, receiver=8), None)
                session.commit = lambda: (_ for _ in ()).throw(RuntimeError("stopped"))

            session.commit = once
        return session

    with pytest.raises(RuntimeError, match="stopped"):
        TransactionRepository(writer_fails_on_the_second_batch).purge(TOMORROW)
    stored = _stored(factory)
    assert "T99" in stored and len(stored) == 5
    assert store.purge(TOMORROW) == 3
    assert _stored(factory) == {"T5", "T99"}


def test_row_keeps_the_result_and_the_first_copy(factory) -> None:
    store = TransactionRepository(factory)
    store.save(_tx(1, T0, sender_name="x" * 300, sender_city=None, channel="c" * 30), RESULT)
    store.save(_tx(1, T0, sender=9), None)
    store.save(_tx(2, T0), None)
    with factory() as session:
        first, second = session.scalars(
            select(TransactionSummaryModel).order_by(TransactionSummaryModel.transaction_id)
        )
    assert (first.is_fraud, first.fraud_score) == (True, 0.7)
    assert first.detector_versions == {"ml_model": "m-1"}
    assert first.sender_iban == _tx(1, T0)["sender_iban"]
    assert (len(first.sender_name), first.sender_city, len(first.channel)) == (200, "", 20)
    # No model: the empty versions tell this 0.0 from a real score.
    assert (second.fraud_score, second.detector_versions) == (0.0, {})
