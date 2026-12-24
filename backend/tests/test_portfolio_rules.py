"""The portfolio rules: ranking, indicator checks, selling, buying and weights."""

from __future__ import annotations

import random
from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import date

import pytest

from cadence.assets.category import AssetCategory
from cadence.backtests.calendar import trading_days
from cadence.portfolio_rules.rules import (
    VARIANTS,
    WINDOW_TRADING_DAYS,
    Action,
    Condition,
    ConditionKey,
    PortfolioDecision,
    RuleParameters,
    RuleVariant,
    StockReading,
    decide,
    read_market,
)
from cadence.technical_indicators import constants as indicator_constants

DAYS = trading_days(date(2023, 1, 3), date(2025, 6, 30))
DECISION_DAY = date(2024, 12, 31)
WINDOW = [day for day in DAYS if day <= DECISION_DAY][-WINDOW_TRADING_DAYS:]
MAIN = VARIANTS[RuleVariant.MAIN]


def _closes(values: Sequence[float]) -> dict[date, float]:
    """The values as the latest closes up to the decision day."""
    return dict(zip(WINDOW[-len(values) :], values, strict=True))


def _growing(daily: float = 0.001, days: int = WINDOW_TRADING_DAYS) -> list[float]:
    return [100.0 * (1 + daily) ** index for index in range(days)]


def _decide(
    closes: dict[str, dict[date, float]],
    held: Collection[str] = (),
    parameters: RuleParameters = MAIN,
    eligible: dict[str, AssetCategory] | None = None,
) -> PortfolioDecision:
    return decide(
        read_market(closes, DAYS, DECISION_DAY),
        parameters,
        eligible=(
            dict.fromkeys(closes, AssetCategory.STOCK) if eligible is None else eligible
        ),
        held=held,
    )


def _reading(score: float, *, trend: bool = True, confirmation: bool = True) -> StockReading:
    """A stock with this score; a failed trend means a close of 95 below an SMA200 of 98."""
    close = Condition(ConditionKey.CLOSE_ABOVE_SMA200, trend, 105.0 if trend else 95.0, 98.0)
    others = tuple(
        Condition(key, passed, 1.0, 0.0)
        for key, passed in (
            (ConditionKey.SMA50_ABOVE_SMA200, True),
            (ConditionKey.SMA200_NOT_FALLING, True),
            (ConditionKey.MACD_HISTOGRAM_POSITIVE, confirmation),
            (ConditionKey.RSI_ABOVE_50, confirmation),
            (ConditionKey.ABOVE_CLOSE_120_DAYS_AGO, True),
        )
    )
    return StockReading(
        closes=(*[100.0] * 230, *[100.0 * (1 + score)] * 28),
        conditions=(close, *others),
        trend_passed=trend,
        confirmation_passed=confirmation,
    )


def _market(count: int) -> dict[str, StockReading]:
    """``count`` stocks that pass both checks; ``S001`` is at rank 1."""
    return {f"S{rank:03d}": _reading(1.0 - rank / 1000) for rank in range(1, count + 1)}


def _decide_readings(
    readings: dict[str, StockReading],
    held: Collection[str] = (),
    must_not_buy: Collection[str] = (),
    parameters: RuleParameters = MAIN,
) -> PortfolioDecision:
    return decide(
        readings,
        parameters,
        eligible=dict.fromkeys(readings, AssetCategory.STOCK),
        held=held,
        must_not_buy=must_not_buy,
    )


def _actions(decision: PortfolioDecision) -> dict[str, Action]:
    return {item.ticker: item.action for item in decision.decisions}


def _reason(decision: PortfolioDecision, ticker: str) -> str:
    return next(item.reason for item in decision.decisions if item.ticker == ticker)


# --- Rankable stocks and score ---------------------------------------------


def test_recently_listed_stock_is_not_ranked() -> None:
    decision = _decide({"NEW": _closes(_growing(days=200)), "OLD": _closes(_growing())})

    assert [stock.ticker for stock in decision.ranking] == ["OLD"]
    assert set(decision.weights) == {"OLD"}


def test_crypto_is_not_ranked() -> None:
    closes = {"BTC": _closes(_growing(0.002)), "OLD": _closes(_growing())}

    decision = _decide(
        closes, eligible={"BTC": AssetCategory.CRYPTO, "OLD": AssetCategory.STOCK}
    )

    assert [stock.ticker for stock in decision.ranking] == ["OLD"]


def test_score_leaves_out_the_latest_month() -> None:
    values = [100.0] * (WINDOW_TRADING_DAYS - 21) + [100 + 100 * step / 21 for step in range(1, 22)]

    decision = _decide({"LATE": _closes(values)})

    assert decision.ranking[0].score == 0.0


def test_score_runs_from_252_to_21_trading_days_before_the_decision() -> None:
    closes = _closes([100.0] * WINDOW_TRADING_DAYS)
    closes[WINDOW[-1 - 252]] = 80.0
    closes[WINDOW[-1 - 21]] = 120.0

    decision = _decide({"AAA": closes})

    assert decision.ranking[0].score == pytest.approx(0.5)


@pytest.mark.parametrize(("gap", "ranked"), [(5, True), (6, False)])
@pytest.mark.parametrize("days_ago", [21, 252 - 6])
def test_score_day_may_use_a_close_at_most_five_trading_days_before(
    days_ago: int, gap: int, ranked: bool
) -> None:
    closes = _closes(_growing())
    # The look-back is shortened so that the window has room for a six-day gap.
    parameters = replace(MAIN, lookback_days=252 - 6)
    for offset in range(gap):
        del closes[WINDOW[-1 - days_ago - offset]]

    decision = _decide({"GAP": closes}, parameters=parameters)

    assert bool(decision.ranking) is ranked


def test_equal_scores_are_ordered_by_ticker() -> None:
    decision = _decide({"BBB": _closes(_growing()), "AAA": _closes(_growing())})

    assert [(stock.ticker, stock.rank) for stock in decision.ranking] == [("AAA", 1), ("BBB", 2)]


# --- Number of positions ----------------------------------------------------


@pytest.mark.parametrize(
    ("ranked", "variant", "positions", "rank_limit"),
    [
        (130, RuleVariant.MAIN, 13, 26),
        (30, RuleVariant.MAIN, 5, 10),
        (125, RuleVariant.MAIN, 13, 26),
        (65, RuleVariant.MAIN, 7, 14),
        (124, RuleVariant.MAIN, 12, 24),
        (130, RuleVariant.BROADER, 26, 52),
    ],
)
def test_number_of_positions(
    ranked: int, variant: RuleVariant, positions: int, rank_limit: int
) -> None:
    decision = _decide_readings(_market(ranked), parameters=VARIANTS[variant])

    assert (decision.positions, decision.rank_limit) == (positions, rank_limit)
    assert len(decision.weights) == positions


# --- Indicator checks -------------------------------------------------------


def _conditions(closes: list[float]) -> tuple[StockReading, dict[ConditionKey, bool]]:
    reading = read_market({"AAA": _closes(closes)}, DAYS, DECISION_DAY)["AAA"]
    return reading, {condition.key: condition.passed for condition in reading.conditions}


def test_steady_rise_passes_both_checks() -> None:
    # Accelerating, because the MACD histogram of a constant growth rate fades towards zero.
    reading, passed = _conditions([100 + 0.002 * index**2 for index in range(258)])

    assert reading.trend_passed and reading.confirmation_passed
    assert all(passed.values())


def test_price_above_a_falling_average_fails_the_trend_check() -> None:
    values = [200.0] * 58 + [100.0] * 150 + [150.0] * 50

    reading, passed = _conditions(values)

    assert passed[ConditionKey.CLOSE_ABOVE_SMA200]
    assert passed[ConditionKey.SMA50_ABOVE_SMA200]
    assert not passed[ConditionKey.SMA200_NOT_FALLING]
    assert not reading.trend_passed


def test_weak_rsi_fails_the_confirmation() -> None:
    rise = [100 + 0.5 * index for index in range(228)]
    fall = [rise[-1] - 1.0 * step for step in range(1, 21)]
    recovery = [fall[-1] + 0.4 * step for step in range(1, 11)]

    reading, passed = _conditions(rise + fall + recovery)

    assert passed[ConditionKey.MACD_HISTOGRAM_POSITIVE]
    assert passed[ConditionKey.ABOVE_CLOSE_120_DAYS_AGO]
    assert not passed[ConditionKey.RSI_ABOVE_50]
    assert not reading.confirmation_passed


def test_conditions_agree_with_the_trend_gate_of_ai_portfolios() -> None:
    generator = random.Random(7)
    outcomes = set()
    for _ in range(60):
        value, values = 100.0, []
        for _ in range(WINDOW_TRADING_DAYS):
            value *= 1 + generator.gauss(0.0005, 0.02)
            values.append(value)
        reading, passed = _conditions(values)
        results = list(passed.values())
        assert reading.trend_passed == all(results[:3])
        assert reading.confirmation_passed == all(results[3:])
        outcomes.add((reading.trend_passed, reading.confirmation_passed))
    assert len(outcomes) == 4


def test_indicator_periods_and_thresholds_are_unchanged() -> None:
    """The rules and their published backtest depend on these values of the shared trend gate."""
    c = indicator_constants
    assert (c.SMA_SHORT, c.SMA_LONG, c.SLOPE_WINDOW) == (50, 200, 20)
    assert (c.MACD_FAST, c.MACD_SLOW, c.MACD_SIGNAL) == (12, 26, 9)
    assert (c.RSI_PERIOD, c.ROC_PERIOD) == (14, 120)
    assert (c.SMA_SLOPE_MIN, c.MACD_HIST_MIN, c.ROC_MOMENTUM_MIN) == (0.0, 0.0, 0.0)
    assert c.RSI_MOMENTUM_MIN == 50.0


# --- Selling and keeping ----------------------------------------------------


def test_held_stock_below_its_long_term_average_is_sold_with_the_reason() -> None:
    readings = _market(130)
    readings["S003"] = _reading(1.0 - 3 / 1000, trend=False)

    decision = _decide_readings(readings, held=["S003"])

    assert _actions(decision)["S003"] is Action.SOLD
    assert _reason(decision, "S003") == (
        "close 95.00 is not above SMA200 98.00; rank 3, limit 26"
    )


@pytest.mark.parametrize(("ticker", "action"), [("S026", Action.KEPT), ("S027", Action.SOLD)])
def test_held_stock_is_sold_once_it_ranks_beyond_the_limit(ticker: str, action: Action) -> None:
    decision = _decide_readings(_market(130), held=[ticker])

    assert _actions(decision)[ticker] is action


def test_held_stock_without_buying_confirmation_is_kept() -> None:
    readings = _market(130)
    readings["S020"] = _reading(1.0 - 20 / 1000, confirmation=False)

    decision = _decide_readings(readings, held=["S020"])

    assert _actions(decision)["S020"] is Action.KEPT


def test_best_ranked_are_kept_when_more_qualify_than_there_are_positions() -> None:
    held = [f"S{rank:03d}" for rank in range(1, 8)]

    decision = _decide_readings(_market(30), held=held)

    assert set(decision.weights) == set(held[:5])
    assert _actions(decision)["S006"] is Action.SOLD


# --- Buying -----------------------------------------------------------------


def test_stock_without_confirmation_is_passed_over_for_the_next_rank() -> None:
    readings = _market(30)
    readings["S001"] = _reading(1.0 - 1 / 1000, confirmation=False)
    held = ["S003", "S004", "S005", "S006"]

    decision = _decide_readings(readings, held=held)

    assert _actions(decision) == {
        "S002": Action.BOUGHT,
        **dict.fromkeys(held, Action.KEPT),
    }


def test_stock_beyond_the_rank_limit_is_not_bought() -> None:
    readings = {
        ticker: _reading(1.0 - rank / 1000, trend=rank == 40)
        for rank, ticker in enumerate(_market(130), start=1)
    }

    decision = _decide_readings(readings)

    assert decision.ranking[39].reading.trend_passed
    assert decision.weights == {}


def test_blocked_stock_is_not_bought_and_keeps_its_rank() -> None:
    decision = _decide_readings(_market(30), must_not_buy=["S001"])

    assert set(decision.weights) == {"S002", "S003", "S004", "S005", "S006"}
    assert decision.ranking[0].ticker == "S001"
    assert next(item.rank for item in decision.decisions if item.ticker == "S002") == 2


def test_blocked_stock_that_is_held_may_be_kept() -> None:
    decision = _decide_readings(_market(30), held=["S001"], must_not_buy=["S001"])

    assert _actions(decision)["S001"] is Action.KEPT


def test_without_indicators_only_the_ranking_decides() -> None:
    readings = {ticker: _reading(0.5, trend=False, confirmation=False) for ticker in _market(30)}

    decision = _decide_readings(
        readings, held=["S001"], parameters=VARIANTS[RuleVariant.WITHOUT_INDICATORS]
    )

    assert set(decision.weights) == {"S001", "S002", "S003", "S004", "S005"}


# --- Missing prices, weights and cash ---------------------------------------


def test_held_stock_with_a_price_gap_is_kept_without_a_rank() -> None:
    gap = _closes(_growing(0.003))
    for day in WINDOW[-6:]:
        del gap[day]
    closes = {"GAP": gap} | {
        f"S{index}": _closes([100 + 0.002 * day**2 for day in range(258)]) for index in range(6)
    }

    decision = _decide(closes, held=["GAP"])

    assert decision.decisions[0].ticker == "GAP"
    assert decision.decisions[0].action is Action.KEPT
    assert decision.decisions[0].rank is None
    assert "without a rank" in decision.decisions[0].reason
    assert len(decision.weights) == 5


def test_held_stock_that_is_no_longer_eligible_is_sold() -> None:
    readings = _market(30)

    decision = decide(
        readings,
        MAIN,
        eligible={ticker: AssetCategory.STOCK for ticker in readings if ticker != "S001"},
        held=["S001"],
    )

    assert _actions(decision)["S001"] is Action.SOLD


def test_unfilled_positions_stay_in_cash() -> None:
    readings = {
        ticker: _reading(1.0 - rank / 1000, trend=rank <= 6)
        for rank, ticker in enumerate(_market(130), start=1)
    }

    decision = _decide_readings(readings)

    assert decision.weights == {
        f"S{rank:03d}": pytest.approx(1 / 13) for rank in range(1, 7)
    }


def test_nothing_passes_leaves_everything_in_cash() -> None:
    readings = {ticker: _reading(0.1, trend=False) for ticker in _market(130)}

    assert _decide_readings(readings).weights == {}


def test_weights_never_exceed_the_portfolio_when_all_prices_are_missing() -> None:
    held = [f"S{rank:03d}" for rank in range(1, 14)]

    decision = decide(
        {}, MAIN, eligible=dict.fromkeys(held, AssetCategory.STOCK), held=held
    )

    assert set(decision.weights) == set(held)
    assert sum(decision.weights.values()) == pytest.approx(1.0)


# --- No look-ahead, repeatable ----------------------------------------------


def _random_market(seed: int) -> dict[str, dict[date, float]]:
    generator = random.Random(seed)
    closes: dict[str, dict[date, float]] = {}
    for index in range(40):
        value, drift = 100.0, generator.gauss(0.0006, 0.0008)
        series: dict[date, float] = {}
        for day in DAYS:
            value *= 1 + generator.gauss(drift, 0.015)
            series[day] = value
        closes[f"S{index:03d}"] = series
    return closes


HELD = ("S001", "S007", "S020", "S033")


@pytest.mark.parametrize("variant", list(RuleVariant))
def test_closes_outside_the_window_change_nothing(variant: RuleVariant) -> None:
    closes = _random_market(1)
    changed = {
        ticker: {
            day: value if day in WINDOW else value * (1 + index)
            for index, (day, value) in enumerate(series.items())
        }
        for ticker, series in closes.items()
    }
    parameters = VARIANTS[variant]

    decision = _decide(closes, HELD, parameters)

    assert decision.weights
    assert _decide(changed, HELD, parameters) == decision


def test_order_of_the_input_changes_nothing() -> None:
    closes = _random_market(2)
    reordered = dict(reversed(closes.items()))

    first = _decide(closes, HELD)
    second = _decide(reordered, tuple(reversed(HELD)))

    assert second == first
    assert list(second.weights) == list(first.weights)
