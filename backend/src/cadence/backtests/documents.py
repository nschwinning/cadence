"""The JSON documents stored with a backtest run.

A run keeps its own copy of every rule it used, so later changes to a preset or to the
sizing settings do not change what a stored result means.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict

from cadence.backtests.calendar import trading_days
from cadence.backtests.constants import BacktestBarSize, BacktestSegment
from cadence.backtests.metrics import Costs, split_trading_days
from cadence.backtests.simulator import Sizing
from cadence.strategy_bots.constants import MarketDataFeed


class _Document(BaseModel):
    model_config = ConfigDict(frozen=True)


class PresetSettings(_Document):
    """A bot preset as it was when the run started."""

    key: str
    display_name: str
    strategy_key: str
    strategy_params: dict[str, Any]
    take_profit_pct: float | None
    stop_loss_pct: float | None
    drawdown_stop_pct: float


class Stock(_Document):
    ticker: str
    #: Alpaca's spelling, under which the bars are stored.
    symbol: str


class BacktestSettings(_Document):
    """Everything that determines a run's results."""

    presets: list[PresetSettings]
    bar_sizes: list[BacktestBarSize]
    stocks: list[Stock]
    start: date
    end: date
    test_share: float
    initial_capital: float
    costs: Costs
    feed: MarketDataFeed
    sizing: Sizing

    def segments(self) -> dict[BacktestSegment, tuple[date, date]]:
        """First and last trading day of the selection and the test period."""
        selection, test = split_trading_days(trading_days(self.start, self.end), self.test_share)
        return {
            BacktestSegment.SELECTION: (selection[0], selection[-1]),
            BacktestSegment.TEST: (test[0], test[-1]),
        }


class Coverage(_Document):
    """The bars one stock had in the run's period, at one bar size."""

    bar_size: BacktestBarSize
    ticker: str
    first_day: date | None
    last_day: date | None
    days: int
    bars: int
    #: The first bar came after the period's first trading day.
    starts_late: bool

    @property
    def missing(self) -> bool:
        return self.first_day is None


class HoldFigures(_Document):
    """What buying at the start of a segment and holding returned."""

    total_return: float
    max_drawdown: float
    daily_values: list[tuple[date, float]]


class Comparison(_Document):
    """Buy-and-hold at one bar size in one segment; ``None`` without any bars."""

    bar_size: BacktestBarSize
    segment: BacktestSegment
    equal_weight: HoldFigures | None
    market: HoldFigures | None
