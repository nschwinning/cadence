"""Backtest figures, buy-and-hold and the split into two periods: hand-calculated cases."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import pytest

from cadence.backtests.calendar import market_time, trading_days
from cadence.backtests.constants import BacktestBarSize
from cadence.backtests.metrics import (
    Costs,
    HoldResult,
    SimulatedTrade,
    SimulationResult,
    buy_and_hold,
    figures,
    rank_key,
    split_trading_days,
)
from cadence.strategy_bots.strategy import Bar

MONDAY, TUESDAY, WEDNESDAY = date(2025, 2, 3), date(2025, 2, 4), date(2025, 2, 5)
ENTRY = datetime(2025, 2, 3, 15, 0, tzinfo=UTC)
FREE = Costs(fee_bps=0, slippage_bps=0)


def _trade(profit: float, held: timedelta | None, *, cost: float = 1.0) -> SimulatedTrade:
    """Ten shares bought at 100."""
    return SimulatedTrade(
        ticker="AAPL",
        quantity=10,
        entry_at=ENTRY,
        entry_price=100.0,
        entry_reason="buy",
        exit_at=None if held is None else ENTRY + held,
        exit_price=None if held is None else 100.0 + profit / 10,
        exit_reason=None if held is None else "sell",
        cost=cost,
        profit=profit,
    )


def _result(*trades: SimulatedTrade, final_value: float = 1_000.0) -> SimulationResult:
    return SimulationResult(
        trades=list(trades),
        daily_values=[],
        final_value=final_value,
        max_drawdown=0.04,
        time_invested_share=0.25,
        drawdown_stopped_at=None,
    )


def _hold(
    *bars: tuple[str, date, float, float],
    tickers: tuple[str, ...] = ("AAPL", "MSFT"),
    costs: Costs = FREE,
) -> HoldResult | None:
    """Daily bars as (ticker, day, open, close), held from Monday to Wednesday with 1,000."""
    return buy_and_hold(
        [
            (
                ticker,
                Bar(
                    market_time(day, time(0, 0)).astimezone(UTC),
                    open_,
                    max(open_, close),
                    min(open_, close),
                    close,
                    1.0,
                ),
            )
            for ticker, day, open_, close in bars
        ],
        tickers,
        bar_size=BacktestBarSize.ONE_DAY,
        capital=1_000.0,
        costs=costs,
        first_day=MONDAY,
        last_day=WEDNESDAY,
    )


def test_figures_of_closed_trades() -> None:
    result = figures(
        _result(
            _trade(30, timedelta(hours=1)),
            _trade(-10, timedelta(hours=2)),
            _trade(-5, timedelta(hours=6), cost=2.5),
            final_value=1_015.0,
        ),
        capital=1_000.0,
    )

    assert result.total_return == pytest.approx(0.015)
    assert result.max_drawdown == 0.04
    assert result.closed_trades == 3
    assert result.winner_share == pytest.approx(1 / 3)
    # +300, -100 and -50 basis points on 1,000 each.
    assert result.average_trade_bps == pytest.approx(50)
    assert result.profit_factor == pytest.approx(2.0)
    assert result.median_holding_seconds == 7_200
    assert result.time_invested_share == 0.25
    assert result.total_cost == pytest.approx(4.5)
    assert result.open_positions == 0


def test_no_trades_leave_the_trade_figures_unavailable() -> None:
    result = figures(_result(), capital=1_000.0)

    assert result.total_return == 0
    assert result.closed_trades == 0
    assert result.total_cost == 0
    assert result.winner_share is None
    assert result.average_trade_bps is None
    assert result.profit_factor is None
    assert result.median_holding_seconds is None


def test_an_open_position_counts_for_the_cost_but_not_as_a_trade() -> None:
    result = figures(
        _result(_trade(20, timedelta(hours=1)), _trade(-50, None)), capital=1_000.0
    )

    assert result.closed_trades == 1
    assert result.open_positions == 1
    assert result.winner_share == 1.0
    assert result.average_trade_bps == pytest.approx(200)
    assert result.total_cost == pytest.approx(2.0)


def test_profit_factor_is_unavailable_without_a_loss() -> None:
    result = figures(_result(_trade(20, timedelta(hours=1))), capital=1_000.0)

    assert result.profit_factor is None


def test_buy_and_hold_splits_the_capital_equally() -> None:
    held = _hold(
        ("AAPL", MONDAY, 100, 110),
        ("MSFT", MONDAY, 50, 50),
        ("AAPL", TUESDAY, 110, 90),
        ("MSFT", TUESDAY, 50, 45),
        ("AAPL", WEDNESDAY, 90, 120),
        ("MSFT", WEDNESDAY, 45, 50),
    )

    # 5 AAPL and 10 MSFT.
    assert held is not None
    assert held.daily_values == [(MONDAY, 1_050.0), (TUESDAY, 900.0), (WEDNESDAY, 1_100.0)]
    assert held.total_return == pytest.approx(0.1)
    assert held.max_drawdown == pytest.approx(150 / 1_050)


def test_buy_and_hold_pays_fee_and_slippage() -> None:
    held = _hold(
        ("AAPL", MONDAY, 100, 100),
        tickers=("AAPL",),
        costs=Costs(fee_bps=10, slippage_bps=20),
    )

    assert held is not None
    assert held.total_return == pytest.approx(1 / (1.001 * 1.002) - 1)


def test_buy_and_hold_keeps_the_part_of_a_late_stock_in_cash() -> None:
    held = _hold(
        ("AAPL", MONDAY, 100, 100),
        ("AAPL", TUESDAY, 100, 120),
        ("MSFT", WEDNESDAY, 50, 60),
    )

    assert held is not None
    assert held.daily_values == [(MONDAY, 1_000.0), (TUESDAY, 1_100.0), (WEDNESDAY, 1_200.0)]


def test_buy_and_hold_buys_at_the_first_open_of_the_period() -> None:
    held = _hold(
        ("AAPL", date(2025, 1, 31), 10, 10),
        ("AAPL", MONDAY, 100, 110),
        tickers=("AAPL",),
    )

    assert held is not None
    assert held.total_return == pytest.approx(0.1)


def test_buy_and_hold_is_unavailable_without_bars() -> None:
    assert _hold(tickers=()) is None


def test_the_test_period_is_the_later_share_of_the_trading_days() -> None:
    days = trading_days(date(2025, 1, 1), date(2025, 12, 31))

    selection, test = split_trading_days(days, 0.3)

    assert selection + test == days
    assert (len(selection), len(test)) == (175, 75)


def test_ranking_puts_the_best_selection_return_first_and_a_missing_one_last() -> None:
    assert sorted([0.01, None, 0.2, -0.3], key=rank_key) == [0.2, 0.01, -0.3, None]
