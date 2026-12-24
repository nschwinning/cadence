"""The eight simulations of a portfolio backtest: variants, comparisons and higher costs."""

from __future__ import annotations

from dataclasses import dataclass, replace

from cadence.backtests.calendar import trading_days
from cadence.backtests.constants import MARKET_SYMBOL, PortfolioSeries
from cadence.backtests.portfolio_documents import (
    MonthlyRanking,
    PortfolioSettings,
    RankingRow,
)
from cadence.backtests.portfolio_simulator import (
    DailyPrices,
    PortfolioSimulation,
    Readings,
    simulate_equal_weight,
    simulate_holding,
    simulate_rules,
)
from cadence.portfolio_rules.rules import PortfolioDecision, RuleVariant

_VARIANT_OF = {
    PortfolioSeries.MAIN: RuleVariant.MAIN,
    PortfolioSeries.BROADER: RuleVariant.BROADER,
    PortfolioSeries.SHORTER_LOOKBACK: RuleVariant.SHORTER_LOOKBACK,
    PortfolioSeries.WITHOUT_INDICATORS: RuleVariant.WITHOUT_INDICATORS,
    PortfolioSeries.MAIN_10BPS: RuleVariant.MAIN,
}
_HIGHER_COSTS = (PortfolioSeries.MAIN_10BPS, PortfolioSeries.EQUAL_WEIGHT_10BPS)


@dataclass(frozen=True)
class SeriesResult:
    simulation: PortfolioSimulation
    #: Empty for the comparisons, which follow no rules.
    rankings: list[MonthlyRanking]


def simulate_series(
    series: PortfolioSeries,
    settings: PortfolioSettings,
    prices: DailyPrices,
    market_prices: DailyPrices,
    readings: Readings,
) -> SeriesResult:
    """Run one simulation; all of them share start, capital and costs.

    ``market_prices`` are those of SPY, kept apart because the rules must not rank it.
    """
    days = trading_days(settings.start, settings.end)
    first_day, last_day = days[0], days[-1]
    capital = settings.initial_capital
    costs = settings.costs
    if series in _HIGHER_COSTS:
        costs = replace(costs, slippage_bps=settings.higher_slippage_bps)

    if series is PortfolioSeries.SPY:
        held = simulate_holding(
            market_prices, MARKET_SYMBOL, first_day, last_day, capital=capital, costs=costs
        )
        return SeriesResult(simulation=held, rankings=[])
    variant = _VARIANT_OF.get(series)
    if variant is None:
        equal_weight = simulate_equal_weight(
            prices,
            readings,
            first_day,
            last_day,
            capital=capital,
            costs=costs,
            cash_reserve=settings.limits.cash_reserve,
        )
        return SeriesResult(simulation=equal_weight, rankings=[])
    result = simulate_rules(
        prices,
        readings,
        settings.variants[variant],
        first_day,
        last_day,
        capital=capital,
        costs=costs,
        limits=settings.limits,
    )
    return SeriesResult(
        simulation=result.simulation,
        rankings=[
            MonthlyRanking(
                day=day,
                positions=decision.positions,
                rank_limit=decision.rank_limit,
                stocks=_ranking_rows(decision),
            )
            for day, decision in result.decisions
        ],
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
