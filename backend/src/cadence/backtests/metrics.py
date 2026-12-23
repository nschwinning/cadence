"""Pure figures for a simulated segment and the buy-and-hold comparison."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import groupby
from statistics import fmean, median

from cadence.backtests.calendar import MARKET_TIMEZONE, in_regular_hours, trading_days
from cadence.backtests.constants import BacktestBarSize
from cadence.strategy_bots.strategy import Bar

BASIS_POINT = 1e-4


@dataclass(frozen=True)
class Costs:
    """Costs of every simulated trade, in basis points of its value."""

    fee_bps: float
    slippage_bps: float

    @property
    def fee(self) -> float:
        return self.fee_bps * BASIS_POINT

    @property
    def slippage(self) -> float:
        return self.slippage_bps * BASIS_POINT


@dataclass
class ValueTracker:
    """Follows a portfolio value: peak, largest drawdown and the last value of each day."""

    capital: float
    peak: float = field(init=False)
    max_drawdown: float = field(default=0.0, init=False)
    _by_day: dict[date, float] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self.peak = self.capital

    def record(self, day: date, value: float) -> None:
        self.peak = max(self.peak, value)
        self.max_drawdown = max(self.max_drawdown, 1.0 - value / self.peak)
        self._by_day[day] = value

    def daily_values(self, first_day: date, last_day: date) -> list[tuple[date, float]]:
        """One value per trading day; a day without bars keeps the value before it."""
        values: list[tuple[date, float]] = []
        current = self.capital
        for day in trading_days(first_day, last_day):
            current = self._by_day.get(day, current)
            values.append((day, current))
        return values


@dataclass(frozen=True)
class SimulatedTrade:
    """One round trip, or a position still open at the end (no exit fields)."""

    ticker: str
    quantity: int
    entry_at: datetime
    entry_price: float
    entry_reason: str
    exit_at: datetime | None
    exit_price: float | None
    exit_reason: str | None
    #: Fees and slippage of both sides.
    cost: float
    #: Result after costs; for an open position valued at its last close.
    profit: float


@dataclass(frozen=True)
class SimulationResult:
    trades: list[SimulatedTrade]
    daily_values: list[tuple[date, float]]
    final_value: float
    max_drawdown: float
    #: Share of the regular-hours bar times with a position; ``None`` without any bar.
    time_invested_share: float | None
    drawdown_stopped_at: datetime | None


@dataclass(frozen=True)
class Figures:
    """Result figures; ``None`` means the figure cannot be computed."""

    total_return: float
    max_drawdown: float
    closed_trades: int
    winner_share: float | None
    average_trade_bps: float | None
    profit_factor: float | None
    median_holding_seconds: float | None
    time_invested_share: float | None
    total_cost: float
    open_positions: int
    drawdown_stopped_at: datetime | None


def figures(result: SimulationResult, capital: float) -> Figures:
    closed = [trade for trade in result.trades if trade.exit_at is not None]
    gains = sum(trade.profit for trade in closed if trade.profit > 0)
    losses = -sum(trade.profit for trade in closed if trade.profit < 0)
    return Figures(
        total_return=result.final_value / capital - 1.0,
        max_drawdown=result.max_drawdown,
        closed_trades=len(closed),
        winner_share=fmean(trade.profit > 0 for trade in closed) if closed else None,
        average_trade_bps=(
            fmean(trade.profit / (trade.quantity * trade.entry_price) for trade in closed)
            / BASIS_POINT
            if closed
            else None
        ),
        profit_factor=gains / losses if losses > 0 else None,
        median_holding_seconds=(
            median(
                (trade.exit_at - trade.entry_at).total_seconds()
                for trade in closed
                if trade.exit_at is not None
            )
            if closed
            else None
        ),
        time_invested_share=result.time_invested_share,
        total_cost=sum(trade.cost for trade in result.trades),
        open_positions=len(result.trades) - len(closed),
        drawdown_stopped_at=result.drawdown_stopped_at,
    )


@dataclass(frozen=True)
class HoldResult:
    """What buying at the start and holding would have returned."""

    total_return: float
    max_drawdown: float
    daily_values: list[tuple[date, float]]


def buy_and_hold(
    bars: Iterable[tuple[str, Bar]],
    tickers: Collection[str],
    *,
    bar_size: BacktestBarSize,
    capital: float,
    costs: Costs,
    first_day: date,
    last_day: date,
) -> HoldResult | None:
    """Split ``capital`` equally over ``tickers``, each bought at its first regular open.

    ``tickers`` are the stocks that have bars in the period; without any there is no result.
    Fractional shares are allowed, and a stock's part stays in cash until its first bar.
    """
    if not tickers:
        return None
    part = capital / len(tickers)
    cash = capital
    shares: dict[str, float] = {}
    marks: dict[str, float] = {}
    tracker = ValueTracker(capital)
    value = capital
    for timestamp, group in groupby(bars, key=lambda item: item[1].timestamp):
        day = timestamp.astimezone(MARKET_TIMEZONE).date()
        if day < first_day or not in_regular_hours(bar_size, timestamp):
            continue
        for ticker, bar in group:
            if ticker not in shares:
                shares[ticker] = part / (bar.open * (1 + costs.slippage) * (1 + costs.fee))
                cash -= part
            marks[ticker] = bar.close
        value = cash + sum(shares[ticker] * mark for ticker, mark in marks.items())
        tracker.record(day, value)
    return HoldResult(
        total_return=value / capital - 1.0,
        max_drawdown=tracker.max_drawdown,
        daily_values=tracker.daily_values(first_day, last_day),
    )


def rank_key(selection_return: float | None) -> float:
    """Sort key that puts the best selection return first and a missing one last."""
    return float("inf") if selection_return is None else -selection_return


def split_trading_days(days: Sequence[date], test_share: float) -> tuple[list[date], list[date]]:
    """The selection days and the later test days."""
    test_count = round(len(days) * test_share)
    boundary = len(days) - test_count
    return list(days[:boundary]), list(days[boundary:])
