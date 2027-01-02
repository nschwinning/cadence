"""The downloadable report of a portfolio backtest: a ZIP built from its stored results.

Returns and shares are fractions, days are trading days, and column names carry the unit.
Nothing in it identifies the user or their accounts.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from io import BytesIO, StringIO
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from sqlalchemy.orm import Session

from cadence.ai_portfolio.constants import RuleVersion
from cadence.backtests import portfolio_service
from cadence.backtests.constants import PORTFOLIO_RESULT_LIMITS, SHOWN_SERIES, PortfolioSeries
from cadence.backtests.documents import Coverage
from cadence.backtests.models import BacktestRun, PortfolioBacktestResult
from cadence.backtests.portfolio_documents import (
    MonthlyRanking,
    OrderRecord,
    PortfolioFigures,
    PortfolioSettings,
)
from cadence.backtests.portfolio_figures import (
    decision_checks,
    indicator_effect,
    schedule_comparison,
)
from cadence.backtests.report import (
    COVERAGE_COLUMNS,
    coverage_gaps,
    coverage_rows,
    percent,
    require_succeeded,
    utc,
    write_csv,
)
from cadence.universe.constants import UNIVERSES

_FIGURE_COLUMNS = (
    "series",
    "total_return_fraction",
    "yearly_return_fraction",
    "max_drawdown_fraction",
    "yearly_volatility_fraction",
    "first_half_return_fraction",
    "second_half_return_fraction",
    "average_positions",
    "average_cash_share_fraction",
    "yearly_turnover_fraction",
    "orders",
    "total_cost_usd",
)
_DAILY_VALUE_COLUMNS = ("series", "date", "value_usd")
_RANKING_COLUMNS = (
    "series",
    "decision_day",
    "positions",
    "rank_limit",
    "ticker",
    "rank",
    "score_fraction",
    "trend_passed",
    "confirmation_passed",
    "failed_conditions",
    "action",
    "reason",
)
_ORDER_COLUMNS = (
    "series",
    "date",
    "ticker",
    "side",
    "quantity",
    "price_usd",
    "cost_usd",
    "reason",
)
_SERIES_NAMES = {
    PortfolioSeries.MAIN: "Main",
    PortfolioSeries.BROADER: "Broader (20% of the stocks)",
    PortfolioSeries.SHORTER_LOOKBACK: "Shorter look-back (126 days)",
    PortfolioSeries.WITHOUT_INDICATORS: "Without indicators",
    PortfolioSeries.EQUAL_WEIGHT: "Equal weights",
    PortfolioSeries.SPY: "SPY",
    PortfolioSeries.MDY: "MDY",
    PortfolioSeries.IJR: "IJR",
    PortfolioSeries.MAIN_10BPS: "Main at 10 bps slippage",
    PortfolioSeries.EQUAL_WEIGHT_10BPS: "Equal weights at 10 bps slippage",
}

_VERSION_NAMES = {
    RuleVersion.WITH_INDICATORS: "With indicators",
    RuleVersion.WITHOUT_INDICATORS: "Without indicators",
}

_Results = Mapping[PortfolioSeries, PortfolioBacktestResult]
_Figures = Mapping[PortfolioSeries, PortfolioFigures]


def build_portfolio_report(session: Session, run: BacktestRun) -> bytes:
    require_succeeded(run)
    settings = PortfolioSettings.model_validate(run.settings)
    coverage = [Coverage.model_validate(row) for row in run.coverage]
    results = portfolio_service.results(session, run.id)
    figures = {
        series: PortfolioFigures.model_validate(row.figures) for series, row in results.items()
    }

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("report.md", _summary(run, settings, figures, coverage))
        archive.writestr("settings.json", json.dumps(run.settings, indent=2))
        write_csv(archive, "figures.csv", _FIGURE_COLUMNS, _figure_rows(figures))
        write_csv(archive, "daily_values.csv", _DAILY_VALUE_COLUMNS, _daily_value_rows(results))
        write_csv(archive, "rankings.csv", _RANKING_COLUMNS, _ranking_rows(results))
        write_csv(archive, "orders.csv", _ORDER_COLUMNS, _order_rows(results))
        write_csv(archive, "data_coverage.csv", COVERAGE_COLUMNS, coverage_rows(coverage))
    return buffer.getvalue()


# CSV rows ------------------------------------------------------------------------------
def _figure_rows(figures: _Figures) -> Iterator[Sequence[Any]]:
    for series, row in figures.items():
        yield (
            series,
            row.total_return,
            row.yearly_return,
            row.max_drawdown,
            row.yearly_volatility,
            row.first_half_return,
            row.second_half_return,
            row.average_positions,
            row.average_cash_share,
            row.yearly_turnover,
            row.orders,
            row.total_cost,
        )


def _daily_value_rows(results: _Results) -> Iterator[Sequence[Any]]:
    for series, result in results.items():
        for day, value in result.daily_values:
            yield (series, day, value)


def _ranking_rows(results: _Results) -> Iterator[Sequence[Any]]:
    for series, result in results.items():
        for ranking in map(MonthlyRanking.model_validate, result.rankings):
            for row in ranking.stocks:
                yield (
                    series,
                    ranking.day,
                    ranking.positions,
                    ranking.rank_limit,
                    row.ticker,
                    row.rank,
                    row.score,
                    row.trend_passed,
                    row.confirmation_passed,
                    " ".join(row.failed_conditions),
                    row.action,
                    row.reason,
                )


def _order_rows(results: _Results) -> Iterator[Sequence[Any]]:
    for series, result in results.items():
        for order in map(OrderRecord.model_validate, result.orders):
            yield (
                series,
                order.day,
                order.ticker,
                order.side.value,
                order.quantity,
                order.price,
                order.cost,
                order.reason,
            )


# Readable summary ----------------------------------------------------------------------
def _summary(
    run: BacktestRun,
    settings: PortfolioSettings,
    figures: _Figures,
    coverage: Sequence[Coverage],
) -> str:
    text = StringIO()

    def write(*lines: str) -> None:
        text.writelines(f"{line}\n" for line in lines)

    limits = settings.limits
    write(
        "# Portfolio backtest report",
        "",
        f"Run `{run.id}`, started {utc(run.created_at)}, finished {utc(run.finished_at)}.",
        "",
        "## Settings",
        "",
        f"- Universe: {UNIVERSES[settings.universe].name}",
        f"- Period: {settings.start} to {settings.end}",
        f"- Price feed: {settings.feed.upper()}",
        f"- Starting capital: {settings.initial_capital:,.2f} USD",
        f"- Costs per trade side: fee {settings.costs.fee_bps:g} bps, "
        f"slippage {settings.costs.slippage_bps:g} bps",
        f"- Trading limits: cash reserve {percent(limits.cash_reserve)}, "
        f"drift band {percent(limits.drift_band)}, minimum trade {limits.min_trade_usd:g} USD",
        f"- Stocks ({len(settings.stocks)}): "
        + ", ".join(stock.ticker for stock in settings.stocks),
        "",
        "## Decision checks",
        "",
    )
    if not settings.is_default:
        write(
            "This run does not use the default settings. Only a run with default settings counts "
            "for the decision about live portfolios.",
            "",
        )
    for check in decision_checks(figures):
        compared = "; ".join(
            f"{_SERIES_NAMES[row.series]} {percent(row.value)}, "
            f"{_SERIES_NAMES[row.reference_series]} {percent(row.reference_value)}"
            for row in check.comparisons
        )
        verdict = "passed" if check.passed else "not passed"
        write(f"{check.number}. **{verdict}**: {check.description} ({compared})")

    effect = indicator_effect(figures)
    main = figures[PortfolioSeries.MAIN]
    without = figures[PortfolioSeries.WITHOUT_INDICATORS]
    write(
        "",
        "## Effect of the indicators",
        "",
        "For information, not a check. Differences are main minus without indicators.",
        "",
        "| Figure | Main | Without indicators | Difference |",
        "|---|---|---|---|",
    )
    for label, value, reference, difference in (
        ("Return", main.total_return, without.total_return, effect.total_return),
        ("Largest drawdown", main.max_drawdown, without.max_drawdown, effect.max_drawdown),
        (
            "Yearly volatility",
            main.yearly_volatility,
            without.yearly_volatility,
            effect.yearly_volatility,
        ),
        ("Yearly turnover", main.yearly_turnover, without.yearly_turnover, effect.yearly_turnover),
    ):
        write(f"| {label} | {percent(value)} | {percent(reference)} | {difference * 100:+.2f} pp |")
    write(
        f"| Costs | {main.total_cost:,.2f} USD | {without.total_cost:,.2f} USD "
        f"| {effect.total_cost:+,.2f} USD |",
        *_schedule_section(figures, settings.higher_slippage_bps),
        "",
        "## Figures",
        "",
        "| Series | Return | Yearly | Drawdown | Volatility | First half | Second half "
        "| Positions | Cash | Turnover | Orders | Costs |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    )
    shown_series = [series for series in SHOWN_SERIES if series in figures]
    for series in shown_series:
        row = figures[series]
        cells = [
            _SERIES_NAMES[series],
            percent(row.total_return),
            percent(row.yearly_return),
            percent(row.max_drawdown),
            percent(row.yearly_volatility),
            percent(row.first_half_return),
            percent(row.second_half_return),
            f"{row.average_positions:.1f}",
            percent(row.average_cash_share),
            percent(row.yearly_turnover),
            str(row.orders),
            f"{row.total_cost:,.2f}",
        ]
        write(f"| {' | '.join(cells)} |")

    years = main.years
    write(
        "",
        "## Returns per calendar year",
        "",
        "Years marked with * are only partly covered.",
        "",
        "| Series | " + " | ".join(f"{y.year}{'*' * y.is_partial}" for y in years) + " |",
        "|---" * (len(years) + 1) + "|",
        *(
            f"| {_SERIES_NAMES[series]} | "
            + " | ".join(percent(year.total_return) for year in figures[series].years)
            + " |"
            for series in shown_series
        ),
        "",
        "## Missing price data",
        "",
        *coverage_gaps(coverage),
        "",
        "## Limits of these results",
        "",
        *(f"- {limit}" for limit in PORTFOLIO_RESULT_LIMITS),
        "",
        "## Files",
        "",
        "Returns and shares are fractions (0.01 = 1%).",
        "",
        "- `settings.json`: every setting of the run, including the rules' parameters",
        "- `figures.csv`: all figures, one row per simulation",
        "- `daily_values.csv`: value at each close",
        "- `rankings.csv`: every stock on every decision day, with checks and decision; monthly "
        "variants only",
        "- `orders.csv`: every simulated order; without a price it was skipped",
        "- `data_coverage.csv`: the price bars found per stock",
    )
    return text.getvalue()


def _schedule_section(figures: _Figures, higher_slippage_bps: float) -> list[str]:
    rows = schedule_comparison(figures)
    if not rows:
        return []
    return [
        "",
        "## Monthly, weekly and daily rebalancing",
        "",
        (
            "For information, not a check; the checks use monthly rebalancing. Comparing several "
            "schedules makes a lucky result more likely. Another schedule is only worth "
            "considering if it returned more than the monthly one of the same version in both "
            f"halves of the period and at {higher_slippage_bps:g} bps slippage."
        ),
        "",
        (
            "| Version | Schedule | Return | Yearly | Drawdown | First half | Second half "
            f"| Turnover | Orders | Costs | Return at {higher_slippage_bps:g} bps |"
        ),
        "|---|---|---|---|---|---|---|---|---|---|---|",
        *(
            f"| {_VERSION_NAMES[row.version]} | {row.schedule.capitalize()} "
            f"| {percent(row.figures.total_return)} | {percent(row.figures.yearly_return)} "
            f"| {percent(row.figures.max_drawdown)} | {percent(row.figures.first_half_return)} "
            f"| {percent(row.figures.second_half_return)} "
            f"| {percent(row.figures.yearly_turnover)} | {row.figures.orders} "
            f"| {row.figures.total_cost:,.2f} | {percent(row.higher_cost_return)} |"
            for row in rows
        ),
    ]
