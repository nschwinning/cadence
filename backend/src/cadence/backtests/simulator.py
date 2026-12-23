"""Pure simulation of one bot configuration over historical bars.

Follows the live tick (``strategy_bots.service``) step by step, but decides on completed
bars and fills at the next regular open of the stock. The parity test keeps both in line.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import groupby
from math import floor

from cadence.backtests.calendar import MARKET_TIMEZONE, bar_times, in_regular_hours
from cadence.backtests.constants import BacktestBarSize
from cadence.backtests.metrics import Costs, SimulatedTrade, SimulationResult, ValueTracker
from cadence.strategy_bots.constants import SizingMethod
from cadence.strategy_bots.engine import (
    REASON_DRAWDOWN,
    REASON_STOP_LOSS,
    REASON_TAKE_PROFIT,
    take_profit_stop_loss_reason,
)
from cadence.strategy_bots.sizing import EntryCandidate, atr, plan_entries
from cadence.strategy_bots.strategy import (
    Bar,
    PositionView,
    SignalAction,
    Strategy,
    StrategyParams,
)


@dataclass(frozen=True)
class Sizing:
    """The position-sizing rules of a bot."""

    method: SizingMethod
    risk_pct: float
    atr_period: int
    atr_k: float
    max_position_pct: float
    max_positions: int
    cash_buffer_pct: float


@dataclass(frozen=True)
class SimulationConfig:
    strategy: Strategy
    params: StrategyParams
    take_profit_pct: float | None
    stop_loss_pct: float | None
    drawdown_stop_pct: float
    bar_size: BacktestBarSize
    initial_capital: float
    costs: Costs
    sizing: Sizing

    @property
    def history_length(self) -> int:
        """Bars per stock the strategy and the sizing look back on, as for a live bot."""
        return max(self.params.required_history, self.sizing.atr_period + 1)


@dataclass(frozen=True)
class _Position:
    quantity: int
    entry_at: datetime
    entry_price: float
    entry_reason: str
    entry_cost: float


@dataclass(frozen=True)
class _PendingBuy:
    shares: int
    expected_cost: float
    reason: str


@dataclass
class _Account:
    """Cash, positions and orders waiting for their stock's next open."""

    config: SimulationConfig
    cash: float
    positions: dict[str, _Position] = field(default_factory=dict)
    marks: dict[str, float] = field(default_factory=dict)
    pending_sells: dict[str, str] = field(default_factory=dict)
    pending_buys: dict[str, _PendingBuy] = field(default_factory=dict)
    trades: list[SimulatedTrade] = field(default_factory=list)

    def value(self) -> float:
        return self.cash + sum(
            position.quantity * self.marks[ticker] for ticker, position in self.positions.items()
        )

    def buy(self, ticker: str, order: _PendingBuy, price: float, at: datetime) -> None:
        costs = self.config.costs
        fill = price * (1 + costs.slippage)
        quantity = min(order.shares, floor(self.cash / (fill * (1 + costs.fee))))
        if quantity < 1:
            return
        fee = quantity * fill * costs.fee
        self.cash -= quantity * fill + fee
        self.positions[ticker] = _Position(
            quantity=quantity,
            entry_at=at,
            entry_price=fill,
            entry_reason=order.reason,
            entry_cost=fee + quantity * (fill - price),
        )
        self.marks[ticker] = fill

    def sell(self, ticker: str, price: float, at: datetime, reason: str) -> None:
        costs = self.config.costs
        position = self.positions.pop(ticker)
        fill = price * (1 - costs.slippage)
        fee = position.quantity * fill * costs.fee
        proceeds = position.quantity * fill - fee
        self.cash += proceeds
        self.trades.append(
            SimulatedTrade(
                ticker=ticker,
                quantity=position.quantity,
                entry_at=position.entry_at,
                entry_price=position.entry_price,
                entry_reason=position.entry_reason,
                exit_at=at,
                exit_price=fill,
                exit_reason=reason,
                cost=position.entry_cost + fee + position.quantity * (price - fill),
                profit=proceeds - self._paid(position),
            )
        )

    def open_trades(self) -> list[SimulatedTrade]:
        """The positions left at the end, valued at their last close."""
        return [
            SimulatedTrade(
                ticker=ticker,
                quantity=position.quantity,
                entry_at=position.entry_at,
                entry_price=position.entry_price,
                entry_reason=position.entry_reason,
                exit_at=None,
                exit_price=None,
                exit_reason=None,
                cost=position.entry_cost,
                profit=position.quantity * self.marks[ticker] - self._paid(position),
            )
            for ticker, position in sorted(self.positions.items())
        ]

    def _paid(self, position: _Position) -> float:
        return position.quantity * position.entry_price * (1 + self.config.costs.fee)


def simulate(
    config: SimulationConfig,
    bars: Iterable[tuple[str, Bar]],
    first_day: date,
    last_day: date,
) -> SimulationResult:
    """Trade ``config`` from ``first_day`` to ``last_day``.

    ``bars`` are ordered by time and then ticker, end with ``last_day`` and start early
    enough for the look-back; earlier bars only fill the look-back windows.
    """
    account = _Account(config, cash=config.initial_capital)
    tracker = ValueTracker(config.initial_capital)
    windows: dict[str, list[Bar]] = {}
    moments = moments_invested = 0
    stopped_at: datetime | None = None

    for timestamp, group in groupby(bars, key=lambda item: item[1].timestamp):
        current = dict(group)
        _extend_windows(windows, current, config.history_length)
        day = timestamp.astimezone(MARKET_TIMEZONE).date()
        if day < first_day or not in_regular_hours(config.bar_size, timestamp):
            continue
        opens_at, ends_at = bar_times(config.bar_size, timestamp)

        _fill_pending(account, current, opens_at)
        if config.bar_size is not BacktestBarSize.FIVE_MIN:
            _exit_inside_bars(account, current, opens_at, ends_at)
        for ticker in account.positions.keys() & current.keys():
            account.marks[ticker] = current[ticker].close

        value = account.value()
        tracker.record(day, value)
        moments += 1
        moments_invested += bool(account.positions)
        if stopped_at is not None:
            continue
        if value <= tracker.peak * (1.0 - config.drawdown_stop_pct):
            stopped_at = ends_at
            account.pending_buys.clear()
            for ticker in account.positions:
                account.pending_sells.setdefault(ticker, REASON_DRAWDOWN)
            continue

        _decide_exits(account, current, windows)
        _decide_entries(account, current, windows)

    return SimulationResult(
        trades=[*account.trades, *account.open_trades()],
        daily_values=tracker.daily_values(first_day, last_day),
        final_value=account.value(),
        max_drawdown=tracker.max_drawdown,
        time_invested_share=moments_invested / moments if moments else None,
        drawdown_stopped_at=stopped_at,
    )


def _extend_windows(windows: dict[str, list[Bar]], current: dict[str, Bar], length: int) -> None:
    for ticker, bar in current.items():
        window = windows.setdefault(ticker, [])
        window.append(bar)
        if len(window) > length:
            del window[0]


def _fill_pending(account: _Account, current: dict[str, Bar], opens_at: datetime) -> None:
    for ticker in sorted(account.pending_sells.keys() & current.keys()):
        account.sell(ticker, current[ticker].open, opens_at, account.pending_sells.pop(ticker))
    for ticker in sorted(account.pending_buys.keys() & current.keys()):
        account.buy(ticker, account.pending_buys.pop(ticker), current[ticker].open, opens_at)


def _exit_inside_bars(
    account: _Account, current: dict[str, Bar], opens_at: datetime, ends_at: datetime
) -> None:
    """Take-profit and stop-loss against the bar's range; the stop-loss wins when both hit."""
    config = account.config
    for ticker in sorted(account.positions.keys() & current.keys()):
        bar, entry_price = current[ticker], account.positions[ticker].entry_price
        if config.stop_loss_pct is not None:
            threshold = entry_price * (1.0 - config.stop_loss_pct)
            if bar.low <= threshold:
                gap = bar.open <= threshold
                price, at = (bar.open, opens_at) if gap else (threshold, ends_at)
                account.sell(ticker, price, at, REASON_STOP_LOSS)
                continue
        if config.take_profit_pct is not None:
            threshold = entry_price * (1.0 + config.take_profit_pct)
            if bar.high >= threshold:
                gap = bar.open >= threshold
                price, at = (bar.open, opens_at) if gap else (threshold, ends_at)
                account.sell(ticker, price, at, REASON_TAKE_PROFIT)


def _decide_exits(
    account: _Account, current: dict[str, Bar], windows: dict[str, list[Bar]]
) -> None:
    config = account.config
    for ticker in sorted(account.positions.keys() & current.keys()):
        position = account.positions[ticker]
        reason = None
        if config.bar_size is BacktestBarSize.FIVE_MIN:
            reason = take_profit_stop_loss_reason(
                avg_price=position.entry_price,
                price=current[ticker].close,
                take_profit_pct=config.take_profit_pct,
                stop_loss_pct=config.stop_loss_pct,
            )
        if reason is None:
            view = PositionView(quantity=position.quantity, avg_price=position.entry_price)
            signal = config.strategy.evaluate(windows[ticker], view, config.params)
            if signal.action is SignalAction.EXIT:
                reason = signal.reason
        if reason is not None:
            account.pending_sells[ticker] = reason


def _decide_entries(
    account: _Account, current: dict[str, Bar], windows: dict[str, list[Bar]]
) -> None:
    config, sizing = account.config, account.config.sizing
    staying = account.positions.keys() - account.pending_sells.keys()
    open_positions = len(staying) + len(account.pending_buys)
    if open_positions >= sizing.max_positions:
        return
    candidates: list[EntryCandidate] = []
    reasons: dict[str, str] = {}
    for ticker in sorted(current.keys() - staying - account.pending_buys.keys()):
        window: Sequence[Bar] = windows[ticker]
        signal = config.strategy.evaluate(window, None, config.params)
        if signal.action is not SignalAction.ENTER_LONG:
            continue
        reasons[ticker] = signal.reason
        candidates.append(
            EntryCandidate(
                ticker=ticker,
                symbol=ticker,
                asset_id=0,
                price=current[ticker].close,
                atr_value=(
                    atr(window, sizing.atr_period)
                    if sizing.method is SizingMethod.ATR_RISK
                    else None
                ),
            )
        )
    if not candidates:
        return
    available_cash = (
        account.cash
        - sum(order.expected_cost for order in account.pending_buys.values())
        + sum(
            account.positions[ticker].quantity * account.marks[ticker]
            for ticker in account.pending_sells
        )
    )
    for planned in plan_entries(
        candidates,
        budget=config.initial_capital,
        available_cash=available_cash,
        open_positions=open_positions,
        max_positions=sizing.max_positions,
        sizing_method=sizing.method,
        risk_pct=sizing.risk_pct,
        atr_k=sizing.atr_k,
        max_position_pct=sizing.max_position_pct,
        cash_buffer_pct=sizing.cash_buffer_pct,
    ):
        ticker = planned.candidate.ticker
        account.pending_buys[ticker] = _PendingBuy(planned.shares, planned.cost, reasons[ticker])
