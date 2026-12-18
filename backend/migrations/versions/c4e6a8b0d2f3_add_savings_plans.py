"""add savings plans

Revision ID: c4e6a8b0d2f3
Revises: b3d5f7a9c1e2
Create Date: 2026-12-17 14:00:00.000000

Creates ``session_savings_plans`` (at most one recurring contribution plan per paper
trading session) and ``savings_plan_payments`` (the history of booked and skipped
payments, unique per session and due date). Additive only.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4e6a8b0d2f3"
down_revision: str | Sequence[str] | None = "b3d5f7a9c1e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the plan and payment tables."""
    op.create_table(
        "session_savings_plans",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column(
            "frequency",
            sa.Enum("weekly", "monthly", name="savingsplanfrequency", native_enum=False),
            nullable=False,
        ),
        sa.Column("weekday", sa.SmallInteger(), nullable=True),
        sa.Column("day_of_month", sa.SmallInteger(), nullable=True),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("next_payment_date", sa.Date(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("amount >= 1", name="ck_session_savings_plans_amount"),
        sa.CheckConstraint(
            "(frequency = 'weekly' AND weekday BETWEEN 0 AND 6 AND day_of_month IS NULL)"
            " OR (frequency = 'monthly' AND day_of_month BETWEEN 1 AND 28"
            " AND weekday IS NULL)",
            name="ck_session_savings_plans_schedule",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["paper_trading_sessions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", name="uq_session_savings_plans_session"),
    )
    op.create_index(
        "idx_session_savings_plans_due",
        "session_savings_plans",
        ["active", "next_payment_date"],
    )
    op.create_table(
        "savings_plan_payments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column(
            "outcome",
            sa.Enum(
                "booked",
                "skipped_insufficient_capital",
                name="paymentoutcome",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("capital_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["plan_id"], ["session_savings_plans.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["session_id"], ["paper_trading_sessions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["capital_event_id"], ["session_capital_events.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_id", "payment_date", name="uq_savings_plan_payments_session_date"
        ),
    )


def downgrade() -> None:
    """Drop the payment and plan tables."""
    op.drop_table("savings_plan_payments")
    op.drop_index("idx_session_savings_plans_due", table_name="session_savings_plans")
    op.drop_table("session_savings_plans")
