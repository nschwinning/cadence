"""SQLAlchemy 2.0 ORM models for paper trading.

Schema is owned by Alembic; these models are the source of truth for
autogenerate. Ported from trading-bot's ``paper_trading_repository`` as four
tables:

- ``paper_trading_sessions`` — one row per ``(portfolio, strategy)`` pair
  (enforced UNIQUE), configuring how the strategy is paper-traded.
- ``paper_trades`` — individual fills recorded during a session.
- ``session_runs`` — a log entry per scan/rebalance run of a session.
- ``closed_positions`` — realized-P&L records when a position is closed.
- ``session_positions`` — the per-session open-position ledger (one row per held
  ticker), the source of truth for holdings and cost basis.
- ``session_value_snapshots`` — one end-of-day portfolio-value snapshot per
  session per day (the equity curve + daily P&L).

Sessions FK to ``portfolios``; the child tables FK to the session and
cascade-delete with it.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import Enum
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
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

from cadence.broker.models import OrderSide, OrderStatus
from cadence.database import Base
from cadence.paper_trading.constants import (
    AIModel,
    Benchmark,
    RunStatus,
    ScheduleMode,
    SessionStatus,
)
from cadence.savings_plans.models import SessionSavingsPlan

if TYPE_CHECKING:
    from cadence.portfolios.models import Portfolio


def _enum_column(enum: type[Enum]) -> SQLEnum:
    """A non-native enum column storing the member ``value`` (like the assets domain)."""
    return SQLEnum(
        enum,
        native_enum=False,
        values_callable=lambda e: [member.value for member in e],
    )


class PaperTradingSession(Base):
    """A paper-trading session: one strategy applied to one portfolio.

    Unique on ``(portfolio_id, strategy_key)`` so a portfolio can only run a
    given strategy once. ``session_metadata`` maps to the ``metadata`` column
    (the attribute is renamed to avoid clashing with SQLAlchemy's reserved
    ``Base.metadata``). Running totals (``total_trades``/``total_pnl``) and
    ``last_run_at`` are maintained as runs are recorded.
    """

    __tablename__ = "paper_trading_sessions"
    __table_args__ = (
        UniqueConstraint(
            "portfolio_id",
            "strategy_key",
            name="uq_paper_trading_sessions_portfolio_strategy",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("portfolios.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    strategy_key: Mapped[str] = mapped_column(Text, nullable=False)
    # One of cadence.paper_trading.constants.SessionStatus values.
    status: Mapped[str] = mapped_column(
        _enum_column(SessionStatus),
        nullable=False,
        server_default=SessionStatus.ACTIVE.value,
    )
    allocated_capital: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="100000"
    )
    max_allocation_pct: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="1.0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    last_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    total_trades: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    total_pnl: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="0"
    )
    # Cumulative transaction fees charged on this session's executed trades (a flat
    # per-trade cost). Kept separate from ``total_pnl`` so realised P&L stays gross;
    # valuation nets this out. Non-nullable, defaults to 0, backfilled to 0 for
    # pre-existing sessions (fees apply going forward only).
    total_fees: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    # Column name kept as ``metadata`` (faithful to trading-bot); the Python
    # attribute is renamed because ``metadata`` is reserved on the declarative base.
    session_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        "metadata", JSONB, nullable=True
    )
    # One of cadence.paper_trading.constants.ScheduleMode values.
    schedule_mode: Mapped[str] = mapped_column(
        _enum_column(ScheduleMode),
        nullable=False,
        server_default=ScheduleMode.SCHEDULED.value,
    )
    # When set, the session is soft-archived: hidden from the default listing but
    # otherwise fully retained. NULL means active (not archived). Indexed so the
    # default "not archived" filter stays cheap.
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    # The rebalance-prompt version frozen onto this session at build time. Every
    # rebalance for the session uses this pinned version rather than whatever is
    # active later, so adding a newer prompt version never changes an already-built
    # session's behavior. Non-nullable: set on every build and backfilled for
    # pre-existing sessions by the migration.
    rebalance_prompt_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # The crypto-rebalance-prompt version frozen onto this session at build time.
    # The weekend crypto-only rebalance uses this pinned ``crypto_rebalance``-kind
    # prompt version, mirroring ``rebalance_prompt_version`` exactly. Non-nullable:
    # set on every build and backfilled for pre-existing sessions by the migration
    # to the seeded active crypto version.
    crypto_rebalance_prompt_version: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    # The benchmark index this session's performance is compared against. Stores a
    # ``cadence.paper_trading.constants.Benchmark`` id (never a raw market symbol).
    # Non-nullable: set on every build (from the chosen/default id) and backfilled to
    # the default (``SP500``) for pre-existing sessions by the migration. Changeable
    # at any time via the change-benchmark service op; only the pointer moves, so
    # comparisons recompute against the new series on read.
    benchmark: Mapped[str] = mapped_column(
        _enum_column(Benchmark),
        nullable=False,
        server_default=Benchmark.SP500.value,
    )
    # The AI model this session's runs execute on. Stores a
    # ``cadence.paper_trading.constants.AIModel`` id (a fixed-catalog member),
    # chosen at build time (from the chosen/default id) and frozen for the
    # session's lifetime, so every run for this session executes on the same
    # model. Non-nullable: set on every build and backfilled to ``gpt-5-mini``
    # (the model pre-existing sessions actually ran on) by the migration.
    model: Mapped[str] = mapped_column(
        _enum_column(AIModel),
        nullable=False,
        server_default=AIModel.GPT_5_MINI.value,
    )
    # Whether this session opts into the technical-indicator trend strategy, chosen
    # at build time and frozen for the session's lifetime (like the rebalance-prompt
    # version). When true, both build and rebalance apply the deterministic trend
    # gate + holdings reversal context; when false the pre-trend candidate/holdings
    # assembly is used and no per-run trend-decision context is recorded. Non-nullable
    # and defaults to false (opt-in); backfilled to false for pre-existing sessions by
    # the migration, so already-built sessions keep their prior behavior.
    use_technical_indicators: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Whether this session opts into the automatic hard stop-loss, chosen at build
    # time and frozen for the session's lifetime (like the trend opt-in). When true,
    # the stop-loss scan fully exits any held position whose live price falls to or
    # below ``avg_cost × (1 − stop_loss_pct)``. Non-nullable and defaults to false
    # (opt-in); backfilled to false for pre-existing sessions by the migration, so
    # already-built sessions behave as stop-loss off.
    stop_loss_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The stop-loss threshold as a fraction of weighted-average cost, frozen at build
    # time. Meaningful only when ``stop_loss_enabled`` is true; nullable because a
    # disabled session has no threshold (and pre-existing rows have none).
    stop_loss_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Whether this session opts into the deterministic portfolio risk guardrails,
    # chosen at build time and frozen for the session's lifetime (like the stop-loss
    # opt-in). When true, both build and rebalance clamp/redistribute/scale the AI's
    # target-weight vector so no asset exceeds ``max_allocation_pct``, no asset class
    # exceeds ``max_asset_class_pct``, and the invested fraction does not exceed
    # ``max_invested_pct`` (remainder held as cash). The per-asset cap reuses the
    # existing ``max_allocation_pct`` column (kept at 1.0 = no cap when disabled).
    # Non-nullable and defaults to false (opt-in); backfilled to false for pre-existing
    # sessions by the migration, so already-built sessions keep their prior behavior.
    risk_guardrails_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # The maximum fraction of the portfolio any single asset class may hold, frozen at
    # build time. Meaningful only when ``risk_guardrails_enabled`` is true; nullable
    # because a disabled session has no cap (and pre-existing rows have none).
    max_asset_class_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # The minimum number of positions the AI is asked to hold, frozen at build time.
    # Surfaced/logged rather than fabricated when the AI returns fewer names. Meaningful
    # only when ``risk_guardrails_enabled`` is true; nullable (disabled/pre-existing).
    min_positions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The maximum fraction of the allocated capital that may be invested (the remainder
    # is held as a cash buffer), frozen at build time. Meaningful only when
    # ``risk_guardrails_enabled`` is true; nullable (disabled/pre-existing rows).
    max_invested_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Whether this session opts into learning feedback, chosen at build time and frozen
    # for the session's lifetime (like the stop-loss/guardrail opt-ins). When true, the
    # rebalance agent is shown an advisory, cost-forward summary of the session's own
    # recent daily-run outcomes. Non-nullable and defaults to false (opt-in); backfilled
    # to false for pre-existing sessions by the migration, so already-built sessions keep
    # their prior (learning-off) behavior.
    learning_feedback_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # How many recent daily-run snapshots the rebalance agent is shown, frozen at build
    # time. Meaningful only when ``learning_feedback_enabled`` is true; nullable because
    # a disabled session has no window (and pre-existing rows have none). When an enabled
    # session has no explicit window, the build fills it from
    # ``settings.LEARNING_FEEDBACK_DEFAULT_WINDOW``.
    learning_feedback_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Whether this session opts into the company-fundamentals strategy, chosen at build
    # time and frozen for the session's lifetime (like the other opt-ins). When true and
    # the session is frozen on a fundamentals-aware rebalance prompt, each rebalance
    # attaches a per-ticker company-fundamentals block to the agent's candidates and
    # holdings. Non-nullable and defaults to false (opt-in); backfilled to false for
    # pre-existing sessions by the migration, so already-built sessions are unchanged.
    use_fundamentals: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Whether this session opts into the learned price-direction (price-ML) strategy,
    # chosen at build time and frozen for the session's lifetime (like the other opt-ins).
    # When true and the session is frozen on a price-ML-aware rebalance prompt, each
    # rebalance attaches a per-ticker price-ML advisory block to the agent's candidates
    # and holdings. Non-nullable and defaults to false (opt-in); backfilled to false for
    # pre-existing sessions by the migration, so already-built sessions are unchanged.
    use_price_ml: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Whether this session opts into the news-sentiment strategy, chosen at build time
    # and frozen for the session's lifetime (like the other opt-ins). When true and the
    # session is frozen on a sentiment-aware rebalance prompt, each rebalance attaches a
    # per-ticker recency-weighted news-tone block to the agent's candidates and holdings.
    # Non-nullable and defaults to false (opt-in); backfilled to false for pre-existing
    # sessions by the migration, so already-built sessions are unchanged.
    use_news_sentiment: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Whether this session opts into including the user's watchlist-membership assets
    # in the candidate universe the AI picks from, chosen at build time and frozen for
    # the session's lifetime (like the other opt-ins). When true, each rebalance (and
    # the opening allocation, which runs through the rebalance flow) assembles the
    # candidate universe from the union of universe- and watchlist-membership assets;
    # when false, from universe-membership assets only. Non-nullable and defaults to
    # false (opt-in); backfilled to false for pre-existing sessions by the migration,
    # so already-built sessions keep their universe-only candidate universe.
    include_watchlist: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Churn control: opt-in rules that hold back small or premature rebalance orders.
    # Editable after build; a value of 0 disables that individual rule.
    churn_control_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    churn_min_trade_usd: Mapped[float] = mapped_column(
        Float, nullable=False, default=100.0, server_default="100"
    )
    churn_drift_band_pct: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.02, server_default="0.02"
    )
    churn_min_holding_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=5, server_default="5"
    )

    trades: Mapped[list[PaperTrade]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    runs: Mapped[list[SessionRun]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    closed_positions: Mapped[list[ClosedPosition]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    positions: Mapped[list[SessionPosition]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    value_snapshots: Mapped[list[SessionValueSnapshot]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    stop_loss_quarantines: Mapped[list[StopLossQuarantine]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    capital_events: Mapped[list[SessionCapitalEvent]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    savings_plan: Mapped[SessionSavingsPlan | None] = relationship(
        uselist=False,
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    # View-only link to the traded portfolio so the session can surface its name
    # (the human-facing label). Eager-loaded to keep listing free of N+1 queries.
    portfolio: Mapped[Portfolio] = relationship(
        "Portfolio", lazy="joined", viewonly=True
    )

    @property
    def portfolio_name(self) -> str | None:
        """The traded portfolio's display name, if the portfolio still exists."""
        return self.portfolio.name if self.portfolio is not None else None


class PaperTrade(Base):
    """A single fill recorded during a paper-trading session."""

    __tablename__ = "paper_trades"
    __table_args__ = (
        Index("idx_paper_trades_session", "session_id"),
        Index("idx_paper_trades_executed", "executed_at"),
        Index("idx_paper_trades_ai_event", "ai_portfolio_event_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # The AI build/rebalance event that produced this trade, when applicable.
    # Nullable: non-AI strategies and legacy rows leave it empty. SET NULL on
    # event deletion so a trade outlives the audit row that referenced it.
    ai_portfolio_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_portfolio_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    ticker: Mapped[str] = mapped_column(Text, nullable=False)
    # Trade direction, from the broker vocabulary (buy/sell).
    side: Mapped[str] = mapped_column(_enum_column(OrderSide), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    notional: Mapped[float] = mapped_column(Float, nullable=False)
    signal_type: Mapped[str] = mapped_column(Text, nullable=False)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    order_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Broker order status of the fill (defaults to a completed 'filled').
    order_status: Mapped[str] = mapped_column(
        _enum_column(OrderStatus),
        nullable=False,
        server_default=OrderStatus.FILLED.value,
    )
    filled_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    filled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The asset-class-aware transaction cost assessed on this fill when it was
    # recorded (equity/non-crypto fills are free; crypto fills pay
    # ``CRYPTO_FEE_PCT`` of executed notional). Recorded here in addition to the
    # session's cumulative ``total_fees`` so the daily-run learning document can
    # attribute cost per order and per day. Non-nullable, defaults to 0; backfilled
    # to 0 for pre-existing trades (their fee is not reconstructed).
    fee: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )

    session: Mapped[PaperTradingSession] = relationship(back_populates="trades")


class SessionRun(Base):
    """A record of a single scan/rebalance run of a session."""

    __tablename__ = "session_runs"
    __table_args__ = (
        Index("idx_session_runs_session", "session_id", "run_at"),
        Index("idx_session_runs_ai_event", "ai_portfolio_event_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # The AI build/rebalance event that produced this run, when applicable.
    # Nullable: stop-loss and scheduled/manual scanner runs and legacy rows leave
    # it empty. SET NULL on event deletion so a run outlives the audit row.
    ai_portfolio_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_portfolio_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    signals_scanned: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    signals_actionable: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    orders_executed: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    orders_skipped: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    details: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    # One of cadence.paper_trading.constants.RunStatus values.
    status: Mapped[str] = mapped_column(
        _enum_column(RunStatus),
        nullable=False,
        server_default=RunStatus.SUCCESS.value,
    )
    # Free-form label for what triggered the run (e.g. 'scheduled', 'manual').
    run_trigger: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="scheduled"
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    session: Mapped[PaperTradingSession] = relationship(back_populates="runs")


class ClosedPosition(Base):
    """A closed position with realized P&L and holding period."""

    __tablename__ = "closed_positions"
    __table_args__ = (
        Index("idx_closed_positions_session", "session_id", "exit_date"),
        Index("idx_closed_positions_ai_event", "ai_portfolio_event_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # The AI rebalance event that closed this position, when applicable. Nullable
    # (non-AI strategies / legacy rows leave it empty); SET NULL on event delete.
    ai_portfolio_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_portfolio_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    ticker: Mapped[str] = mapped_column(Text, nullable=False)
    # Signed: positive for a long, negative for a short.
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    exit_price: Mapped[float] = mapped_column(Float, nullable=False)
    entry_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    exit_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    realized_pnl: Mapped[float] = mapped_column(Float, nullable=False)
    return_pct: Mapped[float] = mapped_column(Float, nullable=False)
    holding_days: Mapped[int] = mapped_column(Integer, nullable=False)

    session: Mapped[PaperTradingSession] = relationship(
        back_populates="closed_positions"
    )


class SessionPosition(Base):
    """A session's currently-open position in one ticker — the holdings ledger.

    One row per ``(session_id, ticker)`` currently held, carrying the open
    ``quantity``, a weighted-average ``avg_cost`` basis, and the ``opened_at``
    date. This ledger is the source of truth for what a session holds and at what
    cost: a buy opens or increases a row (re-computing the weighted average) and a
    full exit deletes it. The brokerage is used only to submit orders and to price
    positions — never to answer what a session holds. Unique on
    ``(session_id, ticker)`` so a session has at most one open row per ticker.
    """

    __tablename__ = "session_positions"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "ticker",
            name="uq_session_positions_session_ticker",
        ),
        Index("idx_session_positions_session", "session_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    ticker: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    avg_cost: Mapped[float] = mapped_column(Float, nullable=False)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    session: Mapped[PaperTradingSession] = relationship(back_populates="positions")


class SessionValueSnapshot(Base):
    """An end-of-day portfolio-value snapshot for a session — one row per day.

    Captured by the daily snapshot cron: each row marks the session's holdings to
    market and records its ``total_value`` (equity), ``cash_value``,
    ``positions_value`` (market value of holdings), and the day's profit and loss
    (absolute ``daily_pnl`` and fractional ``daily_pnl_pct``) versus the prior
    snapshot. ``positions`` is a denormalized per-holding breakdown (ticker,
    quantity, price, market value, unrealized P&L, return) read back as a unit for
    the report. Unique on ``(session_id, snapshot_date)`` so re-running the cron on
    the same day updates that day's row rather than duplicating it.
    """

    __tablename__ = "session_value_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "snapshot_date",
            name="uq_session_value_snapshots_session_date",
        ),
        Index(
            "idx_session_value_snapshots_session_date",
            "session_id",
            "snapshot_date",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    total_value: Mapped[float] = mapped_column(Float, nullable=False)
    cash_value: Mapped[float] = mapped_column(Float, nullable=False)
    positions_value: Mapped[float] = mapped_column(Float, nullable=False)
    daily_pnl: Mapped[float] = mapped_column(Float, nullable=False)
    daily_pnl_pct: Mapped[float] = mapped_column(Float, nullable=False)
    positions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    session: Mapped[PaperTradingSession] = relationship(
        back_populates="value_snapshots"
    )


class SessionDailyRunSnapshot(Base):
    """A backend-only, per-session, per-day consolidated learning record.

    One row per ``(session_id, run_date)``, assembled by a dedicated cron job that
    runs *after* the end-of-day value-snapshot (P&L) job — by which point the day's
    orders have been reconciled (filled prices known) and the ``SessionValueSnapshot``
    exists. It ties together, from data already persisted elsewhere (no recomputation
    of indicators, no re-running of the agent): the day's rebalance run and its AI
    reasoning / result, the technical-indicator values the agent saw, the run's
    outcome statistics, the day's filled orders (incl. reconciled filled price), and
    that day's P&L — the shape offline learning needs.

    ``document`` is the consolidated JSONB payload (``run`` | None, ``orders``,
    ``valuation``); the scalar columns (``session_id``, ``portfolio_id``,
    ``run_date``) are the only indexed/queryable fields. This record is **never**
    exposed through a read schema, read API, or frontend — mirroring the deliberate
    exclusion of ``AIPortfolioEvent.run_stats`` from the run-details read model.

    FKs are ``SET NULL`` so a learning row outlives the session/portfolio/event it
    references. Unique on ``(session_id, run_date)`` so re-running the assembly on the
    same day updates that day's row rather than duplicating it.
    """

    __tablename__ = "session_daily_run_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "run_date",
            name="uq_session_daily_run_snapshots_session_date",
        ),
        Index(
            "idx_session_daily_run_snapshots_session_date",
            "session_id",
            "run_date",
        ),
        Index(
            "idx_session_daily_run_snapshots_portfolio",
            "portfolio_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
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
    run_date: Mapped[date] = mapped_column(Date, nullable=False)
    # The day's rebalance/build/close run, when there was one (null on days with a
    # value snapshot but no run — weekends, skipped runs, stocks-only idle days).
    ai_portfolio_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_portfolio_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    document: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class BenchmarkPrice(Base):
    """One stored daily closing price for a benchmark index.

    The system owns this series: a scheduled cron job fetches each catalog
    benchmark's daily close and upserts it here. Comparisons for a session are
    derived on read from these rows (rebased to the session's start), so no
    per-session/per-snapshot benchmark value is stored. Unique on
    ``(benchmark, price_date)`` so re-running the ingestion updates a day's close
    rather than duplicating it; indexed on the same pair for the range reads.
    ``benchmark`` stores a :class:`~cadence.paper_trading.constants.Benchmark` id.
    """

    __tablename__ = "benchmark_prices"
    __table_args__ = (
        UniqueConstraint(
            "benchmark",
            "price_date",
            name="uq_benchmark_prices_benchmark_date",
        ),
        Index(
            "idx_benchmark_prices_benchmark_date",
            "benchmark",
            "price_date",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    benchmark: Mapped[str] = mapped_column(_enum_column(Benchmark), nullable=False)
    price_date: Mapped[date] = mapped_column(Date, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StopLossQuarantine(Base):
    """A per-session cooldown that keeps a just-stopped ticker out of rebalances.

    When the automatic stop-loss fully exits a position, a row is written here with
    ``excluded_until`` set a fixed number of trading days ahead
    (``STOP_LOSS_COOLDOWN_TRADING_DAYS``). The daily-rebalance candidate assembly
    filters out any candidate the session does not currently hold whose quarantine
    has not yet expired, so the AI cannot immediately re-buy the position it was just
    stopped out of. Rows are allowed to accumulate (one per stop-out); the assembly
    only cares whether any unexpired row exists for a ``(session_id, ticker)``.
    Indexed on ``(session_id, ticker)`` for that lookup.
    """

    __tablename__ = "stop_loss_quarantines"
    __table_args__ = (
        Index(
            "idx_stop_loss_quarantines_session_ticker",
            "session_id",
            "ticker",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    ticker: Mapped[str] = mapped_column(Text, nullable=False)
    # The moment the quarantine lapses; the ticker is excluded from rebalance
    # candidates only while ``now < excluded_until``.
    excluded_until: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    session: Mapped[PaperTradingSession] = relationship(
        back_populates="stop_loss_quarantines"
    )


class SessionCapitalEvent(Base):
    """A capital contribution added to a session after it was created.

    Each row records that an operator increased a session's capital by ``amount``
    with effect from ``effective_date``. The session's original build-time
    ``allocated_capital`` is NOT stored here — it is treated as an implicit baseline
    contribution (``allocated_capital`` minus the sum of these rows) so no data
    backfill is needed and a session with no rows behaves exactly as before. The
    analytics layer derives a session's contribution set from the baseline plus these
    rows to compute time-weighted, contribution-aware returns. Increase-only: amounts
    are always positive. Indexed on ``session_id`` for the per-session read.
    """

    __tablename__ = "session_capital_events"
    __table_args__ = (
        Index(
            "idx_session_capital_events_session",
            "session_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("paper_trading_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # The contributed amount; always positive (increase-only).
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    # The calendar date the contribution takes effect, used to split the return
    # series and to step up the contribution-aware benchmark overlay.
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    session: Mapped[PaperTradingSession] = relationship(
        back_populates="capital_events"
    )
