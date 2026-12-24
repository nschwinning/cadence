"""The downloadable report of a run: a ZIP built from its stored results.

Times are UTC in ISO format, returns and shares are fractions, and column names carry the
unit. Nothing in it identifies the user or their accounts.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, date, datetime
from io import BytesIO, StringIO, TextIOWrapper
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.backtests import service
from cadence.backtests.constants import (
    MARKET_SYMBOL,
    RESULT_LIMITS,
    BacktestStatus,
)
from cadence.backtests.documents import BacktestSettings, Comparison, Coverage, HoldFigures
from cadence.backtests.errors import BacktestStateError
from cadence.backtests.models import BacktestResult, BacktestRun, BacktestTrade

_RESULT_COLUMNS = (
    "rank",
    "preset_key",
    "preset_name",
    "bar_size",
    "segment",
    "total_return_fraction",
    "equal_weight_return_fraction",
    "excess_return_fraction",
    "spy_return_fraction",
    "max_drawdown_fraction",
    "equal_weight_max_drawdown_fraction",
    "spy_max_drawdown_fraction",
    "closed_trades",
    "winner_share_fraction",
    "average_trade_bps",
    "profit_factor",
    "median_holding_seconds",
    "time_invested_fraction",
    "total_cost_usd",
    "open_positions",
    "drawdown_stopped_at_utc",
)
_TRADE_COLUMNS = (
    "preset_key",
    "bar_size",
    "segment",
    "ticker",
    "quantity",
    "entry_at_utc",
    "entry_price_usd",
    "entry_reason",
    "exit_at_utc",
    "exit_price_usd",
    "exit_reason",
    "cost_usd",
    "profit_usd",
)
_DAILY_VALUE_COLUMNS = ("series", "preset_key", "bar_size", "segment", "date", "value_usd")
COVERAGE_COLUMNS = (
    "bar_size",
    "ticker",
    "first_day",
    "last_day",
    "days_with_bars",
    "bars",
    "starts_late",
)

_Holds = dict[tuple[str, str], Comparison]


def build_report(session: Session, run: BacktestRun) -> bytes:
    require_succeeded(run)
    settings = BacktestSettings.model_validate(run.settings)
    combinations = service.combinations(session, [run])[run.id]
    coverage = [Coverage.model_validate(row) for row in run.coverage]
    comparisons = [Comparison.model_validate(row) for row in run.buy_and_hold]
    holds: _Holds = {(row.bar_size, row.segment): row for row in comparisons}

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("report.md", _summary(run, settings, combinations, comparisons, coverage))
        archive.writestr("settings.json", json.dumps(run.settings, indent=2))
        write_csv(archive, "results.csv", _RESULT_COLUMNS, _result_rows(combinations, holds))
        write_csv(archive, "trades.csv", _TRADE_COLUMNS, _trade_rows(session, run))
        write_csv(
            archive,
            "daily_values.csv",
            _DAILY_VALUE_COLUMNS,
            _daily_value_rows(session, run, comparisons),
        )
        write_csv(archive, "data_coverage.csv", COVERAGE_COLUMNS, coverage_rows(coverage))
    return buffer.getvalue()


def require_succeeded(run: BacktestRun) -> None:
    if run.status != BacktestStatus.SUCCEEDED:
        raise BacktestStateError("The report is available once the backtest has succeeded")


def write_csv(
    archive: ZipFile, name: str, columns: Sequence[str], rows: Iterable[Sequence[Any]]
) -> None:
    with (
        archive.open(name, "w") as file,
        TextIOWrapper(file, encoding="utf-8", newline="") as text,
    ):
        writer = csv.writer(text)
        writer.writerow(columns)
        writer.writerows(rows)


def utc(moment: datetime | None) -> str | None:
    return None if moment is None else moment.astimezone(UTC).isoformat()


# CSV rows ------------------------------------------------------------------------------
def _result_rows(
    combinations: Sequence[service.Combination], holds: _Holds
) -> Iterator[Sequence[Any]]:
    for rank, row in enumerate(combinations, start=1):
        for result, excess in (
            (row.selection, row.selection_excess),
            (row.test, row.test_excess),
        ):
            if result is None:
                continue
            hold = holds[result.bar_size, result.segment]
            equal_weight, market = hold.equal_weight, hold.market
            yield (
                rank,
                row.preset_key,
                row.preset_name,
                row.bar_size,
                result.segment,
                result.total_return,
                equal_weight.total_return if equal_weight else None,
                excess,
                market.total_return if market else None,
                result.max_drawdown,
                equal_weight.max_drawdown if equal_weight else None,
                market.max_drawdown if market else None,
                result.closed_trades,
                result.winner_share,
                result.average_trade_bps,
                result.profit_factor,
                result.median_holding_seconds,
                result.time_invested_share,
                result.total_cost,
                result.open_positions,
                utc(result.drawdown_stopped_at),
            )


def _trade_rows(session: Session, run: BacktestRun) -> Iterator[Sequence[Any]]:
    rows = session.execute(
        select(
            BacktestResult.preset_key,
            BacktestResult.bar_size,
            BacktestResult.segment,
            BacktestTrade.ticker,
            BacktestTrade.quantity,
            BacktestTrade.entry_at,
            BacktestTrade.entry_price,
            BacktestTrade.entry_reason,
            BacktestTrade.exit_at,
            BacktestTrade.exit_price,
            BacktestTrade.exit_reason,
            BacktestTrade.cost,
            BacktestTrade.profit,
        )
        .join(BacktestTrade.result)
        .where(BacktestResult.run_id == run.id)
        .order_by(
            BacktestResult.preset_key,
            BacktestResult.bar_size,
            BacktestResult.segment,
            BacktestTrade.entry_at,
            BacktestTrade.id,
        )
        .execution_options(yield_per=5_000)
    )
    for row in rows:
        yield [utc(value) if isinstance(value, datetime) else value for value in row]


def _daily_value_rows(
    session: Session, run: BacktestRun, comparisons: Sequence[Comparison]
) -> Iterator[Sequence[Any]]:
    results = session.execute(
        select(BacktestResult)
        .where(BacktestResult.run_id == run.id)
        .order_by(BacktestResult.preset_key, BacktestResult.bar_size, BacktestResult.segment)
    ).scalars()
    for result in results:
        for day, value in result.daily_values:
            yield ("bot", result.preset_key, result.bar_size, result.segment, day, value)
    for comparison in comparisons:
        for series, hold in (
            ("equal_weight", comparison.equal_weight),
            (MARKET_SYMBOL.lower(), comparison.market),
        ):
            for day, value in hold.daily_values if hold else ():
                yield (series, None, comparison.bar_size, comparison.segment, day, value)


def coverage_rows(coverage: Sequence[Coverage]) -> Iterator[Sequence[Any]]:
    for row in coverage:
        yield (
            row.bar_size,
            row.ticker,
            row.first_day,
            row.last_day,
            row.days,
            row.bars,
            row.starts_late,
        )


# Readable summary ----------------------------------------------------------------------
def coverage_gaps(coverage: Sequence[Coverage]) -> list[str]:
    """One line per stock without bars, or with a later first bar than the period."""
    return [
        f"- {row.ticker} ({row.bar_size}): "
        + ("no bars, left out" if row.missing else f"first bar on {row.first_day}")
        for row in coverage
        if row.missing or row.starts_late
    ] or ["None."]


def _summary(
    run: BacktestRun,
    settings: BacktestSettings,
    combinations: Sequence[service.Combination],
    comparisons: Sequence[Comparison],
    coverage: Sequence[Coverage],
) -> str:
    text = StringIO()

    def write(*lines: str) -> None:
        text.writelines(f"{line}\n" for line in lines)

    sizing = settings.sizing
    write(
        "# Backtest report",
        "",
        f"Run `{run.id}`, started {utc(run.created_at)}, finished {utc(run.finished_at)}.",
        "",
        "## Settings",
        "",
        f"- Period: {settings.start} to {settings.end}",
        *(
            f"- {segment.capitalize()} period: {_days(days)}"
            for segment, days in settings.segments().items()
        ),
        f"- Bar sizes: {', '.join(settings.bar_sizes)}",
        f"- Price feed: {settings.feed.upper()}",
        f"- Starting capital: {settings.initial_capital:,.2f} USD per combination and period",
        f"- Costs per trade side: fee {settings.costs.fee_bps:g} bps, "
        f"slippage {settings.costs.slippage_bps:g} bps",
        f"- Sizing: {sizing.method}, risk {percent(sizing.risk_pct)} per position, "
        f"at most {percent(sizing.max_position_pct)} per position and "
        f"{sizing.max_positions} positions, cash buffer {percent(sizing.cash_buffer_pct)}",
        f"- Stocks ({len(settings.stocks)}): "
        + ", ".join(stock.ticker for stock in settings.stocks),
        "",
        "## Comparison",
        "",
        "Ranked by the return in the selection period. \"vs hold\" is the difference to buying "
        "the same stocks in equal amounts and holding them, in percentage points.",
        "",
        "| # | Preset | Bars | Selection | vs hold | Drawdown | Trades | Winners "
        "| Test | vs hold | Drawdown | Trades | Winners |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    )
    for rank, row in enumerate(combinations, start=1):
        cells = [
            str(rank),
            row.preset_name,
            row.bar_size.value,
            *_figure_cells(row.selection, row.selection_excess),
            *_figure_cells(row.test, row.test_excess),
        ]
        write(f"| {' | '.join(cells)} |")
    write(
        "",
        "## Buy and hold",
        "",
        "| Bars | Period | Same stocks | Drawdown | SPY | Drawdown |",
        "|---|---|---|---|---|---|",
    )
    for comparison in comparisons:
        cells = [
            comparison.bar_size.value,
            comparison.segment.value,
            *_hold_cells(comparison.equal_weight),
            *_hold_cells(comparison.market),
        ]
        write(f"| {' | '.join(cells)} |")
    write("", "## Missing price data", "", *coverage_gaps(coverage))
    write("", "## Limits of these results", "", *(f"- {limit}" for limit in RESULT_LIMITS))
    write(
        "",
        "## Files",
        "",
        "Times are UTC, returns and shares are fractions (0.01 = 1%).",
        "",
        "- `settings.json`: every setting of the run, including the presets' parameters",
        "- `results.csv`: all figures, one row per combination and period",
        "- `trades.csv`: every simulated trade; without an exit it was still open at the end",
        "- `daily_values.csv`: value per trading day of each combination (`bot`) and of "
        "holding the same stocks (`equal_weight`) or SPY (`spy`)",
        "- `data_coverage.csv`: the price bars found per stock",
    )
    return text.getvalue()


def _days(days: tuple[date, date]) -> str:
    return f"{days[0]} to {days[1]}"


def percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2%}"


def _figure_cells(result: BacktestResult | None, excess: float | None) -> list[str]:
    if result is None:
        return ["no data", "", "", "", ""]
    return [
        percent(result.total_return),
        "n/a" if excess is None else f"{excess * 100:+.2f}",
        percent(result.max_drawdown),
        str(result.closed_trades),
        percent(result.winner_share),
    ]


def _hold_cells(hold: HoldFigures | None) -> list[str]:
    return ["n/a", "n/a"] if hold is None else [
        percent(hold.total_return),
        percent(hold.max_drawdown),
    ]
