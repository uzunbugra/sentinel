# =============================================================================
# SentinelFlow API - Alert Routes
# =============================================================================
"""
Alert endpoints - read alerts from PostgreSQL.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from sentinelflow.api.deps import get_db_session
from sentinelflow.api.schemas import (
    Alert,
    AlertDismissRequest,
    AlertListResponse,
)
from sentinelflow.auth.dependencies import require_analyst, require_viewer
from sentinelflow.contracts import User
from sentinelflow.contracts.case import ApiErrorResponse, Case
from sentinelflow.services import CaseService, CaseServiceError

router = APIRouter(prefix="/alerts", tags=["Alerts"])


@router.get(
    "",
    response_model=AlertListResponse,
    summary="List fraud alerts",
    description="Returns a paginated list of fraud alerts from the database.",
)
def list_alerts(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    fraud_type: str | None = Query(None, description="Filter by fraud type"),
    severity: str | None = Query(None, description="Filter by severity"),
    is_dismissed: bool | None = Query(None, description="Filter by dismissed status"),
    start_date: datetime | None = Query(None, description="Filter by start date"),
    end_date: datetime | None = Query(None, description="Filter by end date"),
    sender_iban: str | None = Query(None, description="Filter by sender IBAN"),
    receiver_iban: str | None = Query(None, description="Filter by receiver IBAN"),
    search: str | None = Query(
        None,
        max_length=100,
        description="A whole alert id, transaction id, or sender or receiver IBAN",
    ),
    session=Depends(get_db_session),
    _user: User = Depends(require_viewer),
):
    """List alerts with pagination and filtering."""
    from sentinelflow.repository import AlertRepository

    repo = AlertRepository(session)

    alerts, total = repo.list(
        page=page,
        page_size=page_size,
        fraud_type=fraud_type,
        severity=severity,
        is_dismissed=is_dismissed,
        start_date=start_date,
        end_date=end_date,
        sender_iban=sender_iban,
        receiver_iban=receiver_iban,
        search=search,
    )

    return AlertListResponse(
        total=total,
        page=page,
        page_size=page_size,
        alerts=alerts,
        filters={
            "fraud_type": fraud_type,
            "severity": severity,
            "is_dismissed": is_dismissed,
        },
    )


@router.get(
    "/stats",
    summary="Get alert statistics",
    description="Returns aggregate statistics for alerts.",
)
def get_alert_stats(
    start_date: datetime | None = Query(None),
    end_date: datetime | None = Query(None),
    session=Depends(get_db_session),
    _user: User = Depends(require_viewer),
):
    """Get alert statistics."""
    from sentinelflow.repository import AlertRepository

    repo = AlertRepository(session)
    stats = repo.get_stats(start_date=start_date, end_date=end_date)

    return stats


@router.get(
    "/{alert_id}",
    response_model=Alert,
    summary="Get alert details",
    description="Returns details for a specific alert.",
)
def get_alert(
    alert_id: str,
    session=Depends(get_db_session),
    _user: User = Depends(require_viewer),
):
    """Get a specific alert by ID."""
    from sentinelflow.repository import AlertRepository

    repo = AlertRepository(session)
    alert = repo.get_by_id(alert_id)

    if not alert:
        raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")

    return alert


@router.post(
    "/{alert_id}/dismiss",
    response_model=Alert,
    summary="Dismiss an alert",
    description=(
        "Mark an alert as dismissed (false positive). Send the reason in the body: "
        "a URL stays in the logs of servers and proxies."
    ),
)
def dismiss_alert(
    alert_id: str,
    body: AlertDismissRequest | None = Body(default=None),
    reason: str | None = Query(None, deprecated=True, description="Use the body instead"),
    session=Depends(get_db_session),
    user: User = Depends(require_analyst),
):
    """Dismiss an alert."""
    from sentinelflow.repository import AlertRepository

    repo = AlertRepository(session)

    if body is not None and body.reason is not None:
        reason = body.reason
    alert = repo.dismiss(alert_id, dismissed_by=user.username, reason=reason)

    if not alert:
        raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")

    session.commit()

    return alert


@router.post(
    "/{alert_id}/link-case/{case_id}",
    response_model=Case,
    summary="Link alert to case (deprecated)",
    description=(
        "Deprecated alias of `POST /cases/{case_id}/alerts`; applies the same rules "
        "(no second open case, no dismissed alerts, open target case only)."
    ),
    deprecated=True,
    responses={
        404: {"description": "Case or alert not found"},
        409: {"model": ApiErrorResponse, "description": "Conflicts with the current case state"},
    },
)
def link_alert_to_case(
    alert_id: str,
    case_id: str,
    session=Depends(get_db_session),
    user: User = Depends(require_analyst),
):
    """Link an alert to a case through the case workflow service."""
    try:
        return CaseService(session).link_alert(case_id, alert_id, actor=user.username)
    except CaseServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
