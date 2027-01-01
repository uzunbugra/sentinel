# =============================================================================
# SentinelFlow API - Transaction Ingestion
# =============================================================================
"""``POST /api/v1/transactions``: JWT or legacy X-API-Key, fraud model scoring."""

from __future__ import annotations

import asyncio
import hmac
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from loguru import logger
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError

from sentinelflow.api.rate_limit import RATE_LIMITED, scorings
from sentinelflow.api.schemas import FraudType, TransactionCreate, TransactionResponse
from sentinelflow.api.state import state
from sentinelflow.auth.dependencies import get_current_user
from sentinelflow.contracts import User, UserRole
from sentinelflow.ml.features import FeatureInputError
from sentinelflow.ml.serving import (
    CRITICAL_SCORE,
    ScoredTransaction,
    model_evidence,
    model_severity,
)

router = APIRouter()

# Optional legacy API key for service-to-service transaction ingestion.
# Set SENTINELFLOW_API_KEY in the environment to enable this fallback.
_INGEST_API_KEY = os.getenv("SENTINELFLOW_API_KEY", "")
_INGEST_ROLES = frozenset({UserRole.ADMIN.value, UserRole.ANALYST.value})

# The database does not answer. Any other error would only happen again.
_UNAVAILABLE = (InterfaceError, OperationalError, TimeoutError, ConnectionError)
_RETRY_AFTER_SECONDS = 10


async def require_ingest_auth(
    request: Request,
    user: User | None = Depends(get_current_user),
) -> None:
    """
    Guard the transaction ingestion endpoint.

    Accepts either:
    - A valid JWT bearer token for an active analyst or admin, or
    - A legacy ``X-API-Key`` header matching SENTINELFLOW_API_KEY (when set).

    A viewer only reads; submitting a transaction creates alerts, so it gets 403.
    The scoring limit applies to users, not to the API key.
    """
    if user is not None:
        if user.role not in _INGEST_ROLES:
            raise HTTPException(
                status_code=403,
                detail=f"Access denied. Required roles: {sorted(_INGEST_ROLES)}",
            )
        scorings.take(user.user_id)
        return

    # compare_digest: the time of the answer must not tell how much of the key was right.
    api_key = request.headers.get("x-api-key", "")
    if _INGEST_API_KEY and hmac.compare_digest(api_key.encode(), _INGEST_API_KEY.encode()):
        return

    raise HTTPException(
        status_code=401,
        detail="Authentication required (JWT bearer token or valid X-API-Key)",
        headers={"WWW-Authenticate": "Bearer"},
    )


# Scoring and saving run outside the event loop, so a database that does not
# answer holds up ingestion but not the other requests. One worker: transactions
# stay in order, and a resent one finds the alert of the first.
_ingestion = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ingestion")


def _ingest(tx_data: dict[str, Any]) -> tuple[ScoredTransaction | None, Any]:
    """Score and record one transaction; returns the score and the stored alert."""
    # Ingestion is the only path that records the account history.
    scored = state.scorer.score(tx_data, record=True)
    alert = None
    if scored is not None and scored.result.is_fraud:
        alert = _persist_model_alert(scored, tx_data)
    return scored, alert


@router.post(
    "/api/v1/transactions",
    response_model=TransactionResponse,
    tags=["Transactions"],
    summary="Submit a transaction for fraud analysis",
    responses={
        503: {
            "description": "The database did not take the alert of a fraudulent transaction. "
            "Send the transaction again with the `transaction_id` of `detail`",
            "headers": {"Retry-After": {"schema": {"type": "integer"}}},
        },
        **RATE_LIMITED,
    },
)
async def submit_transaction(
    tx: TransactionCreate,
    _auth: None = Depends(require_ingest_auth),
) -> TransactionResponse:
    """Analyze a transaction for fraud."""
    start_time = time.perf_counter()
    started = datetime.now(timezone.utc)
    tx_data = tx.with_defaults().model_dump()
    tx_id = tx_data["transaction_id"]

    try:
        scored, alert = await asyncio.get_running_loop().run_in_executor(
            _ingestion, _ingest, tx_data
        )
    except FeatureInputError as exc:
        state.errors += 1
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except _UNAVAILABLE as exc:
        # "Fraud detected" without an alert that anybody can find would hide it.
        state.errors += 1
        logger.error(f"Alert of {tx_id} not stored, the sender has to try again: {exc}")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "alert_not_stored",
                "message": "The alert could not be stored; send the transaction again",
                "transaction_id": tx_id,
            },
            headers={"Retry-After": str(_RETRY_AFTER_SECONDS)},
        ) from exc

    try:
        state.transactions_processed += 1
        alerts_list: list[Any] = []
        result = scored.result if scored else None
        is_fraud = bool(result and result.is_fraud)

        if scored is not None and is_fraud:
            # A duplicate gets its existing alert back, but is not counted or broadcast again.
            # It is new if the alert could not be stored the first time.
            is_new = not scored.duplicate or (alert and alert.detected_at >= started)
            if is_new:
                state.fraud_detected += 1
            if alert is not None:
                alerts_list.append(alert)
                if is_new:
                    await state.broadcast_alert(alert.model_dump(mode="json"))

        elapsed = (time.perf_counter() - start_time) * 1000

        return TransactionResponse(
            transaction_id=tx_id,
            status="analyzed",
            message="Fraud detected!" if is_fraud else "Transaction is clean",
            is_fraud=is_fraud,
            fraud_score=round(result.score, 4) if result else None,
            model_version=result.model_version if result else None,
            alerts=alerts_list if alerts_list else None,
            processing_time_ms=round(elapsed, 2),
        )

    except Exception as e:
        state.errors += 1
        logger.error(f"Transaction analysis error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _persist_model_alert(scored: ScoredTransaction, tx_data: dict[str, Any]) -> Any:
    """Create and store the ``ml_model`` alert; returns None if it can never be saved.

    Raises one of ``_UNAVAILABLE`` if the database does not answer.
    """
    from sentinelflow.api.deps import get_db_session
    from sentinelflow.processor.alert_writer import create_alert_from_detection
    from sentinelflow.repository import AlertRepository

    score = scored.result.score
    alert_create = create_alert_from_detection(
        fraud_type=FraudType.ML_MODEL,
        severity=model_severity(score, CRITICAL_SCORE),
        confidence=score,
        tx_data=tx_data,
        description=f"Fraud model flagged the transaction (score: {score:.2f})",
        evidence=[model_evidence(scored)],
        related_transactions=[scored.transaction_id],
    )
    try:
        session = next(get_db_session())
        try:
            alert = AlertRepository(session).create(alert_create)
            session.commit()
            return alert
        finally:
            session.close()
    except _UNAVAILABLE:
        raise
    except Exception as e:
        logger.error(f"Failed to persist alert: {e}")
        return None
