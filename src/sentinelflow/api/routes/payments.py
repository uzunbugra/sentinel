"""``GET /api/v1/transactions``: the stored payments of one account."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from sentinelflow.api.deps import get_db_session
from sentinelflow.auth.dependencies import require_viewer
from sentinelflow.contracts import User
from sentinelflow.database.models import TransactionSummaryModel
from sentinelflow.repository.transaction_repository import account_payments

router = APIRouter()


class Payment(BaseModel):
    """One stored payment and the decision of the fraud model."""

    transaction_id: str
    timestamp: datetime
    sender_iban: str
    sender_name: str
    receiver_iban: str
    receiver_name: str
    amount: float
    currency: str
    fraud_score: float | None = Field(
        description="Fraud model score; null when no model scored the payment"
    )
    is_fraud: bool


class AccountPayments(BaseModel):
    """The latest payments of an account, newest first."""

    items: list[Payment]
    has_more: bool = Field(description="The account has older payments than these")


def _payment(row: TransactionSummaryModel) -> Payment:
    return Payment(
        transaction_id=row.transaction_id,
        timestamp=row.timestamp,
        sender_iban=row.sender_iban,
        sender_name=row.sender_name,
        receiver_iban=row.receiver_iban,
        receiver_name=row.receiver_name,
        amount=row.amount,
        currency=row.currency,
        # The column cannot be null; without a model it holds 0.
        fraud_score=row.fraud_score if row.detector_versions else None,
        is_fraud=row.is_fraud,
    )


@router.get(
    "/api/v1/transactions",
    response_model=AccountPayments,
    tags=["Transactions"],
    summary="Payments of an account",
)
def list_account_payments(
    iban: str = Query(..., min_length=1, max_length=34, description="Sender or receiver"),
    limit: int = Query(20, ge=1, le=100),
    session: Session = Depends(get_db_session),
    _user: User = Depends(require_viewer),
) -> AccountPayments:
    """The latest payments that the account sent or received, as far as they are still stored."""
    rows = account_payments(session, iban, limit + 1)
    return AccountPayments(items=[_payment(r) for r in rows[:limit]], has_more=len(rows) > limit)
