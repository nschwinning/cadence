"""The ``discrepancy_assignments`` table: a user's record of where a mismatch comes from."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Float, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from cadence.database import Base


class AssignmentOwnerKind(StrEnum):
    """Who a discrepancy is assigned to."""

    AI_SESSION = "ai_session"
    BOT = "bot"
    EXTERNAL = "external"


class AssignmentCloseReason(StrEnum):
    """Why an assignment stopped being open."""

    CLEARED = "cleared"
    SUPERSEDED = "superseded"
    FIXED = "fixed"
    RESOLVED = "resolved"


class DiscrepancyAssignment(Base):
    """A user's assignment of one symbol's orphan / shortfall / short to an owner.

    A record only: it never changes a ledger, a journal row or a position.
    """

    __tablename__ = "discrepancy_assignments"
    __table_args__ = (
        Index(
            "uq_discrepancy_assignments_open",
            "account_user_id",
            "symbol_key",
            "kind",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    account_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Canonical symbol (``symbol_key``) plus the spelling shown when it was assigned.
    symbol_key: Mapped[str] = mapped_column(Text, nullable=False)
    symbol: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    # The absolute discrepancy when it was assigned.
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    owner_kind: Mapped[str] = mapped_column(Text, nullable=False)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
