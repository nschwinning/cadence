"""ORM models for backtests.

* ``BacktestRun`` — one run of either kind: frozen settings, progress, outcome, bar coverage
  and, for bots, the buy-and-hold comparison.
* ``BacktestResult`` — one preset on one bar size in one segment (selection or test).
* ``BacktestTrade`` — one simulated round trip; without exit fields it was still open.
* ``PortfolioBacktestResult`` — one simulation of a portfolio backtest.
* ``HistoricalBarDay`` / ``HistoricalBarRange`` — downloaded bars, shared by all runs, and
  the date ranges already requested. Both can be downloaded again and are left out of backups.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import Enum
from typing import Any

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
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
from cadence.backtests.constants import (
    BacktestBarSize,
    BacktestKind,
    BacktestSegment,
    BacktestStatus,
    PortfolioSeries,
)
from cadence.database import Base
from cadence.strategy_bots.constants import MarketDataFeed


def _enum_column(enum: type[Enum]) -> SQLEnum:
    """A non-native enum column storing the member ``value``."""
    return SQLEnum(
        enum,
        native_enum=False,
        values_callable=lambda e: [member.value for member in e],
    )


class BacktestRun(Base):
    """One backtest run of a user."""

    __tablename__ = "backtest_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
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

    kind: Mapped[str] = mapped_column(
        _enum_column(BacktestKind), nullable=False, server_default=BacktestKind.BOTS.value
    )
    status: Mapped[str] = mapped_column(
        _enum_column(BacktestStatus),
        nullable=False,
        server_default=BacktestStatus.QUEUED.value,
    )
    # What the run is doing right now, in words.
    step: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Finished and planned combinations (preset x bar size), or simulations of a portfolio run.
    combinations_done: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    combinations_total: Mapped[int] = mapped_column(Integer, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A dumped ``BacktestSettings`` or, for a portfolio run, ``PortfolioSettings``.
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # One dumped ``Coverage`` per bar size and stock.
    coverage: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    # One dumped ``Comparison`` per bar size and segment.
    buy_and_hold: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    results: Mapped[list[BacktestResult]] = relationship(
        back_populates="run", cascade="all, delete-orphan", passive_deletes=True
    )
    portfolio_results: Mapped[list[PortfolioBacktestResult]] = relationship(
        back_populates="run", cascade="all, delete-orphan", passive_deletes=True
    )


class BacktestResult(Base):
    """Figures and daily values of one preset on one bar size in one segment.

    Shares are fractions; a figure that cannot be computed is ``NULL``.
    """

    __tablename__ = "backtest_results"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "preset_key", "bar_size", "segment", name="uq_backtest_result_combination"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("backtest_runs.id", ondelete="CASCADE"), nullable=False
    )
    preset_key: Mapped[str] = mapped_column(Text, nullable=False)
    bar_size: Mapped[str] = mapped_column(_enum_column(BacktestBarSize), nullable=False)
    segment: Mapped[str] = mapped_column(_enum_column(BacktestSegment), nullable=False)
    total_return: Mapped[float] = mapped_column(Float, nullable=False)
    max_drawdown: Mapped[float] = mapped_column(Float, nullable=False)
    closed_trades: Mapped[int] = mapped_column(Integer, nullable=False)
    winner_share: Mapped[float | None] = mapped_column(Float, nullable=True)
    average_trade_bps: Mapped[float | None] = mapped_column(Float, nullable=True)
    profit_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    median_holding_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_invested_share: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_cost: Mapped[float] = mapped_column(Float, nullable=False)
    open_positions: Mapped[int] = mapped_column(Integer, nullable=False)
    drawdown_stopped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # ``[[ISO date, value], ...]``, one entry per trading day.
    daily_values: Mapped[list[list[Any]]] = mapped_column(JSONB, nullable=False)

    run: Mapped[BacktestRun] = relationship(back_populates="results")
    trades: Mapped[list[BacktestTrade]] = relationship(
        back_populates="result", cascade="all, delete-orphan", passive_deletes=True
    )


class BacktestTrade(Base):
    """One simulated position from entry to exit (or to the end of the segment)."""

    __tablename__ = "backtest_trades"
    __table_args__ = (Index("idx_backtest_trades_result_ticker", "result_id", "ticker"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    result_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("backtest_results.id", ondelete="CASCADE"), nullable=False
    )
    ticker: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    entry_reason: Mapped[str] = mapped_column(Text, nullable=False)
    exit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Fees plus slippage of both sides, in USD.
    cost: Mapped[float] = mapped_column(Float, nullable=False)
    # Result after costs, in USD; for an open position valued at its last close.
    profit: Mapped[float] = mapped_column(Float, nullable=False)

    result: Mapped[BacktestResult] = relationship(back_populates="trades")


class PortfolioBacktestResult(Base):
    """One simulation of a portfolio backtest: a variant or comparison, its schedule and costs."""

    __tablename__ = "portfolio_backtest_results"
    __table_args__ = (
        UniqueConstraint("run_id", "series", name="uq_portfolio_backtest_result_series"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("backtest_runs.id", ondelete="CASCADE"), nullable=False
    )
    series: Mapped[str] = mapped_column(_enum_column(PortfolioSeries), nullable=False)
    # A dumped ``PortfolioFigures``.
    figures: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # ``[[ISO date, value], ...]``, one entry per trading day.
    daily_values: Mapped[list[list[Any]]] = mapped_column(JSONB, nullable=False)
    # Dumped ``MonthlyRanking`` and ``OrderRecord`` documents; only the report needs them.
    rankings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, deferred=True)
    orders: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, deferred=True)

    run: Mapped[BacktestRun] = relationship(back_populates="portfolio_results")


class HistoricalBarDay(Base):
    """All bars of one symbol, bar size and feed on one New York trading day."""

    __tablename__ = "historical_bar_days"

    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    bar_size: Mapped[str] = mapped_column(_enum_column(BacktestBarSize), primary_key=True)
    feed: Mapped[str] = mapped_column(_enum_column(MarketDataFeed), primary_key=True)
    trading_day: Mapped[date] = mapped_column(Date, primary_key=True)
    # Bar open times as Unix seconds, oldest first; the other arrays run parallel to it.
    times: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), nullable=False)
    opens: Mapped[list[float]] = mapped_column(ARRAY(Float), nullable=False)
    highs: Mapped[list[float]] = mapped_column(ARRAY(Float), nullable=False)
    lows: Mapped[list[float]] = mapped_column(ARRAY(Float), nullable=False)
    closes: Mapped[list[float]] = mapped_column(ARRAY(Float), nullable=False)
    volumes: Mapped[list[float]] = mapped_column(ARRAY(Float), nullable=False)


class HistoricalBarRange(Base):
    """A date range already requested, so a day without trades is not requested again."""

    __tablename__ = "historical_bar_ranges"

    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    bar_size: Mapped[str] = mapped_column(_enum_column(BacktestBarSize), primary_key=True)
    feed: Mapped[str] = mapped_column(_enum_column(MarketDataFeed), primary_key=True)
    start_date: Mapped[date] = mapped_column(Date, primary_key=True)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
