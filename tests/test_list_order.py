"""The alert and case lists: one order, so no page repeats or skips a row, and the search."""

from __future__ import annotations

import pytest
from case_db import BASE_TIME, add_alert, make_engine, make_session

from sentinelflow.database.models import CaseModel
from sentinelflow.repository import AlertRepository, CaseRepository

IDS = [f"{n:02}" for n in range(25)]
STORED = IDS[1::2] + IDS[::2]


def _pages(repository) -> list:
    return [row for page in (1, 2, 3) for row in repository.list(page=page, page_size=10)[0]]


def test_alerts_of_the_same_moment() -> None:
    session = make_session(make_engine())
    for n in STORED:
        add_alert(session, n)
    session.commit()
    assert [a.alert_id for a in _pages(AlertRepository(session))] == IDS[::-1]


def test_cases_of_the_same_moment() -> None:
    session = make_session(make_engine())
    session.add_all(CaseModel(case_id=n, title="Vaka", created_at=BASE_TIME) for n in STORED)
    session.commit()
    assert [c.case_id for c in _pages(CaseRepository(session))] == IDS[::-1]


@pytest.mark.parametrize(
    "search",
    ["A-1", "a-1", " TX-A-1 ", "TR00SENDERA-1", "TR00 SEND ERA- 1", "tr00receivera-1"],
)
def test_search_finds_the_alert_by_a_whole_number(search: str) -> None:
    session = make_session(make_engine())
    for alert_id in ("A-1", "A-11", "A-2"):
        add_alert(session, alert_id)
    session.commit()
    alerts, total = AlertRepository(session).list(search=search)
    assert ([a.alert_id for a in alerts], total) == (["A-1"], 1)


def test_search_works_with_the_other_filters() -> None:
    session = make_session(make_engine())
    add_alert(session, "A-1", transaction_id="TX-1", severity="high")
    add_alert(session, "A-2", transaction_id="TX-1", severity="low", fraud_type="ml_model")
    session.commit()
    repository = AlertRepository(session)
    assert repository.list(search="TX-1")[1] == 2
    assert repository.list(search="TX-1", severity="low")[0][0].alert_id == "A-2"
    assert repository.list(search="A")[1] == 0
    assert repository.list(search="%")[1] == 0
