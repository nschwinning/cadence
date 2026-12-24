"""The portfolio rules as pure functions, without database, clock or broker.

Technical indicators decide what may be bought and what must be sold, and the past-year return
decides which stocks come first. :func:`read_market` measures every stock on the decision day;
:func:`decide` turns these readings and the current holdings into target weights.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from cadence.assets.category import AssetCategory
from cadence.assets.market_data import HistoryBar
from cadence.technical_indicators import constants as indicator_constants
from cadence.technical_indicators.compute import IndicatorSnapshot, compute_snapshot

#: MACD and RSI depend slightly on where the prices start, so the window is always the same.
WINDOW_TRADING_DAYS = 258
MIN_CLOSES = 220
#: The latest month is left out of the score, because short-term moves tend to reverse.
SKIPPED_TRADING_DAYS = 21
#: How far before a score day its close may lie, and how recent the latest close must be.
MAX_GAP_TRADING_DAYS = 5
MIN_POSITIONS = 5
RANK_LIMIT_FACTOR = 2


class RuleVariant(StrEnum):
    MAIN = "main"
    BROADER = "broader"
    SHORTER_LOOKBACK = "shorter_lookback"
    WITHOUT_INDICATORS = "without_indicators"


@dataclass(frozen=True)
class RuleParameters:
    lookback_days: int = 252
    position_percent: int = 10
    use_indicators: bool = True


VARIANTS: Mapping[RuleVariant, RuleParameters] = {
    RuleVariant.MAIN: RuleParameters(),
    RuleVariant.BROADER: RuleParameters(position_percent=20),
    RuleVariant.SHORTER_LOOKBACK: RuleParameters(lookback_days=126),
    RuleVariant.WITHOUT_INDICATORS: RuleParameters(use_indicators=False),
}


class ConditionKey(StrEnum):
    CLOSE_ABOVE_SMA200 = "close_above_sma200"
    SMA50_ABOVE_SMA200 = "sma50_above_sma200"
    SMA200_NOT_FALLING = "sma200_not_falling"
    MACD_HISTOGRAM_POSITIVE = "macd_histogram_positive"
    RSI_ABOVE_50 = "rsi_above_50"
    ABOVE_CLOSE_120_DAYS_AGO = "above_close_120_days_ago"


@dataclass(frozen=True)
class Condition:
    key: ConditionKey
    passed: bool
    value: float | None
    #: What the value is compared with.
    reference: float | None


@dataclass(frozen=True)
class StockReading:
    """One rankable stock on the decision day."""

    #: One entry per trading day of the window, the decision day last; ``None`` without a close.
    closes: tuple[float | None, ...]
    #: The first three belong to the long-term trend check, the others to the confirmation.
    conditions: tuple[Condition, ...]
    trend_passed: bool
    confirmation_passed: bool


@dataclass(frozen=True)
class RankedStock:
    ticker: str
    rank: int
    score: float
    reading: StockReading


class Action(StrEnum):
    BOUGHT = "bought"
    KEPT = "kept"
    SOLD = "sold"


@dataclass(frozen=True)
class StockDecision:
    ticker: str
    action: Action
    rank: int | None
    reason: str


@dataclass(frozen=True)
class PortfolioDecision:
    #: Target share per stock; the rest stays in cash.
    weights: dict[str, float]
    positions: int
    rank_limit: int
    ranking: tuple[RankedStock, ...]
    decisions: tuple[StockDecision, ...]


def _close_near(closes: Sequence[float | None], days_ago: int) -> float | None:
    """The close ``days_ago`` trading days before the last entry, or the last one shortly before."""
    last = len(closes) - 1 - days_ago
    for index in range(last, max(last - MAX_GAP_TRADING_DAYS, 0) - 1, -1):
        close = closes[index]
        if close is not None:
            return close
    return None


def _above(value: float | None, reference: float | None) -> bool:
    return value is not None and reference is not None and value > reference


def _conditions(snapshot: IndicatorSnapshot) -> tuple[Condition, ...]:
    slope = snapshot.sma200_slope
    slope_min = indicator_constants.SMA_SLOPE_MIN
    comparisons = (
        (ConditionKey.CLOSE_ABOVE_SMA200, snapshot.close, snapshot.sma_200),
        (ConditionKey.SMA50_ABOVE_SMA200, snapshot.sma_50, snapshot.sma_200),
        (ConditionKey.SMA200_NOT_FALLING, slope, slope_min),
        (
            ConditionKey.MACD_HISTOGRAM_POSITIVE,
            snapshot.macd_hist,
            indicator_constants.MACD_HIST_MIN,
        ),
        (ConditionKey.RSI_ABOVE_50, snapshot.rsi_14, indicator_constants.RSI_MOMENTUM_MIN),
        (
            ConditionKey.ABOVE_CLOSE_120_DAYS_AGO,
            snapshot.roc_120,
            indicator_constants.ROC_MOMENTUM_MIN,
        ),
    )
    return tuple(
        Condition(
            key=key,
            passed=(
                slope is not None and slope >= slope_min
                if key is ConditionKey.SMA200_NOT_FALLING
                else _above(value, reference)
            ),
            value=value,
            reference=reference,
        )
        for key, value, reference in comparisons
    )


def _read_stock(closes: Mapping[date, float], window: Sequence[date]) -> StockReading | None:
    """The reading of one stock, or ``None`` when its prices are not enough to rank it."""
    series = tuple(closes.get(day) for day in window)
    bars = [
        HistoryBar(date=day, close=close, volume=0.0)
        for day, close in zip(window, series, strict=True)
        if close is not None
    ]
    is_recent = any(close is not None for close in series[-MAX_GAP_TRADING_DAYS:])
    if len(bars) < MIN_CLOSES or not is_recent:
        return None
    snapshot = compute_snapshot(bars)
    if snapshot is None:
        return None
    return StockReading(
        closes=series,
        conditions=_conditions(snapshot),
        trend_passed=snapshot.gate.regime_pass,
        confirmation_passed=snapshot.gate.momentum_pass,
    )


def read_market(
    closes: Mapping[str, Mapping[date, float]],
    trading_days: Sequence[date],
    decision_day: date,
) -> dict[str, StockReading]:
    """Measure every stock with enough prices; nothing after ``decision_day`` is used.

    ``closes`` are split-adjusted daily closes and ``trading_days`` is in ascending order. The
    result does not depend on the variant, so all variants can share it.
    """
    end = bisect_right(trading_days, decision_day)
    window = trading_days[max(end - WINDOW_TRADING_DAYS, 0) : end]
    readings = {ticker: _read_stock(closes[ticker], window) for ticker in sorted(closes)}
    return {ticker: reading for ticker, reading in readings.items() if reading is not None}


def rank_stocks(
    readings: Mapping[str, StockReading], stocks: Collection[str], lookback_days: int
) -> tuple[RankedStock, ...]:
    """The stocks with a score, best first."""
    scores: dict[str, float] = {}
    for ticker in stocks:
        reading = readings.get(ticker)
        if reading is None:
            continue
        first = _close_near(reading.closes, lookback_days)
        last = _close_near(reading.closes, SKIPPED_TRADING_DAYS)
        if first is not None and last is not None:
            scores[ticker] = last / first - 1.0
    ordered = sorted(scores, key=lambda ticker: (-scores[ticker], ticker))
    return tuple(
        RankedStock(ticker=ticker, rank=rank, score=scores[ticker], reading=readings[ticker])
        for rank, ticker in enumerate(ordered, start=1)
    )


def _number(value: float | None) -> str:
    return "missing" if value is None else f"{value:.2f}"


def _failure(condition: Condition) -> str:
    """Why a condition of the long-term trend check failed."""
    if condition.key is ConditionKey.CLOSE_ABOVE_SMA200:
        return (
            f"close {_number(condition.value)} is not above SMA200 {_number(condition.reference)}"
        )
    if condition.key is ConditionKey.SMA50_ABOVE_SMA200:
        return (
            f"SMA50 {_number(condition.value)} is not above SMA200 {_number(condition.reference)}"
        )
    change = "missing" if condition.value is None else f"{condition.value:.2%}"
    return f"SMA200 is falling (change over 20 trading days: {change})"


def _sale_reason(stock: RankedStock, rank_limit: int, *, use_indicators: bool) -> str | None:
    """Why a held stock must be sold, or ``None`` when it may be kept."""
    failures: list[str] = []
    if use_indicators and not stock.reading.trend_passed:
        failures += [
            _failure(condition)
            for condition in stock.reading.conditions[:3]
            if not condition.passed
        ]
    if stock.rank > rank_limit:
        failures.append("rank is beyond the limit")
    if not failures:
        return None
    return f"{'; '.join(failures)}; rank {stock.rank}, limit {rank_limit}"


def decide(
    readings: Mapping[str, StockReading],
    parameters: RuleParameters,
    *,
    eligible: Mapping[str, AssetCategory],
    held: Collection[str],
    must_not_buy: Collection[str] = frozenset(),
) -> PortfolioDecision:
    """Choose the stocks to hold from the readings of one decision day."""
    stocks = {
        ticker for ticker, category in eligible.items() if category is AssetCategory.STOCK
    }
    ranking = rank_stocks(readings, stocks, parameters.lookback_days)
    # Whole-number arithmetic rounds halves up; ``round`` would round them to the even number.
    positions = max(MIN_POSITIONS, (len(ranking) * parameters.position_percent + 50) // 100)
    rank_limit = RANK_LIMIT_FACTOR * positions
    ranked_tickers = {stock.ticker for stock in ranking}

    sold: list[StockDecision] = []
    kept: list[StockDecision] = []
    for ticker in sorted(set(held) - ranked_tickers):
        if ticker in stocks:
            reason = "kept without a rank, because prices are missing"
            kept.append(StockDecision(ticker, Action.KEPT, None, reason))
        else:
            reason = "no longer an eligible stock"
            sold.append(StockDecision(ticker, Action.SOLD, None, reason))

    for stock in ranking:
        if stock.ticker not in held:
            continue
        sale_reason = _sale_reason(
            stock, rank_limit, use_indicators=parameters.use_indicators
        )
        if sale_reason is None and len(kept) >= positions:
            sale_reason = (
                f"better-ranked stocks fill all {positions} positions; "
                f"rank {stock.rank}, limit {rank_limit}"
            )
        if sale_reason is None:
            reason = f"still qualifies; rank {stock.rank}, limit {rank_limit}"
            kept.append(StockDecision(stock.ticker, Action.KEPT, stock.rank, reason))
        else:
            sold.append(StockDecision(stock.ticker, Action.SOLD, stock.rank, sale_reason))

    checks = "both indicator checks passed" if parameters.use_indicators else "indicators not used"
    candidates = [
        stock
        for stock in ranking[:rank_limit]
        if stock.ticker not in held
        and stock.ticker not in must_not_buy
        and (
            not parameters.use_indicators
            or (stock.reading.trend_passed and stock.reading.confirmation_passed)
        )
    ]
    bought = [
        StockDecision(
            stock.ticker,
            Action.BOUGHT,
            stock.rank,
            f"{checks}; rank {stock.rank}, limit {rank_limit}",
        )
        for stock in candidates[: max(positions - len(kept), 0)]
    ]

    chosen = [*kept, *bought]
    # Stocks without prices are always kept, so an outage can leave more of them than positions.
    weight = 1.0 / max(positions, len(chosen))
    return PortfolioDecision(
        weights={decision.ticker: weight for decision in chosen},
        positions=positions,
        rank_limit=rank_limit,
        ranking=ranking,
        decisions=(*sold, *chosen),
    )
