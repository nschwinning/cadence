"""SQLAlchemy 2.0 ORM models for the strategy-bot subsystem.

Schema is owned by Alembic; these models are the source of truth for autogenerate.
Deliberately independent of the paper-trading tables (no cross-domain foreign keys):

- ``bot_sessions`` — one row per bot, binding a strategy to a **set** of universe
  equities traded from a single shared ``cash`` pool (the hard budget ceiling),
  carrying its sizing config and risk parameters.
- ``bot_symbols`` — the session's traded symbol set (one row per eligible universe
  asset the bot may trade), unique on ``(bot_session_id, ticker)``.
- ``bot_positions`` — one row per **open** long position (at most one per symbol, no
  pyramiding), unique on ``(bot_session_id, ticker)``; deleted on full exit.
- ``bot_trades`` — individual fills recorded by the engine (buys and sells).
- ``bot_value_snapshots`` — one daily portfolio-value snapshot per session per day
  (the equity curve), unique on ``(bot_session_id, snapshot_date)``.

``bot_sessions`` references ``assets`` through ``bot_symbols``/``bot_positions`` (the
shared-universe read seam). Deleting an asset clears that reference and the bot trades
on by ticker. The child tables FK to the session and cascade-delete
with it.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import Enum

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

from cadence.accounts.models import LEGACY_OWNER_ID, User
from cadence.broker.models import OrderSide, OrderStatus
from cadence.database import Base
from cadence.strategy_bots.constants import BotSessionStatus, SizingMethod


def _enum_column(enum: type[Enum]) -> SQLEnum:
    """A non-native enum column storing the member ``value`` (like the assets domain)."""
    return SQLEnum(
        enum,
        native_enum=False,
        values_callable=lambda e: [member.value for member in e],
    )


class BotSession(Base):
    """A strategy bot: one deterministic strategy applied to a set of universe equities.

    Long-only, equities-only. The session trades a set of symbols (``symbols``) from a
    single shared ``cash`` pool whose starting balance is ``initial_capital`` — a hard
    budget ceiling the sum of open-position cost can never exceed. Open positions live in
    the ``positions`` collection (at most one per symbol, no pyramiding), each sized by
    the configured ``sizing_method`` and bounded by ``max_position_pct`` and
    ``max_positions``. ``peak_value`` tracks the running high-water mark used by the
    drawdown kill-switch. ``allocated_capital`` is the running total of contributed
    capital (equal to ``initial_capital``; no capital-increase path), surfaced so the
    dashboard contribution math matches the AI sessions.
    """

    __tablename__ = "bot_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    # The user who owns this bot session (see :mod:`cadence.accounts`).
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

    # The registered strategy driving this bot (a StrategyKey value). Stored as
    # free text (like paper_trading.strategy_key) so a new strategy is additive;
    # creation rejects an unregistered key.
    strategy_key: Mapped[str] = mapped_column(Text, nullable=False)
    # Optional human-facing label; falls back to "<strategy> · <n symbols>" in reads.
    label: Mapped[str | None] = mapped_column(Text, nullable=True)
    # One of cadence.strategy_bots.constants.BotSessionStatus values.
    status: Mapped[str] = mapped_column(
        _enum_column(BotSessionStatus),
        nullable=False,
        server_default=BotSessionStatus.ACTIVE.value,
    )
    # The benchmark index this bot is compared against (a Benchmark catalog id).
    benchmark: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="SP500"
    )
    initial_capital: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="100000"
    )
    allocated_capital: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="100000"
    )
    # The shared cash pool (uninvested capital). Starts at ``initial_capital``;
    # decremented on a buy and incremented on a sell. Authoritative cash balance.
    cash: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="100000"
    )
    # Position-sizing method (a SizingMethod value).
    sizing_method: Mapped[str] = mapped_column(
        _enum_column(SizingMethod),
        nullable=False,
        server_default=SizingMethod.ATR_RISK.value,
    )
    # Fraction of the budget risked per position under ATR sizing.
    risk_pct: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="0.01"
    )
    # ATR lookback period (bars) used by ATR risk-based sizing.
    atr_period: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="14"
    )
    # ATR multiple defining per-share risk under ATR risk-based sizing.
    atr_k: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="2.0"
    )
    # Maximum fraction of the budget any single position may consume.
    max_position_pct: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="0.25"
    )
    # Maximum number of concurrent open positions.
    max_positions: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="10"
    )
    # Strategy parameters (e.g. fast/slow SMA windows), validated against the
    # strategy's params schema at creation and read back verbatim by the runner.
    strategy_params: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    # Optional risk exits, as fractions of each position's average cost. Null = off.
    take_profit_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Drawdown kill-switch threshold (fraction of peak value). Non-null: always on.
    drawdown_stop_pct: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="0.25"
    )
    # Cash buffer reserved before sizing (fraction of the budget).
    cash_buffer_pct: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="0.02"
    )
    # Running high-water mark of total value, for the drawdown kill-switch. Seeded
    # to the initial capital at creation; updated by the tick/snapshot path.
    peak_value: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="100000"
    )
    # Running totals maintained by the engine as trades are recorded.
    total_trades: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    realised_pnl: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="0"
    )
    total_fees: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="0"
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
    last_tick_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Why/when the session stopped (a StopReason value / timestamp). Null for
    # sessions already stopped before this metadata was recorded (no backfill).
    stop_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Cached AI session-summary narrative for a stopped bot, generated lazily on
    # first view and reused while ``summary_fingerprint`` matches the summarized
    # inputs. All null until the first successful generation.
    summary_narrative: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_fingerprint: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Provenance: the bot preset the session started from (a presets key; null when
    # no preset was used), whether its effective strategy params / risk controls were
    # changed from that preset (computed once at creation), and who created it (a
    # BotOrigin value). Older rows read as "no preset, not customized, manual".
    preset_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    preset_customized: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false", default=False
    )
    origin: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="manual", default="manual"
    )
    # The bot orchestrator that deployed this session (null for manual sessions), and
    # when its remaining cash was returned to that orchestrator's free capital (set once,
    # after the session is stopped and flat). Only the column is mapped here: the
    # strategy-bot subsystem stays unaware of the orchestrator package.
    orchestrator_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bot_orchestrators.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    capital_returned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Tick failure state: when processing this session last failed, why (non-secret,
    # e.g. the broker's rejection), and how many ticks in a row have failed. Cleared by
    # the next tick that processes the session successfully.
    last_failure_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_failure_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )

    symbols: Mapped[list[BotSymbol]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="BotSymbol.ticker",
    )
    positions: Mapped[list[BotPosition]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="BotPosition.ticker",
    )
    trades: Mapped[list[BotTrade]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    value_snapshots: Mapped[list[BotValueSnapshot]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    value_points: Mapped[list[BotValuePoint]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def is_flat(self) -> bool:
        """Whether the session currently holds no open positions."""
        return not self.positions


class BotSymbol(Base):
    """One eligible universe equity in a session's tradable symbol set.

    The set is fixed at creation (hand-picked or snapshotted from the whole eligible
    universe). ``ticker``/``alpaca_symbol`` are frozen at creation for ordering and the
    broker/market-data calls without re-reading the asset row.
    """

    __tablename__ = "bot_symbols"
    __table_args__ = (
        UniqueConstraint(
            "bot_session_id",
            "ticker",
            name="uq_bot_symbols_session_ticker",
        ),
        Index("idx_bot_symbols_session", "bot_session_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    bot_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bot_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # NULL once the asset left the universe.
    asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("assets.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    # The asset's canonical ticker, frozen at creation for display and ordering.
    ticker: Mapped[str] = mapped_column(Text, nullable=False)
    # The broker/market-data symbol (Alpaca form when known), frozen at creation.
    alpaca_symbol: Mapped[str] = mapped_column(Text, nullable=False)

    session: Mapped[BotSession] = relationship(back_populates="symbols")


class BotPosition(Base):
    """A single open long position held by a bot session (at most one per symbol)."""

    __tablename__ = "bot_positions"
    __table_args__ = (
        UniqueConstraint(
            "bot_session_id",
            "ticker",
            name="uq_bot_positions_session_ticker",
        ),
        Index("idx_bot_positions_session", "bot_session_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    bot_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bot_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # NULL once the asset left the universe.
    asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("assets.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    # The asset's canonical ticker, frozen at open for display and ordering.
    ticker: Mapped[str] = mapped_column(Text, nullable=False)
    # The broker/market-data symbol (Alpaca form when known), frozen at open.
    alpaca_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    avg_price: Mapped[float] = mapped_column(Float, nullable=False)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # When an exit was first refused because the account held less than
    # ``quantity``; cleared once an exit is submitted. NULL means not blocked.
    exit_blocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    session: Mapped[BotSession] = relationship(back_populates="positions")


class BotTrade(Base):
    """A single fill recorded by the bot engine (a buy entry or a sell exit)."""

    __tablename__ = "bot_trades"
    __table_args__ = (
        Index("idx_bot_trades_session", "bot_session_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    bot_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bot_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Trade direction, from the broker vocabulary (buy/sell).
    side: Mapped[str] = mapped_column(_enum_column(OrderSide), nullable=False)
    ticker: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    filled_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    fees: Mapped[float] = mapped_column(
        Float, nullable=False, server_default="0"
    )
    # The strategy/engine reason that produced this fill (e.g. "sma_up_cross",
    # "stop_loss", "drawdown_kill_switch"), for the trade ledger.
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    order_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Broker order status of the fill (defaults to a completed 'filled').
    status: Mapped[str] = mapped_column(
        _enum_column(OrderStatus),
        nullable=False,
        server_default=OrderStatus.FILLED.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    session: Mapped[BotSession] = relationship(back_populates="trades")


class BotValueSnapshot(Base):
    """A daily portfolio-value snapshot for a bot session — one row per day.

    Captured by the daily bot-snapshot cron: marks the session's holding (if any)
    to market and records its ``total_value`` (equity), plus the cumulative
    ``realised_pnl`` and live ``unrealised_pnl`` at capture time. Unique on
    ``(bot_session_id, snapshot_date)`` so re-running the cron on the same day
    updates that day's row rather than duplicating it.
    """

    __tablename__ = "bot_value_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "bot_session_id",
            "snapshot_date",
            name="uq_bot_value_snapshots_session_date",
        ),
        Index(
            "idx_bot_value_snapshots_session_date",
            "bot_session_id",
            "snapshot_date",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    bot_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bot_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    total_value: Mapped[float] = mapped_column(Float, nullable=False)
    realised_pnl: Mapped[float] = mapped_column(Float, nullable=False)
    unrealised_pnl: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    session: Mapped[BotSession] = relationship(back_populates="value_snapshots")


class BotValuePoint(Base):
    """An intraday portfolio-value point for a bot session — one row per tick.

    Captured by the five-minute tick for each session it processes: records the
    session's ``total_value`` (equity) plus cumulative ``realised_pnl`` and live
    ``unrealised_pnl`` at the tick time. These feed the chart's intraday (``5min``)
    and ``hourly`` resolutions; the daily snapshot job prunes points older than the
    retention window so this table stays bounded.
    """

    __tablename__ = "bot_value_points"
    __table_args__ = (
        Index(
            "idx_bot_value_points_session_time",
            "bot_session_id",
            "captured_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    bot_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bot_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    total_value: Mapped[float] = mapped_column(Float, nullable=False)
    realised_pnl: Mapped[float] = mapped_column(Float, nullable=False)
    unrealised_pnl: Mapped[float] = mapped_column(Float, nullable=False)

    session: Mapped[BotSession] = relationship(back_populates="value_points")


class BotTickRun(Base):
    """The outcome of one bot tick request — kept for a week to surface tick health.

    Written for every tick, including market-closed no-ops and ticks that crashed (with
    their error); the daily snapshot job deletes rows past the retention window.
    """

    __tablename__ = "bot_tick_runs"
    __table_args__ = (Index("idx_bot_tick_runs_ran_at", "ran_at"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    ran_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    market_open: Mapped[bool] = mapped_column(Boolean, nullable=False)
    processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flattened: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reconciled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Set only when the tick itself failed before completing.
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class BotTickDecision(Base):
    """What one tick decided for one bot, per symbol and open position, and why.

    ``items`` holds ``{ticker, phase, outcome, reason}`` objects; ``outcome_counts`` maps
    each outcome to its count in ``items``. Written in the bot's own unit of work, so a
    bot whose tick failed has none. The daily snapshot job prunes old rows.
    """

    __tablename__ = "bot_tick_decisions"
    __table_args__ = (
        Index("idx_bot_tick_decisions_session_time", "bot_session_id", "ticked_at"),
        Index("idx_bot_tick_decisions_ticked_at", "ticked_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    bot_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("bot_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    ticked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    skipped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    outcome_counts: Mapped[dict[str, int]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    items: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
