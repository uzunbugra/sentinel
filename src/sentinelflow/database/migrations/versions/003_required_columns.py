"""Columns that always have a value become NOT NULL

Revision ID: 003
Revises: 002
Create Date: 2026-12-31

``create_all`` built them NOT NULL up to v2.4, migrations 001 and 002 did not. A
database of either origin has the same rules after this one. A NULL in one of the
columns stops the upgrade and leaves the database as it was.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | None = None
depends_on: str | None = None

REQUIRED = {
    "alerts": (
        "sender_city",
        "receiver_city",
        "currency",
        "title",
        "description",
        "evidence",
        "related_transactions",
        "related_accounts",
        "detected_at",
        "updated_at",
        "is_dismissed",
        "detector_versions",
        "processing_time_ms",
    ),
    "case_events": (
        "actor",
        "actor_type",
        "description",
        "extra_data",
        "created_at",
    ),
    "cases": (
        "description",
        "status",
        "priority",
        "fraud_types",
        "alert_count",
        "total_amount",
        "max_severity",
        "avg_confidence",
        "involved_accounts",
        "involved_transactions",
        "tags",
        "created_at",
        "updated_at",
        "sla_breached",
        "str_required",
        "str_filed",
        "notes_count",
    ),
    "model_versions": (
        "stage",
        "is_active",
        "metrics",
        "training_samples",
        "training_time_seconds",
        "hyperparameters",
        "created_at",
        "description",
        "created_by",
    ),
    "refresh_tokens": (
        "created_at",
        "is_revoked",
    ),
    "transactions_summary": (
        "sender_city",
        "receiver_city",
        "currency",
        "description",
        "channel",
        "is_fraud",
        "fraud_score",
        "alert_ids",
        "processed_at",
        "processing_time_ms",
        "detector_versions",
    ),
    "users": (
        "role",
        "status",
        "created_at",
        "updated_at",
        "preferences",
        "failed_login_attempts",
    ),
}


def upgrade() -> None:
    for table, columns in REQUIRED.items():
        for column in columns:
            op.alter_column(table, column, nullable=False)


def downgrade() -> None:
    for table, columns in REQUIRED.items():
        for column in columns:
            op.alter_column(table, column, nullable=True)
