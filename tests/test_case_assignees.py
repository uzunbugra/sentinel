"""A case can only be assigned to a user who can work on it."""

from __future__ import annotations

import pytest
from case_db import add_alert, add_user, make_engine, make_session

from sentinelflow.contracts.case import CaseCreate, CaseUpdate
from sentinelflow.services import CaseService
from sentinelflow.services.case_service import CaseRuleError

ACTOR = "analyst1"


@pytest.fixture()
def svc():
    engine = make_engine()
    session = make_session(engine)
    add_alert(session, "A1")
    add_user(session, "zeynep", "admin")
    add_user(session, "analyst1")
    add_user(session, "viewer1", "viewer")
    add_user(session, "left", status="inactive")
    service = CaseService(session)
    service.session = session
    yield service
    session.close()
    engine.dispose()


def _case(svc, **extra):
    return svc.create_from_alerts(CaseCreate(title="Ring", alert_ids=["A1"], **extra), actor=ACTOR)


def test_active_analysts_and_admins_are_listed_by_name(svc) -> None:
    assert [a.model_dump() for a in svc.list_assignees()] == [
        {"username": "analyst1", "full_name": "analyst1 Soyad"},
        {"username": "zeynep", "full_name": "zeynep Soyad"},
    ]


@pytest.mark.parametrize("username", ["analsyt1", "Analyst1", "viewer1", "left", "", "x" * 300])
def test_nobody_else_gets_a_case(svc, username) -> None:
    case = _case(svc)
    with pytest.raises(CaseRuleError) as refused:
        svc.update_case(case.case_id, CaseUpdate(assigned_to=username, note="x"), actor=ACTOR)
    assert refused.value.code == "unknown_assignee"
    # Nothing of the request was saved.
    assert [e.event_type for e in svc.list_events(case.case_id).events] == [
        "alert_linked_to_case",
        "case_created",
    ]


def test_a_new_case_is_checked_too(svc) -> None:
    with pytest.raises(CaseRuleError):
        _case(svc, assigned_to="nobody")
    assert _case(svc, assigned_to="zeynep").assigned_to == "zeynep"


def test_a_closed_account_keeps_its_case_when_only_the_team_changes(svc) -> None:
    colleague = add_user(svc.session, "analyst9")
    case = _case(svc, assigned_to="analyst9")
    colleague.status = "inactive"
    svc.session.commit()
    updated = svc.update_case(
        case.case_id, CaseUpdate(assigned_to="analyst9", assigned_team="AML"), actor=ACTOR
    )
    assert (updated.assigned_to, updated.assigned_team) == ("analyst9", "AML")
