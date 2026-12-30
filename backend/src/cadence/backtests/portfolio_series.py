"""The simulations of a portfolio backtest: variants, comparisons, schedules and higher costs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from math import inf

from cadence.backtests.calendar import trading_days
from cadence.backtests.constants import MARKET_SERIES, PortfolioSeries, series_of
from cadence.backtests.portfolio_documents import (
    MonthlyRanking,
    PortfolioSettings,
    RankingRow,
)
from cadence.backtests.portfolio_simulator import (
    DailyPrices,
    PortfolioSimulation,
    PortfolioSimulator,
    Readings,
    TradingLimits,
    equal_weights,
    follow_rules,
    hold,
    simulate_together,
)
from cadence.paper_trading.constants import RebalanceCadence
from cadence.portfolio_rules.rules import PortfolioDecision, RuleVariant
from cadence.universe.constants import UNIVERSES


@dataclass(frozen=True)
class RulesSeries:
    """What sets one simulation of the rules apart from the others."""

    variant: RuleVariant
    schedule: RebalanceCadence = RebalanceCadence.MONTHLY
    has_higher_costs: bool = False


_MAIN, _WITHOUT = RuleVariant.MAIN, RuleVariant.WITHOUT_INDICATORS
_WEEKLY, _DAILY = RebalanceCadence.WEEKLY, RebalanceCadence.DAILY

RULES_SERIES = {
    PortfolioSeries.MAIN: RulesSeries(_MAIN),
    PortfolioSeries.BROADER: RulesSeries(RuleVariant.BROADER),
    PortfolioSeries.SHORTER_LOOKBACK: RulesSeries(RuleVariant.SHORTER_LOOKBACK),
    PortfolioSeries.WITHOUT_INDICATORS: RulesSeries(_WITHOUT),
    PortfolioSeries.MAIN_10BPS: RulesSeries(_MAIN, has_higher_costs=True),
    PortfolioSeries.MAIN_WEEKLY: RulesSeries(_MAIN, _WEEKLY),
    PortfolioSeries.MAIN_DAILY: RulesSeries(_MAIN, _DAILY),
    PortfolioSeries.WITHOUT_INDICATORS_WEEKLY: RulesSeries(_WITHOUT, _WEEKLY),
    PortfolioSeries.WITHOUT_INDICATORS_DAILY: RulesSeries(_WITHOUT, _DAILY),
    PortfolioSeries.MAIN_WEEKLY_10BPS: RulesSeries(_MAIN, _WEEKLY, True),
    PortfolioSeries.MAIN_DAILY_10BPS: RulesSeries(_MAIN, _DAILY, True),
    PortfolioSeries.WITHOUT_INDICATORS_10BPS: RulesSeries(_WITHOUT, has_higher_costs=True),
    PortfolioSeries.WITHOUT_INDICATORS_WEEKLY_10BPS: RulesSeries(_WITHOUT, _WEEKLY, True),
    PortfolioSeries.WITHOUT_INDICATORS_DAILY_10BPS: RulesSeries(_WITHOUT, _DAILY, True),
}


@dataclass(frozen=True)
class SeriesResult:
    simulation: PortfolioSimulation
    #: Only of the monthly variants.
    rankings: list[MonthlyRanking]


def simulate_all_series(
    settings: PortfolioSettings,
    prices: DailyPrices,
    market_prices: DailyPrices,
    read: Callable[[date], Readings],
) -> dict[PortfolioSeries, SeriesResult]:
    """Run every simulation; all of them share period, capital and the readings of a day.

    ``market_prices`` are those of the index fund, kept apart because the rules must not rank it.
    """
    days = trading_days(settings.start, settings.end)
    all_series = series_of(settings.universe)
    rankings: dict[PortfolioSeries, list[MonthlyRanking]] = {series: [] for series in all_series}
    simulators = {
        series: _simulator(series, settings, prices, market_prices, days[0], rankings[series])
        for series in all_series
    }
    simulate_together(simulators.values(), days[0], days[-1], read)
    return {
        series: SeriesResult(simulation=simulator.result(), rankings=rankings[series])
        for series, simulator in simulators.items()
    }


def _simulator(
    series: PortfolioSeries,
    settings: PortfolioSettings,
    prices: DailyPrices,
    market_prices: DailyPrices,
    first_day: date,
    rankings: list[MonthlyRanking],
) -> PortfolioSimulator:
    """The simulator of one series, which adds its monthly rankings to ``rankings``."""
    rules = RULES_SERIES.get(series)
    is_market = series is MARKET_SERIES[settings.universe]
    has_higher_costs = (
        rules.has_higher_costs if rules else series is PortfolioSeries.EQUAL_WEIGHT_10BPS
    )
    schedule = rules.schedule if rules else RebalanceCadence.MONTHLY
    costs = settings.costs
    if has_higher_costs:
        costs = replace(costs, slippage_bps=settings.higher_slippage_bps)

    def record(day: date, decision: PortfolioDecision) -> None:
        if schedule is RebalanceCadence.MONTHLY:
            rankings.append(_monthly_ranking(day, decision))

    if rules is not None:
        choose = follow_rules(settings.variants[rules.variant], prices.closes.keys(), record)
        limits = settings.limits
    elif is_market:
        choose = hold(UNIVERSES[settings.universe].fund)
        # An endless drift band keeps the position as it was bought.
        limits = TradingLimits(cash_reserve=0.0, drift_band=inf)
    else:
        choose = equal_weights(prices.closes.keys())
        # The many small positions could never reach a drift band or a minimum trade.
        limits = TradingLimits(cash_reserve=settings.limits.cash_reserve)
    return PortfolioSimulator(
        market_prices if is_market else prices,
        first_day,
        cadence=schedule,
        capital=settings.initial_capital,
        costs=costs,
        limits=limits,
        choose=choose,
    )


def _monthly_ranking(day: date, decision: PortfolioDecision) -> MonthlyRanking:
    return MonthlyRanking(
        day=day,
        positions=decision.positions,
        rank_limit=decision.rank_limit,
        stocks=_ranking_rows(decision),
    )


def _ranking_rows(decision: PortfolioDecision) -> list[RankingRow]:
    """Every ranked stock with its decision, then the held stocks without a rank."""
    decisions = {item.ticker: item for item in decision.decisions}
    rows = []
    for stock in decision.ranking:
        made = decisions.pop(stock.ticker, None)
        rows.append(
            RankingRow(
                ticker=stock.ticker,
                rank=stock.rank,
                score=stock.score,
                trend_passed=stock.reading.trend_passed,
                confirmation_passed=stock.reading.confirmation_passed,
                failed_conditions=[
                    condition.key for condition in stock.reading.conditions if not condition.passed
                ],
                action=made.action if made else None,
                reason=made.reason if made else None,
            )
        )
    rows += [
        RankingRow(
            ticker=made.ticker,
            rank=None,
            score=None,
            trend_passed=None,
            confirmation_passed=None,
            failed_conditions=[],
            action=made.action,
            reason=made.reason,
        )
        for made in decisions.values()
    ]
    return rows
