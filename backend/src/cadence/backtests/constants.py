"""Enumerations and fixed limits for backtests."""

from __future__ import annotations

from datetime import date
from enum import StrEnum


class BacktestBarSize(StrEnum):
    """Signal bar sizes a run can compare. The value is Alpaca's ``timeframe``."""

    FIVE_MIN = "5Min"
    ONE_HOUR = "1Hour"
    ONE_DAY = "1Day"


class BacktestStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


#: Statuses of a run that has not ended yet.
LIVE_STATUSES = (BacktestStatus.QUEUED, BacktestStatus.RUNNING)


class BacktestSegment(StrEnum):
    """The two separately simulated parts of a run's period."""

    SELECTION = "selection"
    TEST = "test"


#: Regular-hours bars per stock and trading day, for the work limit.
BARS_PER_DAY = {
    BacktestBarSize.FIVE_MIN: 78,
    BacktestBarSize.ONE_HOUR: 7,
    BacktestBarSize.ONE_DAY: 1,
}

#: Alpaca's stock history starts here.
EARLIEST_START = date(2016, 1, 1)
MIN_SEGMENT_TRADING_DAYS = 20

DEFAULT_INITIAL_CAPITAL = 10_000.0
DEFAULT_TEST_SHARE = 0.3
DEFAULT_FEE_BPS = 0.0
DEFAULT_SLIPPAGE_BPS = 3.0

#: The market comparison; loaded with every run, never traded by it.
MARKET_SYMBOL = "SPY"

#: Shown with every run and copied into its report.
RESULT_LIMITS = (
    ("Only today's stock list is tested. Companies that have since been delisted are missing, "
    "which makes past results look better than they were. Holding the same stocks carries the "
    "same bias, so the difference to it is the fairer figure."),
    ("Every time the same test period is used to choose between ideas, it says less about the "
    "future. Many combinations also produce lucky ones."),
    ("Fills are assumed: the open of the stock's next bar in regular hours plus a fixed slippage. "
    "A signal on a day's last bar fills at the next day's open. On hourly and daily bars, "
    "take-profit and stop-loss fill at their threshold."),
    ("When one hourly or daily bar reaches both take-profit and stop-loss, the stop-loss is "
    "assumed. Presets with narrow thresholds therefore come out too low, above all on daily bars."),
    ("IEX prices come from a small part of all US trades, so opens, highs and lows can differ from "
    "the whole market. Repeat a promising run with SIP."),
    ("Live bots currently trade on 5-minute bars only. Results for hourly and daily bars cannot be "
    "deployed yet."),
    ("The first hourly bar starts at 9:00, before the 9:30 market open, and shortened trading days "
    "are treated as full ones."),
)
