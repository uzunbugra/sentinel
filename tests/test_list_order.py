"""Alerts and cases of the same moment stay in one order, so no page repeats or skips one."""

from __future__ import annotations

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
