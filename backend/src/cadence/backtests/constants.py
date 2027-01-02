"""Enumerations and fixed limits for backtests."""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from cadence.assets.category import UniverseKey
from cadence.strategy_bots.constants import MarketDataFeed


class BacktestBarSize(StrEnum):
    """Signal bar sizes a run can compare. The value is Alpaca's ``timeframe``."""

    FIVE_MIN = "5Min"
    ONE_HOUR = "1Hour"
    ONE_DAY = "1Day"


class BacktestKind(StrEnum):
    """What a run tests."""

    BOTS = "bots"
    PORTFOLIO = "portfolio"


class PortfolioSeries(StrEnum):
    """The simulations of a portfolio backtest, in the order they are shown."""

    MAIN = "main"
    BROADER = "broader"
    SHORTER_LOOKBACK = "shorter_lookback"
    WITHOUT_INDICATORS = "without_indicators"
    EQUAL_WEIGHT = "equal_weight"
    SPY = "spy"
    MDY = "mdy"
    IJR = "ijr"
    MAIN_10BPS = "main_10bps"
    EQUAL_WEIGHT_10BPS = "equal_weight_10bps"
    MAIN_WEEKLY = "main_weekly"
    MAIN_DAILY = "main_daily"
    WITHOUT_INDICATORS_WEEKLY = "without_indicators_weekly"
    WITHOUT_INDICATORS_DAILY = "without_indicators_daily"
    MAIN_WEEKLY_10BPS = "main_weekly_10bps"
    MAIN_DAILY_10BPS = "main_daily_10bps"
    WITHOUT_INDICATORS_10BPS = "without_indicators_10bps"
    WITHOUT_INDICATORS_WEEKLY_10BPS = "without_indicators_weekly_10bps"
    WITHOUT_INDICATORS_DAILY_10BPS = "without_indicators_daily_10bps"


#: The series of the tables and the chart; the others only feed the schedule comparison.
SHOWN_SERIES = (
    PortfolioSeries.MAIN,
    PortfolioSeries.BROADER,
    PortfolioSeries.SHORTER_LOOKBACK,
    PortfolioSeries.WITHOUT_INDICATORS,
    PortfolioSeries.EQUAL_WEIGHT,
    PortfolioSeries.SPY,
    PortfolioSeries.MDY,
    PortfolioSeries.IJR,
    PortfolioSeries.MAIN_10BPS,
    PortfolioSeries.EQUAL_WEIGHT_10BPS,
)

#: The index fund a portfolio run is compared with. It must have followed the index since the
#: first selectable day; SPSM, which weights the S&P SmallCap 600, does so only since 2020.
MARKET_SERIES = {
    UniverseKey.SP500: PortfolioSeries.SPY,
    UniverseKey.SP_MIDCAP_400: PortfolioSeries.MDY,
    UniverseKey.SP_SMALLCAP_600: PortfolioSeries.IJR,
}


def series_of(universe: UniverseKey) -> list[PortfolioSeries]:
    """The simulations of a portfolio run on this universe, in their fixed order."""
    others = set(MARKET_SERIES.values()) - {MARKET_SERIES[universe]}
    return [series for series in PortfolioSeries if series not in others]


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

#: The first start of a portfolio backtest that leaves the rules a year of prices, per feed.
PORTFOLIO_EARLIEST_STARTS = {
    MarketDataFeed.SIP: date(2017, 2, 1),
    MarketDataFeed.IEX: date(2021, 8, 2),
}
PORTFOLIO_DEFAULT_FEED = MarketDataFeed.SIP
#: Less would run into the minimum trade with the positions of the broader variant.
PORTFOLIO_MIN_CAPITAL = 5_000.0
PORTFOLIO_MIN_STOCKS = 30
#: Slippage of the additional simulations with higher costs.
PORTFOLIO_HIGHER_SLIPPAGE_BPS = 10.0

#: The market comparison of a bot run; loaded with it, never traded by it.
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

#: The same for portfolio runs.
PORTFOLIO_RESULT_LIMITS = (
    ("Today's stock list is used for the whole period. This favours stocks that did well, and it "
    "flatters the ranking in particular. The comparison with equal weights of the same stocks is "
    "therefore fairer than the one with the index fund."),
    "Dividends are missing on all sides, and cash earns no interest.",
    ("The period can reject the rules, but it cannot prove them. It contains only a few "
    "independent market phases."),
)
