"""The statistics count what the database holds, whoever processed it."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from case_db import add_alert, make_engine, make_session
from fastapi.testclient import TestClient

from sentinelflow.api import deps
from sentinelflow.api.app import app
from sentinelflow.database.models import TransactionSummaryModel


def _payment(tid: str, age: timedelta) -> TransactionSummaryModel:
    return TransactionSummaryModel(
        transaction_id=tid,
        sender_iban="TR1",
        sender_name="A",
        receiver_iban="TR2",
        receiver_name="B",
        amount=1.0,
        timestamp=datetime.now(timezone.utc) - age,
    )


def _stats() -> dict:
    response = TestClient(app).get("/api/v1/system/stats")
    assert response.status_code == 200
    return response.json()


def test_the_last_day_is_counted(monkeypatch) -> None:
    engine = make_engine()
    session = make_session(engine)
    session.add_all([_payment(f"T{h}", timedelta(hours=h)) for h in (-1, 1, 23, 25)])
    ages = {"NEW": timedelta(hours=2), "OLD": timedelta(days=3), "FUTURE": timedelta(hours=-1)}
    for name, age in ages.items():
        add_alert(session, name).detected_at = datetime.now(timezone.utc) - age
    session.commit()
    monkeypatch.setattr(deps, "get_db_session", lambda: iter([session]))
    stats = _stats()
    assert (stats["transactions_24h"], stats["alerts_24h"], stats["alerts_created"]) == (2, 1, 3)
    engine.dispose()


def test_without_a_database_nothing_is_invented(monkeypatch) -> None:
    def no_database():
        raise RuntimeError("no database")
        yield

    monkeypatch.setattr(deps, "get_db_session", no_database)
    stats = _stats()
    assert (stats["transactions_24h"], stats["alerts_24h"]) == (None, None)
