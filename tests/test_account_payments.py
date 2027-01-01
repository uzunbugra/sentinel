"""``GET /api/v1/transactions``: the stored payments of one account."""

from __future__ import annotations

from datetime import timedelta

import pytest
from case_db import BASE_TIME, make_engine, make_session
from fastapi.testclient import TestClient

from sentinelflow.api.app import app
from sentinelflow.api.deps import get_db_session
from sentinelflow.auth.service import AuthService
from sentinelflow.contracts import UserCreate, UserRole
from sentinelflow.database.models import TransactionSummaryModel

URL = "/api/v1/transactions"
A, B, C = (f"TR{n:024d}" for n in (1, 2, 3))


@pytest.fixture()
def api():
    engine = make_engine()
    session = make_session(engine)
    auth = AuthService(session)
    auth.register(
        UserCreate(
            username="viewer1",
            email="viewer@example.com",
            password="Password123",
            full_name="Viewer",
            role=UserRole.VIEWER,
        )
    )
    # T3 has the latest time but was stored first.
    for name, minute, sender, receiver, extra in (
        ("T3", 30, C, A, {"currency": "EUR"}),
        ("T1", 10, A, B, {}),
        ("T2", 20, B, C, {}),
        (
            "T4",
            5,
            A,
            C,
            {"fraud_score": 0.93, "is_fraud": True, "detector_versions": {"ml_model": "m-1"}},
        ),
    ):
        session.add(
            TransactionSummaryModel(
                transaction_id=name,
                timestamp=BASE_TIME + timedelta(minutes=minute),
                sender_iban=sender,
                sender_name=f"Hesap {sender[-1]}",
                receiver_iban=receiver,
                receiver_name=f"Hesap {receiver[-1]}",
                amount=1500.5,
                **extra,
            )
        )
    session.commit()
    token = auth._create_access_token(auth._get_user_by_username("viewer1"))

    def _session():
        yield session

    app.dependency_overrides[get_db_session] = _session
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    yield client
    app.dependency_overrides.clear()
    session.close()
    engine.dispose()


def _ids(body: dict) -> list[str]:
    return [item["transaction_id"] for item in body["items"]]


def test_sent_and_received_payments_newest_first(api) -> None:
    body = api.get(URL, params={"iban": A}).json()
    assert _ids(body) == ["T3", "T1", "T4"]
    assert body["has_more"] is False
    received = body["items"][0]
    assert received["receiver_iban"] == A and received["sender_name"] == "Hesap 3"
    assert (received["amount"], received["currency"]) == (1500.5, "EUR")


def test_the_limit_says_that_there_is_more(api) -> None:
    body = api.get(URL, params={"iban": A, "limit": 2}).json()
    assert _ids(body) == ["T3", "T1"] and body["has_more"] is True
    assert api.get(URL, params={"iban": A, "limit": 3}).json()["has_more"] is False


def test_a_payment_that_no_model_scored_has_no_score(api) -> None:
    items = {i["transaction_id"]: i for i in api.get(URL, params={"iban": A}).json()["items"]}
    assert items["T1"]["fraud_score"] is None and items["T1"]["is_fraud"] is False
    assert items["T4"]["fraud_score"] == 0.93 and items["T4"]["is_fraud"] is True


def test_an_unknown_account_has_no_payments(api) -> None:
    assert api.get(URL, params={"iban": "TR99"}).json() == {"items": [], "has_more": False}


@pytest.mark.parametrize("params", [{}, {"iban": ""}, {"iban": A, "limit": 101}])
def test_bad_parameters_are_refused(api, params) -> None:
    assert api.get(URL, params=params).status_code == 422


def test_it_needs_a_signed_in_user(api) -> None:
    api.headers.pop("Authorization")
    assert api.get(URL, params={"iban": A}).status_code == 401
