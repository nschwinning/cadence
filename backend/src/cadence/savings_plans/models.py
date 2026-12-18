"""ORM models for savings plans and their payment history."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    SmallInteger,
    UniqueConstraint,
    func,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from cadence.database import Base
from cadence.savings_plans.constants import PaymentOutcome, SavingsPlanFrequency


def _enum_column(enum: type[SavingsPlanFrequency | PaymentOutcome]) -> SQLEnum:
    return SQLEnum(
        enum,
        native_enum=False,
        values_callable=lambda e: [member.value for member in e],
    )


class SessionSavingsPlan(Base):
    """A recurring contribution to one AI portfolio session (at most one per session)."""

    __tablename__ = "session_savings_plans"
    __table_args__ = (
        UniqueConstraint("session_id", name="uq_session_savings_plans_session"),
        CheckConstraint("amount >= 1", name="ck_session_savings_plans_amount"),
        CheckConstraint(
            "(frequency = 'weekly' AND weekday BETWEEN 0 AND 6 AND day_of_month IS NULL)"
            " OR (frequency = 'monthly' AND day_of_month BETWEEN 1 AND 28"
            " AND weekday IS NULL)",
            name="ck_session_savings_plans_schedule",
        ),
        Index("idx_session_savings_plans_due", "active", "next_payment_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    frequency: Mapped[SavingsPlanFrequency] = mapped_column(
        _enum_column(SavingsPlanFrequency), nullable=False
    )
    # Monday=0 … Sunday=6; set only for weekly plans.
    weekday: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # 1–28; set only for monthly plans.
    day_of_month: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    next_payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class SavingsPlanPayment(Base):
    """One consumed due date of a plan: booked as a contribution, or skipped."""

    __tablename__ = "savings_plan_payments"
    __table_args__ = (
        # Idempotency backstop: one payment per session per due date.
        UniqueConstraint(
            "session_id", "payment_date", name="uq_savings_plan_payments_session_date"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    # Nullable so the history survives removal of the plan.
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("session_savings_plans.id", ondelete="SET NULL"),
        nullable=True,
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    outcome: Mapped[PaymentOutcome] = mapped_column(
        _enum_column(PaymentOutcome), nullable=False
    )
    capital_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("session_capital_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
