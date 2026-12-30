"""Pure figures of a portfolio backtest, its six decision checks and its information tables.

The checks were fixed before the first run and must not be adjusted to a result.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from itertools import groupby, pairwise
from math import sqrt
from statistics import fmean, stdev

from cadence.ai_portfolio.constants import RuleVersion
from cadence.backtests.calendar import trading_days
from cadence.backtests.constants import MARKET_SERIES, PortfolioSeries
from cadence.backtests.metrics import split_trading_days
from cadence.backtests.portfolio_documents import PortfolioFigures, YearReturn
from cadence.backtests.portfolio_series import RULES_SERIES, RulesSeries
from cadence.backtests.portfolio_simulator import DailyValues, PortfolioSimulation
from cadence.paper_trading.constants import RebalanceCadence
from cadence.portfolio_rules.rules import RuleVariant

_TRADING_DAYS_PER_YEAR = 252
_DAYS_PER_YEAR = 365.25
#: How much deeper than equal weights the largest drawdown may be.
MAX_EXTRA_DRAWDOWN = 0.10


def portfolio_figures(simulation: PortfolioSimulation, capital: float) -> PortfolioFigures:
    """The figures from the values at each close, starting from ``capital``."""
    days = [day for day, _ in simulation.daily_values]
    values = [value for _, value in simulation.daily_values]
    years = ((days[-1] - days[0]).days + 1) / _DAYS_PER_YEAR
    total_return = values[-1] / capital - 1.0
    first_half, _ = split_trading_days(days, 0.5)
    middle_value = values[len(first_half) - 1]
    return PortfolioFigures(
        total_return=total_return,
        yearly_return=(1.0 + total_return) ** (1.0 / years) - 1.0,
        max_drawdown=_max_drawdown([capital, *values]),
        yearly_volatility=stdev(
            after / before - 1.0 for before, after in pairwise([capital, *values])
        )
        * sqrt(_TRADING_DAYS_PER_YEAR),
        first_half_return=middle_value / capital - 1.0,
        second_half_return=values[-1] / middle_value - 1.0,
        years=_year_returns(simulation.daily_values, capital),
        average_positions=simulation.average_positions,
        average_cash_share=simulation.average_cash_share,
        yearly_turnover=simulation.traded_value / 2 / fmean(values) / years,
        orders=sum(order.price is not None for order in simulation.orders),
        total_cost=simulation.total_cost,
    )


def _max_drawdown(values: list[float]) -> float:
    peak, deepest = values[0], 0.0
    for value in values:
        peak = max(peak, value)
        deepest = max(deepest, 1.0 - value / peak)
    return deepest


def _year_returns(daily_values: DailyValues, capital: float) -> list[YearReturn]:
    rows = []
    before = capital
    for year, group in groupby(daily_values, key=lambda item: item[0].year):
        in_year = list(group)
        last_value = in_year[-1][1]
        all_days = trading_days(date(year, 1, 1), date(year, 12, 31))
        rows.append(
            YearReturn(
                year=year,
                total_return=last_value / before - 1.0,
                is_partial=len(in_year) < len(all_days),
            )
        )
        before = last_value
    return rows


class Measure(StrEnum):
    """The figure two series are compared by."""

    TOTAL_RETURN = "total_return"
    FIRST_HALF_RETURN = "first_half_return"
    SECOND_HALF_RETURN = "second_half_return"
    MAX_DRAWDOWN = "max_drawdown"


@dataclass(frozen=True)
class ComparedFigures:
    measure: Measure
    series: PortfolioSeries
    value: float
    reference_series: PortfolioSeries
    reference_value: float


@dataclass(frozen=True)
class DecisionCheck:
    number: int
    description: str
    passed: bool
    comparisons: list[ComparedFigures]


Figures = Mapping[PortfolioSeries, PortfolioFigures]


def decision_checks(figures: Figures) -> list[DecisionCheck]:
    """The six checks; "ahead" means a higher return after costs."""

    def compare(
        measure: Measure, series: PortfolioSeries, reference: PortfolioSeries
    ) -> ComparedFigures:
        return ComparedFigures(
            measure=measure,
            series=series,
            value=getattr(figures[series], measure),
            reference_series=reference,
            reference_value=getattr(figures[reference], measure),
        )

    def ahead(number: int, description: str, *comparisons: ComparedFigures) -> DecisionCheck:
        return DecisionCheck(
            number=number,
            description=description,
            passed=all(row.value > row.reference_value for row in comparisons),
            comparisons=list(comparisons),
        )

    main, equal_weight = PortfolioSeries.MAIN, PortfolioSeries.EQUAL_WEIGHT
    market = next(series for series in MARKET_SERIES.values() if series in figures)
    drawdown = compare(Measure.MAX_DRAWDOWN, main, equal_weight)
    return [
        ahead(
            1,
            "The rules return more than equal weights over the whole period",
            compare(Measure.TOTAL_RETURN, main, equal_weight),
        ),
        ahead(
            2,
            "The rules return more than equal weights in both halves of the period",
            compare(Measure.FIRST_HALF_RETURN, main, equal_weight),
            compare(Measure.SECOND_HALF_RETURN, main, equal_weight),
        ),
        ahead(
            3,
            f"The rules return more than {market.upper()} over the whole period",
            compare(Measure.TOTAL_RETURN, main, market),
        ),
        DecisionCheck(
            number=4,
            description="The largest drawdown of the rules is at most 10 percentage points "
            "deeper than that of equal weights",
            # Rounded, so that exactly 10 points pass despite binary fractions.
            passed=round(drawdown.value - drawdown.reference_value, 9) <= MAX_EXTRA_DRAWDOWN,
            comparisons=[drawdown],
        ),
        ahead(
            5,
            "The rules return more than equal weights when both pay 10 bps slippage",
            compare(
                Measure.TOTAL_RETURN,
                PortfolioSeries.MAIN_10BPS,
                PortfolioSeries.EQUAL_WEIGHT_10BPS,
            ),
        ),
        ahead(
            6,
            "The broader and the shorter look-back variant both return more than equal weights",
            compare(Measure.TOTAL_RETURN, PortfolioSeries.BROADER, equal_weight),
            compare(Measure.TOTAL_RETURN, PortfolioSeries.SHORTER_LOOKBACK, equal_weight),
        ),
    ]


@dataclass(frozen=True)
class IndicatorEffect:
    """The main variant's figures minus those of the variant without indicators."""

    total_return: float
    max_drawdown: float
    yearly_volatility: float
    yearly_turnover: float
    total_cost: float


def indicator_effect(figures: Figures) -> IndicatorEffect:
    main = figures[PortfolioSeries.MAIN]
    without = figures[PortfolioSeries.WITHOUT_INDICATORS]
    return IndicatorEffect(
        total_return=main.total_return - without.total_return,
        max_drawdown=main.max_drawdown - without.max_drawdown,
        yearly_volatility=main.yearly_volatility - without.yearly_volatility,
        yearly_turnover=main.yearly_turnover - without.yearly_turnover,
        total_cost=main.total_cost - without.total_cost,
    )


@dataclass(frozen=True)
class ScheduleFigures:
    """One version of the rules, decided on one schedule."""

    version: RuleVersion
    schedule: RebalanceCadence
    figures: PortfolioFigures
    higher_cost_return: float


_VERSION_VARIANTS = {
    RuleVersion.WITH_INDICATORS: RuleVariant.MAIN,
    RuleVersion.WITHOUT_INDICATORS: RuleVariant.WITHOUT_INDICATORS,
}
_COMPARED_SCHEDULES = (
    RebalanceCadence.MONTHLY,
    RebalanceCadence.WEEKLY,
    RebalanceCadence.DAILY,
)


def schedule_comparison(figures: Figures) -> list[ScheduleFigures]:
    """Both versions on each schedule; empty for a run from before the schedules existed."""
    series_by_rules = {rules: series for series, rules in RULES_SERIES.items()}
    rows = []
    for version, variant in _VERSION_VARIANTS.items():
        for schedule in _COMPARED_SCHEDULES:
            normal = series_by_rules[RulesSeries(variant, schedule)]
            higher = series_by_rules[RulesSeries(variant, schedule, has_higher_costs=True)]
            if normal not in figures or higher not in figures:
                return []
            rows.append(
                ScheduleFigures(
                    version=version,
                    schedule=schedule,
                    figures=figures[normal],
                    higher_cost_return=figures[higher].total_return,
                )
            )
    return rows
