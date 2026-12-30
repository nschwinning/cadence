"""Figures, decision checks and the shared basis of all series of a portfolio backtest."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from math import sqrt

import pytest

from cadence.assets.category import UniverseKey
from cadence.backtests.calendar import trading_days
from cadence.backtests.constants import MARKET_SYMBOL, PortfolioSeries, series_of
from cadence.backtests.documents import Stock
from cadence.backtests.metrics import Costs
from cadence.backtests.portfolio_documents import PortfolioFigures, PortfolioSettings
from cadence.backtests.portfolio_figures import (
    DecisionCheck,
    decision_checks,
    indicator_effect,
    portfolio_figures,
)
from cadence.backtests.portfolio_series import SeriesResult, simulate_all_series
from cadence.backtests.portfolio_simulator import (
    DailyPrices,
    PortfolioSimulation,
    SimulatedOrder,
    TradingLimits,
)
from cadence.broker.models import OrderSide
from cadence.portfolio_rules.rules import VARIANTS, Action, read_market
from cadence.strategy_bots.constants import MarketDataFeed

# --- Figures ----------------------------------------------------------------


def _simulation(
    daily_values: list[tuple[date, float]],
    orders: list[SimulatedOrder] | None = None,
    traded_value: float = 0.0,
) -> PortfolioSimulation:
    return PortfolioSimulation(
        daily_values=daily_values,
        orders=orders or [],
        average_positions=12.5,
        average_cash_share=0.2,
        traded_value=traded_value,
        total_cost=7.0,
    )


def test_figures_of_four_days() -> None:
    days = trading_days(date(2025, 3, 3), date(2025, 3, 6))
    figures = portfolio_figures(
        _simulation(list(zip(days, (110.0, 99.0, 99.0, 121.0), strict=True))), capital=100.0
    )

    assert figures.total_return == pytest.approx(0.21)
    assert figures.yearly_return == pytest.approx(1.21 ** (365.25 / 4) - 1)
    assert figures.max_drawdown == pytest.approx(0.1)
    returns = (0.1, -0.1, 0.0, 121 / 99 - 1)
    mean = sum(returns) / 4
    deviation = sqrt(sum((value - mean) ** 2 for value in returns) / 3)
    assert figures.yearly_volatility == pytest.approx(deviation * sqrt(252))
    assert figures.first_half_return == pytest.approx(-0.01)
    assert figures.second_half_return == pytest.approx(121 / 99 - 1)


def test_a_loss_on_the_first_day_counts_as_drawdown() -> None:
    days = trading_days(date(2025, 3, 3), date(2025, 3, 4))

    figures = portfolio_figures(_simulation([(days[0], 80.0), (days[1], 90.0)]), capital=100.0)

    assert figures.max_drawdown == pytest.approx(0.2)


def test_calendar_years_build_on_each_other_and_mark_partial_ones() -> None:
    days = trading_days(date(2019, 7, 1), date(2021, 3, 31))
    value_of_year = {2019: 110.0, 2020: 132.0, 2021: 66.0}

    figures = portfolio_figures(
        _simulation([(day, value_of_year[day.year]) for day in days]), capital=100.0
    )

    assert [(row.year, row.is_partial) for row in figures.years] == [
        (2019, True),
        (2020, False),
        (2021, True),
    ]
    assert [row.total_return for row in figures.years] == pytest.approx([0.1, 0.2, -0.5])


def test_trading_figures() -> None:
    days = trading_days(date(2024, 1, 2), date(2025, 12, 31))
    order = SimulatedOrder(days[0], "AAA", OrderSide.BUY, 1.0, 10.0, 0.1, "because")
    skipped = SimulatedOrder(days[0], "BBB", OrderSide.BUY, 1.0, None, 0.0, "skipped")

    figures = portfolio_figures(
        _simulation([(day, 100.0) for day in days], [order, skipped], traded_value=800.0),
        capital=100.0,
    )

    # 800 traded are 400 each way, over two years with an average value of 100.
    assert figures.yearly_turnover == pytest.approx(2.0, rel=0.01)
    assert figures.orders == 1
    assert figures.average_positions == 12.5
    assert figures.average_cash_share == 0.2
    assert figures.total_cost == 7.0


# --- Decision checks --------------------------------------------------------


def _figures(**values: float) -> PortfolioFigures:
    document = {
        "total_return": 0.5,
        "yearly_return": 0.1,
        "max_drawdown": 0.3,
        "yearly_volatility": 0.2,
        "first_half_return": 0.2,
        "second_half_return": 0.25,
        "average_positions": 13,
        "average_cash_share": 0.1,
        "yearly_turnover": 1.5,
        "orders": 100,
        "total_cost": 50,
        **values,
    }
    return PortfolioFigures.model_validate({**document, "years": []})


def _checks(
    changes: Mapping[PortfolioSeries, PortfolioFigures] | None = None,
) -> dict[int, DecisionCheck]:
    """All checks pass, apart from what ``changes`` breaks."""
    ahead = _figures(total_return=0.9, first_half_return=0.3, second_half_return=0.4)
    figures = {
        PortfolioSeries.MAIN: ahead,
        PortfolioSeries.BROADER: ahead,
        PortfolioSeries.SHORTER_LOOKBACK: ahead,
        PortfolioSeries.WITHOUT_INDICATORS: ahead,
        PortfolioSeries.EQUAL_WEIGHT: _figures(),
        PortfolioSeries.SPY: _figures(),
        PortfolioSeries.MAIN_10BPS: ahead,
        PortfolioSeries.EQUAL_WEIGHT_10BPS: _figures(),
        **(changes or {}),
    }
    return {check.number: check for check in decision_checks(figures)}


def test_all_six_checks_can_pass() -> None:
    checks = _checks()

    assert list(checks) == [1, 2, 3, 4, 5, 6]
    assert all(check.passed for check in checks.values())


@pytest.mark.parametrize(
    ("changes", "failed"),
    [
        ({PortfolioSeries.EQUAL_WEIGHT: _figures(total_return=0.9)}, {1, 6}),
        ({PortfolioSeries.EQUAL_WEIGHT: _figures(first_half_return=0.31)}, {2}),
        ({PortfolioSeries.EQUAL_WEIGHT: _figures(second_half_return=0.41)}, {2}),
        ({PortfolioSeries.SPY: _figures(total_return=1.0)}, {3}),
        ({PortfolioSeries.EQUAL_WEIGHT: _figures(max_drawdown=0.19)}, {4}),
        ({PortfolioSeries.EQUAL_WEIGHT_10BPS: _figures(total_return=1.0)}, {5}),
        ({PortfolioSeries.BROADER: _figures(total_return=0.4)}, {6}),
        ({PortfolioSeries.SHORTER_LOOKBACK: _figures(total_return=0.4)}, {6}),
    ],
)
def test_each_check_fails_on_its_own_figures(
    changes: dict[PortfolioSeries, PortfolioFigures], failed: set[int]
) -> None:
    checks = _checks(changes)

    assert {number for number, check in checks.items() if not check.passed} == failed


def test_a_drawdown_exactly_ten_points_deeper_passes() -> None:
    checks = _checks(
        {
            PortfolioSeries.MAIN: _figures(
                total_return=0.9,
                first_half_return=0.3,
                second_half_return=0.4,
                max_drawdown=0.43,
            ),
            PortfolioSeries.EQUAL_WEIGHT: _figures(max_drawdown=0.33),
        }
    )

    assert checks[4].passed


def test_a_failed_check_states_the_compared_figures() -> None:
    check = _checks({PortfolioSeries.EQUAL_WEIGHT: _figures(second_half_return=0.41)})[2]

    assert [(row.measure, row.value, row.reference_value) for row in check.comparisons] == [
        ("first_half_return", 0.3, 0.2),
        ("second_half_return", 0.4, 0.41),
    ]


def test_indicator_effect_is_main_minus_the_variant_without() -> None:
    effect = indicator_effect(
        {
            PortfolioSeries.MAIN: _figures(total_return=0.9, max_drawdown=0.2, total_cost=80),
            PortfolioSeries.WITHOUT_INDICATORS: _figures(
                total_return=1.2, max_drawdown=0.35, total_cost=50
            ),
        }
    )

    assert effect.total_return == pytest.approx(-0.3)
    assert effect.max_drawdown == pytest.approx(-0.15)
    assert effect.total_cost == pytest.approx(30)
    assert effect.yearly_turnover == 0


# --- All series -------------------------------------------------------------

HISTORY = trading_days(date(2021, 6, 1), date(2023, 6, 30))
START, END = date(2023, 1, 1), date(2023, 6, 30)


def _curve(growth: float) -> dict[date, float]:
    return {day: 100.0 + growth * index**2 / 1000 for index, day in enumerate(HISTORY)}


def _run_all(costs: Costs) -> dict[PortfolioSeries, SeriesResult]:
    series = {f"S{index}": _curve(1 + index) for index in range(8)}
    prices = DailyPrices(opens=series, closes=series)
    market = {MARKET_SYMBOL: _curve(0.5)}
    settings = PortfolioSettings(
        stocks=[Stock(ticker=ticker, symbol=ticker) for ticker in series],
        start=START,
        end=END,
        initial_capital=10_000.0,
        costs=costs,
        higher_slippage_bps=10.0,
        feed=MarketDataFeed.SIP,
        limits=TradingLimits(cash_reserve=0.015, drift_band=0.02, min_trade_usd=100.0),
        variants=dict(VARIANTS),
        is_default=False,
    )
    return simulate_all_series(
        settings,
        prices,
        DailyPrices(opens=market, closes=market),
        lambda day: read_market(series, HISTORY, day),
    )


def _cost_rates(result: SeriesResult) -> set[float]:
    return {
        round(order.cost / (order.quantity * order.price) * 10_000, 1)
        for order in result.simulation.orders
        if order.price is not None
    }


def test_every_series_has_the_same_start_capital_and_costs() -> None:
    results = _run_all(Costs(fee_bps=1, slippage_bps=3))

    expected_days = trading_days(START, END)
    higher = {
        PortfolioSeries.MAIN_10BPS,
        PortfolioSeries.EQUAL_WEIGHT_10BPS,
        PortfolioSeries.MAIN_WEEKLY_10BPS,
        PortfolioSeries.MAIN_DAILY_10BPS,
        PortfolioSeries.WITHOUT_INDICATORS_10BPS,
        PortfolioSeries.WITHOUT_INDICATORS_WEEKLY_10BPS,
        PortfolioSeries.WITHOUT_INDICATORS_DAILY_10BPS,
    }
    assert list(results) == series_of(UniverseKey.SP500)
    for series, result in results.items():
        simulation = result.simulation
        assert [day for day, _ in simulation.daily_values] == expected_days
        # Bought at the first open at prices that equal the close: only the costs are gone.
        assert simulation.daily_values[0][1] == pytest.approx(10_000, rel=0.002)
        assert simulation.orders[0].day == expected_days[0]
        assert _cost_rates(result) == ({11.0} if series in higher else {4.0})


def test_spy_is_bought_once_and_held() -> None:
    simulation = _run_all(Costs(fee_bps=0, slippage_bps=0))[PortfolioSeries.SPY].simulation

    assert [(order.ticker, order.side) for order in simulation.orders] == [
        (MARKET_SYMBOL, OrderSide.BUY)
    ]
    curve = _curve(0.5)
    expected = 10_000 * curve[END] / curve[trading_days(START, END)[0]]
    assert simulation.daily_values[-1][1] == pytest.approx(expected, rel=1e-5)


def test_only_the_monthly_rule_variants_carry_rankings_with_decisions() -> None:
    results = _run_all(Costs(fee_bps=0, slippage_bps=3))

    assert {series for series, result in results.items() if result.rankings} == {
        PortfolioSeries.MAIN,
        PortfolioSeries.BROADER,
        PortfolioSeries.SHORTER_LOOKBACK,
        PortfolioSeries.WITHOUT_INDICATORS,
        PortfolioSeries.MAIN_10BPS,
        PortfolioSeries.WITHOUT_INDICATORS_10BPS,
    }
    first = results[PortfolioSeries.MAIN].rankings[0]
    assert first.day == date(2022, 12, 30)
    assert [row.rank for row in first.stocks] == list(range(1, 9))
    assert [row.action for row in first.stocks] == [Action.BOUGHT] * 5 + [None] * 3
