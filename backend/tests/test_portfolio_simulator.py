"""The portfolio simulation, with hand-calculated results."""

from __future__ import annotations

import gc
import weakref
from collections.abc import Collection, Mapping
from datetime import date, datetime

import pytest
from tests.portfolio_backtest_fixtures import simulate_alone, simulate_rules

from cadence.ai_portfolio.agent import AITargetAllocation
from cadence.ai_portfolio.executor import AIPortfolioExecutor, ChurnControl
from cadence.backtests.calendar import MARKET_TIMEZONE, trading_days
from cadence.backtests.metrics import Costs
from cadence.backtests.portfolio_simulator import (
    DailyPrices,
    OrderPlan,
    PortfolioSimulation,
    PortfolioSimulator,
    Readings,
    Targets,
    TradingLimits,
    equal_weights,
    plan_orders,
    rebalance_days,
    simulate_together,
)
from cadence.broker import stub
from cadence.broker.models import OrderSide
from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.paper_trading.constants import RebalanceCadence
from cadence.portfolio_rules.rules import (
    VARIANTS,
    Action,
    RuleVariant,
    StockReading,
)

FREE = Costs(fee_bps=0, slippage_bps=0)
NO_LIMITS = TradingLimits(cash_reserve=0.0)
LIVE_LIMITS = TradingLimits(cash_reserve=0.015, drift_band=0.02, min_trade_usd=100.0)

#: 31 January, a decision day, is followed by the first trading day of the period.
FIRST_DAY, LAST_DAY = date(2025, 2, 3), date(2025, 3, 31)
DECISION_1, FILL_1 = date(2025, 1, 31), date(2025, 2, 3)
DECISION_2, FILL_2 = date(2025, 2, 28), date(2025, 3, 3)
MONTHLY = RebalanceCadence.MONTHLY
PRICE_DAYS = trading_days(date(2025, 1, 2), LAST_DAY)


def _prices(**series: float | Mapping[date, float]) -> DailyPrices:
    """A constant price per stock, or its price from each given day on. Opens equal closes."""
    daily: dict[str, dict[date, float]] = {}
    for ticker, value in series.items():
        steps = value if isinstance(value, Mapping) else {PRICE_DAYS[0]: value}
        daily[ticker] = {
            day: steps[max(step for step in steps if step <= day)] for day in PRICE_DAYS
        }
    return DailyPrices(opens=daily, closes={ticker: dict(days) for ticker, days in daily.items()})


def _simulate(
    prices: DailyPrices,
    weights: Mapping[date, Mapping[str, float]],
    *,
    capital: float = 1_000.0,
    costs: Costs = FREE,
    limits: TradingLimits = NO_LIMITS,
) -> PortfolioSimulation:
    def choose(day: date, readings: Readings, held: Collection[str]) -> Targets:
        return Targets(
            weights=weights[day], reasons={ticker: "because" for ticker in prices.closes}
        )

    return simulate_alone(
        prices, FIRST_DAY, LAST_DAY, choose, capital=capital, costs=costs, limits=limits
    )


def _both(weights: Mapping[str, float]) -> dict[date, Mapping[str, float]]:
    return {DECISION_1: weights, DECISION_2: weights}


def _trades(result: PortfolioSimulation) -> list[tuple[date, str, str, float]]:
    return [(order.day, order.side.value, order.ticker, order.quantity) for order in result.orders]


# --- Days -------------------------------------------------------------------


def test_decides_before_the_period_and_at_every_month_end() -> None:
    # 29 March 2024 is Good Friday; the period starts and ends within a month.
    assert rebalance_days(date(2024, 2, 14), date(2024, 5, 31), MONTHLY) == [
        (date(2024, 2, 13), date(2024, 2, 14)),
        (date(2024, 2, 29), date(2024, 3, 1)),
        (date(2024, 3, 28), date(2024, 4, 1)),
        (date(2024, 4, 30), date(2024, 5, 1)),
    ]


def test_friday_the_29th_fills_on_monday_the_1st() -> None:
    assert (date(2021, 1, 29), date(2021, 2, 1)) in rebalance_days(
        date(2021, 1, 4), date(2021, 3, 1), MONTHLY
    )


def test_weekly_decisions_follow_the_last_close_of_each_week() -> None:
    # The period starts on a Wednesday; 29 March 2024 is Good Friday.
    assert rebalance_days(date(2024, 3, 20), date(2024, 4, 9), RebalanceCadence.WEEKLY) == [
        (date(2024, 3, 19), date(2024, 3, 20)),
        (date(2024, 3, 22), date(2024, 3, 25)),
        (date(2024, 3, 28), date(2024, 4, 1)),
        (date(2024, 4, 5), date(2024, 4, 8)),
    ]


def test_a_week_across_the_turn_of_the_year_has_one_decision() -> None:
    # Monday 30 December 2024 to Friday 3 January 2025; 1 January is a holiday.
    assert rebalance_days(date(2024, 12, 30), date(2025, 1, 7), RebalanceCadence.WEEKLY) == [
        (date(2024, 12, 27), date(2024, 12, 30)),
        (date(2025, 1, 3), date(2025, 1, 6)),
    ]


def test_daily_decisions_follow_every_close_but_the_last() -> None:
    assert rebalance_days(date(2024, 3, 27), date(2024, 4, 2), RebalanceCadence.DAILY) == [
        (date(2024, 3, 26), date(2024, 3, 27)),
        (date(2024, 3, 27), date(2024, 3, 28)),
        (date(2024, 3, 28), date(2024, 4, 1)),
        (date(2024, 4, 1), date(2024, 4, 2)),
    ]


def test_simulations_share_the_readings_of_a_day_and_drop_them_afterwards() -> None:
    class DayReadings(dict[str, StockReading]):
        """A dict that a weak reference can watch."""

    prices = _prices(AAA=100.0)
    received: list[tuple[str, date, int]] = []
    created: list[weakref.ref[DayReadings]] = []
    read_days: list[date] = []

    def read(day: date) -> Readings:
        gc.collect()
        assert [item for item in created if item() is not None] == []
        readings = DayReadings()
        read_days.append(day)
        created.append(weakref.ref(readings))
        return readings

    def simulator(cadence: RebalanceCadence) -> PortfolioSimulator:
        def choose(day: date, readings: Readings, held: Collection[str]) -> Targets:
            received.append((cadence.value, day, id(readings)))
            return Targets(weights={"AAA": 1.0}, reasons={"AAA": "because"})

        return PortfolioSimulator(
            prices,
            FIRST_DAY,
            cadence=cadence,
            capital=1_000.0,
            costs=FREE,
            limits=NO_LIMITS,
            choose=choose,
        )

    simulate_together(
        [simulator(cadence) for cadence in RebalanceCadence], FIRST_DAY, LAST_DAY, read
    )

    every_day = [DECISION_1, *trading_days(FIRST_DAY, LAST_DAY)[:-1]]
    assert read_days == every_day
    # 28 February 2025 is a Friday and the end of a month: all three decide on the same readings.
    shared = [(cadence, seen) for cadence, day, seen in received if day == DECISION_2]
    assert {cadence for cadence, _ in shared} == {"daily", "weekly", "monthly"}
    assert len({seen for _, seen in shared}) == 1


# --- Orders and values ------------------------------------------------------


def test_orders_fill_at_the_open_after_the_decision() -> None:
    prices = _prices(AAA=100.0)
    prices = DailyPrices(
        opens={"AAA": {**prices.opens["AAA"], FILL_1: 125.0}}, closes=prices.closes
    )

    result = _simulate(prices, {DECISION_1: {"AAA": 0.5}, DECISION_2: {"AAA": 0.4}})

    assert _trades(result)[0] == (FILL_1, "buy", "AAA", 4.0)
    assert result.orders[0].price == 125.0
    # 4 shares bought at 125, closing at 100, and 500 in cash.
    assert result.daily_values[0] == (FILL_1, 900.0)


def test_sales_pay_for_the_purchases_of_the_same_day() -> None:
    result = _simulate(
        _prices(AAA=50.0, ZZZ=20.0), {DECISION_1: {"ZZZ": 1.0}, DECISION_2: {"AAA": 1.0}}
    )

    assert _trades(result) == [
        (FILL_1, "buy", "ZZZ", 50.0),
        (FILL_2, "sell", "ZZZ", 50.0),
        (FILL_2, "buy", "AAA", 20.0),
    ]
    assert result.traded_value == 3_000.0


def test_a_position_is_adjusted_to_its_target() -> None:
    prices = _prices(AAA={PRICE_DAYS[0]: 10.0, date(2025, 2, 10): 20.0}, BBB=10.0)

    result = _simulate(prices, _both({"AAA": 0.5, "BBB": 0.5}))

    # Worth 1,000 + 500 before the second decision, so 750 each.
    assert _trades(result)[2:] == [
        (FILL_2, "sell", "AAA", 12.5),
        (FILL_2, "buy", "BBB", 25.0),
    ]
    assert result.daily_values[-1] == (LAST_DAY, 1_500.0)


def test_purchase_and_sale_pay_slippage_and_fee() -> None:
    costs = Costs(fee_bps=10, slippage_bps=3)

    result = _simulate(
        _prices(AAA=100.0), {DECISION_1: {"AAA": 0.5}, DECISION_2: {}}, costs=costs
    )

    purchase, sale = result.orders
    assert (purchase.price, sale.price) == (pytest.approx(100.03), pytest.approx(99.97))
    # 5 shares: slippage 0.03 each and a fee of 0.1% of the charged price.
    assert purchase.cost == pytest.approx(0.15 + 0.50015)
    assert sale.cost == pytest.approx(0.15 + 0.49985)
    assert result.total_cost == pytest.approx(1.30)
    assert result.daily_values[-1][1] == pytest.approx(1_000 - 1.30)


def test_high_costs_never_overdraw_the_cash() -> None:
    result = _simulate(
        _prices(AAA=100.0),
        _both({"AAA": 1.0}),
        costs=Costs(fee_bps=100, slippage_bps=100),
    )

    assert result.average_cash_share >= 0
    assert result.orders[0].quantity == pytest.approx(10 / (1.01 * 1.01), abs=1e-5)


def test_cash_reserve_is_not_invested() -> None:
    result = _simulate(
        _prices(AAA=100.0),
        _both({"AAA": 1.0}),
        capital=10_000.0,
        limits=LIVE_LIMITS,
    )

    assert _trades(result) == [(FILL_1, "buy", "AAA", 98.5)]
    assert result.average_cash_share == pytest.approx(0.015)
    assert result.average_positions == 1.0


def test_nothing_chosen_leaves_everything_in_cash() -> None:
    result = _simulate(_prices(AAA=100.0), {DECISION_1: {}, DECISION_2: {}})

    assert result.orders == []
    assert result.daily_values[-1] == (LAST_DAY, 1_000.0)
    assert (result.average_positions, result.average_cash_share) == (0.0, 1.0)


def test_held_stock_that_loses_40_percent_waits_for_the_next_decision() -> None:
    prices = _prices(AAA={PRICE_DAYS[0]: 100.0, date(2025, 2, 10): 60.0})

    result = _simulate(prices, {DECISION_1: {"AAA": 1.0}, DECISION_2: {}})

    assert _trades(result) == [(FILL_1, "buy", "AAA", 10.0), (FILL_2, "sell", "AAA", 10.0)]
    assert result.daily_values[-1] == (LAST_DAY, 600.0)


# --- Days without a bar -----------------------------------------------------


def _without(prices: DailyPrices, ticker: str, *days: date) -> DailyPrices:
    def cut(series: Mapping[str, Mapping[date, float]]) -> dict[str, dict[date, float]]:
        return {
            name: {
                day: price
                for day, price in values.items()
                if name != ticker or day not in days
            }
            for name, values in series.items()
        }

    return DailyPrices(opens=cut(prices.opens), closes=cut(prices.closes))


def test_order_without_a_bar_is_skipped_and_recorded() -> None:
    prices = _without(_prices(AAA=100.0, BBB=100.0), "AAA", FILL_1)

    result = _simulate(prices, _both({"AAA": 0.5, "BBB": 0.5}))

    skipped = result.orders[1]
    assert (skipped.ticker, skipped.quantity, skipped.price, skipped.cost) == ("AAA", 5.0, None, 0)
    assert skipped.reason == "skipped, no price that day (because)"
    # The money stays in cash and the stock is bought at the next decision.
    assert result.daily_values[0] == (FILL_1, 1_000.0)
    assert _trades(result)[2] == (FILL_2, "buy", "AAA", 5.0)


def test_skipped_sale_does_not_fund_purchases() -> None:
    prices = _without(_prices(AAA=100.0, BBB=100.0), "AAA", FILL_2)

    result = _simulate(prices, {DECISION_1: {"AAA": 0.8}, DECISION_2: {"BBB": 1.0}})

    assert _trades(result)[1:] == [(FILL_2, "buy", "BBB", 2.0), (FILL_2, "sell", "AAA", 8.0)]
    assert result.orders[2].price is None


def test_held_stock_keeps_its_last_close_during_a_price_gap() -> None:
    gap = [day for day in PRICE_DAYS if date(2025, 2, 20) <= day <= date(2025, 3, 10)]
    prices = _without(
        _prices(AAA={PRICE_DAYS[0]: 100.0, date(2025, 2, 10): 120.0}), "AAA", *gap
    )

    result = _simulate(prices, _both({"AAA": 0.5}))

    assert dict(result.daily_values)[gap[0]] == 1_100.0
    assert dict(result.daily_values)[gap[-1]] == 1_100.0


# --- Live limits ------------------------------------------------------------


def _plan(
    weights: dict[str, float], holdings: dict[str, float], cash: float, **prices: float
) -> OrderPlan:
    return plan_orders(
        weights,
        holdings,
        cash,
        prices,
        tradable=prices.keys(),
        limits=LIVE_LIMITS,
        costs=FREE,
    )


def test_small_drift_is_not_traded() -> None:
    # 8.5% of the invested value against a target of 7.7%.
    quantity = 10_000 * 0.985 * 0.085 / 100

    plan = _plan({"AAA": 0.077}, {"AAA": quantity}, 10_000 - quantity * 100, AAA=100.0)

    assert plan == OrderPlan(sales=[], purchases=[], skipped=[])


def test_drift_beyond_the_band_is_traded() -> None:
    quantity = 10_000 * 0.985 * 0.10 / 100

    plan = _plan({"AAA": 0.077}, {"AAA": quantity}, 10_000 - quantity * 100, AAA=100.0)

    assert [order.ticker for order in plan.sales] == ["AAA"]
    assert plan.sales[0].value == pytest.approx(9_850 * 0.023, abs=0.01)


def test_minimum_trade_holds_a_small_purchase_but_never_an_exit() -> None:
    plan = _plan({"NEW": 0.009}, {"OLD": 0.5}, 9_950.0, NEW=100.0, OLD=100.0)

    assert plan.purchases == []
    assert [(order.ticker, order.quantity) for order in plan.sales] == [("OLD", 0.5)]


# --- Parity with live portfolios --------------------------------------------

#: Ticker, side and quantity of one order.
Order = tuple[str, str, float]


class _FractionalBroker(StubBroker):
    def held(self) -> dict[str, float]:
        return {position.symbol: position.quantity for position in self.get_positions()}


def _live_orders(broker: _FractionalBroker, weights: dict[str, float]) -> list[Order]:
    account = broker.get_account_info()
    executor = AIPortfolioExecutor(broker, allocated_capital=account.portfolio_value)
    tickers = {*weights, *broker.held()}
    results = executor.execute_rebalance(
        targets=[
            AITargetAllocation(
                ticker=ticker,
                company_name=ticker,
                allocation_pct=weight,
                investment_thesis="",
                confidence=1.0,
            )
            for ticker, weight in weights.items()
        ],
        current_positions={position.symbol: position for position in broker.get_positions()},
        unallocated_cash=account.cash_balance,
        fractionable=dict.fromkeys(tickers, True),
        cash_fraction=1 - sum(weights.values()),
        churn=ChurnControl(
            min_trade_usd=LIVE_LIMITS.min_trade_usd,
            drift_band=LIVE_LIMITS.drift_band,
            min_holding_days=0,
            now=datetime(2025, 2, 3, 10, tzinfo=MARKET_TIMEZONE),
        ),
    )
    assert all(result.executed for result in results)
    return [
        ("buy" if result.side == "long" else "sell", result.ticker, float(result.shares))
        for result in results
    ]


def test_same_orders_as_a_live_portfolio(monkeypatch: pytest.MonkeyPatch) -> None:
    prices = {"AAA": 100.0, "BBB": 37.0, "CCC": 412.5, "DDD": 18.25, "EEE": 75.0, "FFF": 260.0}
    monkeypatch.setattr(stub, "_deterministic_price", lambda symbol: prices[symbol])
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", LIVE_LIMITS.cash_reserve)
    broker = _FractionalBroker(initial_cash=10_000.0)

    def compare(weights: dict[str, float]) -> list[Order]:
        cash = broker.get_account_info().cash_balance
        plan = plan_orders(
            weights,
            broker.held(),
            cash,
            prices,
            tradable=prices.keys(),
            limits=LIVE_LIMITS,
            costs=FREE,
        )
        planned = [
            (order.side.value, order.ticker, order.quantity)
            for order in [*plan.sales, *plan.purchases]
        ]
        live = _live_orders(broker, weights)
        assert [order[:2] for order in planned] == [order[:2] for order in live]
        assert [order[2] for order in planned] == pytest.approx([order[2] for order in live])
        return planned

    opening = compare(dict.fromkeys(("AAA", "BBB", "CCC", "DDD"), 0.2))
    prices |= {"AAA": 150.0, "BBB": 38.0, "DDD": 12.0}
    adjustment = compare(dict.fromkeys(("AAA", "BBB", "CCC", "DDD"), 0.2))
    exit_and_entry = compare(dict.fromkeys(("AAA", "BBB", "DDD", "EEE"), 0.2))
    held = ("AAA", "BBB", "DDD", "EEE")
    compare(dict.fromkeys(held, 0.245))
    # Every trim is within the drift band, so the new stock gets only the money left in cash.
    entry_without_sales = compare(dict.fromkeys(held, 0.235) | {"FFF": 0.06})

    assert [order[0] for order in opening] == ["buy"] * 4
    assert [order[:2] for order in adjustment] == [("sell", "AAA"), ("buy", "DDD")]
    assert ("sell", "CCC") in [order[:2] for order in exit_and_entry]
    assert ("buy", "EEE") in [order[:2] for order in exit_and_entry]
    assert [order[:2] for order in entry_without_sales] == [("buy", "FFF")]
    assert entry_without_sales[0][2] * prices["FFF"] < 0.03 * 10_000


# --- Rules and comparisons --------------------------------------------------

HISTORY = trading_days(date(2021, 6, 1), date(2023, 6, 30))
RULES_FIRST, RULES_LAST = date(2023, 1, 3), date(2023, 6, 30)


def _curve(growth: float, first: date = HISTORY[0]) -> dict[date, float]:
    """An accelerating price, so that every indicator condition is met."""
    return {
        day: 100.0 + growth * index**2 / 1000
        for index, day in enumerate(HISTORY)
        if day >= first
    }


def _history(**series: dict[date, float]) -> DailyPrices:
    return DailyPrices(opens=series, closes=series)


def test_rules_hold_the_best_ranked_stocks_and_record_every_decision() -> None:
    prices = _history(**{f"S{index}": _curve(1 + index) for index in range(8)})

    result = simulate_rules(
        prices,
        VARIANTS[RuleVariant.MAIN],
        RULES_FIRST,
        RULES_LAST,
        history=HISTORY,
        capital=10_000.0,
        costs=FREE,
        limits=LIVE_LIMITS,
    )

    assert [day for day, _ in result.decisions] == [
        day for day, _ in rebalance_days(RULES_FIRST, RULES_LAST, MONTHLY)
    ]
    bought = [order.ticker for order in result.simulation.orders if order.day == RULES_FIRST]
    assert bought == ["S3", "S4", "S5", "S6", "S7"]
    assert result.simulation.orders[-1].reason.startswith("both indicator checks passed; rank")


def test_only_the_variant_without_indicators_buys_a_stock_below_its_average() -> None:
    fallen = _curve(9)
    for day in HISTORY:
        if day >= date(2022, 12, 12):
            fallen[day] = 60.0
    prices = _history(FALL=fallen, **{f"S{index}": _curve(1 + index) for index in range(8)})
    first_orders = {}
    for variant in (RuleVariant.MAIN, RuleVariant.WITHOUT_INDICATORS):
        result = simulate_rules(
            prices,
            VARIANTS[variant],
            RULES_FIRST,
            RULES_LAST,
            history=HISTORY,
            capital=10_000.0,
            costs=FREE,
            limits=LIVE_LIMITS,
        )
        first_orders[variant] = {
            item.ticker
            for item in result.decisions[0][1].decisions
            if item.action is Action.BOUGHT
        }

    assert "FALL" in first_orders[RuleVariant.WITHOUT_INDICATORS]
    assert "FALL" not in first_orders[RuleVariant.MAIN]


def test_later_prices_do_not_change_earlier_decisions() -> None:
    series = {f"S{index}": _curve(1 + index) for index in range(8)}
    changed_after = date(2023, 3, 31)
    changed = {
        ticker: {
            day: price if day <= changed_after else price * (0.5 if index % 2 else 3)
            for day, price in values.items()
        }
        for index, (ticker, values) in enumerate(series.items())
    }

    def decisions(prices: DailyPrices) -> list[object]:
        result = simulate_rules(
            prices,
            VARIANTS[RuleVariant.MAIN],
            RULES_FIRST,
            RULES_LAST,
            history=HISTORY,
            capital=10_000.0,
            costs=FREE,
            limits=LIVE_LIMITS,
        )
        return [item for item in result.decisions if item[0] <= changed_after]

    first = decisions(_history(**series))
    assert len(first) == 4
    assert decisions(_history(**changed)) == first


def _equal_weight(prices: DailyPrices, costs: Costs = FREE) -> PortfolioSimulation:
    return simulate_alone(
        prices,
        RULES_FIRST,
        RULES_LAST,
        equal_weights(prices.closes.keys()),
        history=HISTORY,
        capital=10_000.0,
        costs=costs,
        limits=TradingLimits(cash_reserve=0.015),
    )


def test_equal_weight_includes_a_stock_once_it_is_rankable() -> None:
    late_start = date(2022, 3, 14)
    prices = _history(OLD=_curve(1), OTHER=_curve(2), LATE=_curve(3, first=late_start))
    # Its score needs a close 252 trading days before the decision.
    rankable_from = HISTORY[HISTORY.index(late_start) + 252 - 5]
    expected = next(
        fill for day, fill in rebalance_days(RULES_FIRST, RULES_LAST, MONTHLY) if day >= rankable_from
    )

    result = _equal_weight(prices)

    purchases = [order for order in result.orders if order.side is OrderSide.BUY]
    assert next(order.day for order in purchases if order.ticker == "LATE") == expected
    assert expected > RULES_FIRST


def test_equal_weight_trades_small_amounts_without_drift_band_and_minimum() -> None:
    # 200 positions of about 49 USD, each below the live minimum trade.
    prices = _history(**{f"S{index:03d}": _curve(1 + index / 100) for index in range(200)})

    result = _equal_weight(prices)

    assert result.average_positions == 200
    assert result.average_cash_share == pytest.approx(0.015, abs=0.002)


def test_equal_weight_pays_costs() -> None:
    prices = _history(OLD=_curve(1), OTHER=_curve(2))

    cheap, dear = (_equal_weight(prices, Costs(0, bps)) for bps in (3, 10))

    assert dear.total_cost == pytest.approx(cheap.total_cost * 10 / 3, rel=0.01)
    assert dear.daily_values[-1][1] < cheap.daily_values[-1][1]
