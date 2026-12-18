"""SQLAlchemy 2.0 ORM model for AI portfolio events.

Schema is owned by Alembic; this model is the source of truth for autogenerate.
Ported from trading-bot's ``ai_portfolio_events`` table (an audit trail of build
and rebalance jobs) and adapted to Cadence conventions: a UUID primary key,
``Mapped[]`` columns, non-native enums stored by value, and nullable foreign keys
to the portfolios and paper-trading sessions a job creates or acts on.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cadence.accounts.models import LEGACY_OWNER_ID, User
from cadence.ai_portfolio.constants import EventStatus, EventType, PromptKind
from cadence.database import Base


def _enum_column(enum: type[Enum]) -> SQLEnum:
    """A non-native enum column storing the member ``value`` (like the assets domain)."""
    return SQLEnum(
        enum,
        native_enum=False,
        values_callable=lambda e: [member.value for member in e],
    )


class AIPortfolioEvent(Base):
    """Audit-trail row for a single AI portfolio build or rebalance job.

    ``session_id`` and ``portfolio_id`` are nullable: a *build* job creates both
    only after the agent succeeds, so they are stamped mid-job; a delete of either
    parent nulls the link (``SET NULL``) rather than losing the audit row.
    ``request_payload`` captures the job's inputs, ``result_payload`` the agent's
    structured output, ``actions_taken`` the per-ticker trade results, and
    ``research`` the run's web-search transcript (query + results per search).
    """

    __tablename__ = "ai_portfolio_events"
    __table_args__ = (
        Index("idx_ai_portfolio_events_session", "session_id", "created_at"),
        Index("idx_ai_portfolio_events_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    # The user who owns this ai portfolio event (see :mod:`cadence.accounts`).
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        default=LEGACY_OWNER_ID,
    )
    owner_account: Mapped[User] = relationship(lazy="joined", foreign_keys=[owner_user_id])

    @property
    def owner(self) -> str | None:
        """The owner's username (``None`` for the legacy owner before it is linked)."""
        return self.owner_account.username if self.owner_account is not None else None

    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    portfolio_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("portfolios.id", ondelete="SET NULL"),
        nullable=True,
    )
    # One of cadence.ai_portfolio.constants.EventType values.
    event_type: Mapped[str] = mapped_column(_enum_column(EventType), nullable=False)
    # One of cadence.ai_portfolio.constants.EventStatus values.
    status: Mapped[str] = mapped_column(
        _enum_column(EventStatus),
        nullable=False,
        server_default=EventStatus.QUEUED.value,
    )
    # Inputs the job was queued with (tickers, capital, flags, ...).
    request_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # The agent's structured output (model_dump), when the run reached the agent.
    result_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Per-ticker trade results produced by the executor.
    actions_taken: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONB, nullable=True
    )
    # The run's research transcript: one entry per web search the agent performed
    # ({query, results, error}), captured for later review of the AI's reasoning.
    research: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    # The run's trend-decision context: candidates dropped by the trend gate (with
    # reasons) and the indicator annotations handed to the AI for the surviving
    # candidates and the holdings (with reversal flags). Null for runs that did no
    # gating (e.g. a session frozen to a pre-trend prompt version).
    trend_context: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Machine-readable run outcome captured for later offline learning (never
    # surfaced in the UI): order counts, per-trade details (incl. filled prices),
    # realized P&L, an account/valuation snapshot, and trend-gate counts. Null on
    # runs that failed before execution.
    run_stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # The AI model that produced this run (a
    # ``cadence.paper_trading.constants.AIModel`` id), recorded for per-run
    # performance attribution. Nullable: historical events and runs that failed
    # before reaching the agent carry null.
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    @property
    def churn_holds(self) -> list[dict[str, Any]] | None:
        """The orders churn control held back on this run (the only exposed slice of ``run_stats``)."""
        churn = (self.run_stats or {}).get("churn") or {}
        holds: list[dict[str, Any]] | None = churn.get("holds")
        return holds


class RebalancePrompt(Base):
    """A versioned prompt for the AI rebalance agent.

    Append-only: each edit inserts a new row with a higher ``version`` **within its
    ``kind``**; the **active** prompt for a kind is the row with the highest version
    in that kind (no ``is_active`` flag to keep in sync). ``kind`` separates the
    weekday full-portfolio family (``rebalance``) from the weekend crypto-only
    family (``crypto_rebalance``) so each versions independently. ``instructions``
    is the agent's system-instructions template and ``input_template`` the per-run
    input template; both keep ``{name}`` placeholders (the reasoning/discovery caps
    on the instructions; the risk profile, holdings, account summary, and candidate
    universe on the input) that the agent fills at run time. Version 1 of each kind
    is seeded by migration, so behavior is unchanged on first deploy.
    """

    __tablename__ = "rebalance_prompt"
    __table_args__ = (
        UniqueConstraint("kind", "version", name="uq_rebalance_prompt_kind_version"),
        Index("idx_rebalance_prompt_kind_version", "kind", "version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # One of cadence.ai_portfolio.constants.PromptKind values.
    kind: Mapped[str] = mapped_column(
        _enum_column(PromptKind),
        nullable=False,
        server_default=PromptKind.REBALANCE.value,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False)
    input_template: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
