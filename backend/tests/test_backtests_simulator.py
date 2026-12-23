"""The pure backtest simulator: hand-calculated cases and no look-ahead."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time

import pytest

from cadence.backtests.bars import StubHistoricalBars
from cadence.backtests.calendar import bar_times, market_time, trading_days
from cadence.backtests.constants import BacktestBarSize
from cadence.backtests.metrics import Costs, SimulatedTrade, SimulationResult
from cadence.backtests.simulator import SimulationConfig, Sizing, simulate
from cadence.strategy_bots import registry
from cadence.strategy_bots.constants import MarketDataFeed, SizingMethod
from cadence.strategy_bots.presets import BotPreset, list_presets
from cadence.strategy_bots.strategy import Bar, PositionView, Signal, StrategyParams

MONDAY = date(2025, 2, 3)
FRIDAY = date(2025, 2, 7)
FREE = Costs(fee_bps=0, slippage_bps=0)
ALL_IN = Sizing(
    method=SizingMethod.ALL_IN,
    risk_pct=0.01,
    atr_period=1,
    atr_k=2.0,
    max_position_pct=1.0,
    max_positions=10,
    cash_buffer_pct=0.0,
)

#: The scripted strategy reads its signal from the bar's volume.
HOLD, BUY, SELL = 0.0, 1.0, 2.0


class _NoParams(StrategyParams):
    @property
    def required_history(self) -> int:
        return 1


class _ScriptedStrategy:
    def evaluate(
        self, bars: Sequence[Bar], position: PositionView | None, params: StrategyParams
    ) -> Signal:
        if position is None and bars[-1].volume == BUY:
            return Signal.enter_long("scripted buy")
        if position is not None and bars[-1].volume == SELL:
            return Signal.exit("scripted sell")
        return Signal.hold("hold")


CONFIG = SimulationConfig(
    strategy=_ScriptedStrategy(),
    params=_NoParams(),
    take_profit_pct=None,
    stop_loss_pct=None,
    drawdown_stop_pct=0.9,
    bar_size=BacktestBarSize.FIVE_MIN,
    initial_capital=1_000.0,
    costs=FREE,
    sizing=ALL_IN,
)
DAILY = replace(CONFIG, bar_size=BacktestBarSize.ONE_DAY)


def _bar(at: datetime, open_: float, close: float, signal: float = HOLD) -> Bar:
    return Bar(at.astimezone(UTC), open_, max(open_, close), min(open_, close), close, signal)


def _at(hour: int, minute: int, day: date = MONDAY) -> datetime:
    return market_time(day, time(hour, minute))


def _day_bar(
    day: date, open_: float, high: float, low: float, close: float, signal: float = HOLD
) -> Bar:
    return Bar(market_time(day, time(0, 0)).astimezone(UTC), open_, high, low, close, signal)


def _run(config: SimulationConfig, *bars: tuple[str, Bar]) -> SimulationResult:
    ordered = sorted(bars, key=lambda item: (item[1].timestamp, item[0]))
    return simulate(config, ordered, MONDAY, FRIDAY)


# Fills and hours -----------------------------------------------------------------------
def test_buy_fills_at_the_next_open_plus_slippage() -> None:
    config = replace(CONFIG, costs=Costs(fee_bps=0, slippage_bps=3))

    result = _run(
        config,
        ("AAPL", _bar(_at(10, 0), 90, 90, BUY)),
        ("AAPL", _bar(_at(10, 5), 100, 105)),
    )

    (trade,) = result.trades
    assert trade.entry_at == _at(10, 5)
    assert trade.entry_price == pytest.approx(100.03)
    assert trade.entry_reason == "scripted buy"


def test_signal_on_the_last_bar_opens_no_trade() -> None:
    result = _run(CONFIG, ("AAPL", _bar(_at(10, 0), 100, 100, BUY)))

    assert result.trades == []
    assert result.final_value == 1_000.0


def test_signal_on_a_days_last_bar_fills_at_the_next_days_regular_open() -> None:
    tuesday = date(2025, 2, 4)

    result = _run(
        CONFIG,
        ("AAPL", _bar(_at(15, 55), 100, 100, BUY)),
        ("AAPL", _bar(_at(16, 5), 101, 101)),
        ("AAPL", _bar(_at(9, 25, tuesday), 102, 102)),
        ("AAPL", _bar(_at(9, 30, tuesday), 103, 103)),
    )

    assert [(t.entry_at, t.entry_price) for t in result.trades] == [(_at(9, 30, tuesday), 103)]


def test_bars_outside_regular_hours_trigger_no_decision() -> None:
    result = _run(
        CONFIG,
        ("AAPL", _bar(_at(8, 0), 100, 100, BUY)),
        ("AAPL", _bar(_at(9, 30), 100, 100)),
    )

    assert result.trades == []


def test_first_hourly_bar_counts_and_opens_at_the_market_open() -> None:
    config = replace(CONFIG, bar_size=BacktestBarSize.ONE_HOUR)
    tuesday = date(2025, 2, 4)

    result = _run(
        config,
        ("AAPL", _bar(_at(15, 0), 100, 100, BUY)),
        ("AAPL", _bar(_at(9, 0, tuesday), 100, 100)),
    )

    assert result.trades[0].entry_at == _at(9, 30, tuesday)


def test_bars_before_the_first_day_are_history_only() -> None:
    friday_before = date(2025, 1, 31)

    result = _run(
        DAILY,
        ("AAPL", _day_bar(friday_before, 100, 100, 100, 100, BUY)),
        ("AAPL", _day_bar(MONDAY, 100, 100, 100, 100)),
    )

    assert result.trades == []


def test_a_stock_without_a_bar_waits_for_its_own_next_bar() -> None:
    result = _run(
        CONFIG,
        ("AAPL", _bar(_at(10, 0), 100, 100, BUY)),
        ("MSFT", _bar(_at(10, 5), 50, 50)),
        ("AAPL", _bar(_at(10, 10), 110, 110)),
    )

    assert [(t.ticker, t.entry_at) for t in result.trades] == [("AAPL", _at(10, 10))]


# Money ---------------------------------------------------------------------------------
def test_round_trip_result_and_costs() -> None:
    config = replace(CONFIG, costs=Costs(fee_bps=10, slippage_bps=100))

    result = _run(
        config,
        ("AAPL", _bar(_at(10, 0), 100, 100, BUY)),
        ("AAPL", _bar(_at(10, 5), 100, 100, SELL)),
        ("AAPL", _bar(_at(10, 10), 120, 120)),
    )

    # 9 shares: bought at 101 (fee 0.909), sold at 118.80 (fee 1.0692).
    (trade,) = result.trades
    assert trade.quantity == 9
    assert trade.exit_price == pytest.approx(118.8)
    assert trade.profit == pytest.approx(9 * (118.8 - 101) - 0.909 - 1.0692)
    assert trade.cost == pytest.approx(9 * 1 + 9 * 1.2 + 0.909 + 1.0692)
    assert result.final_value == pytest.approx(1_000 + trade.profit)


def test_buy_is_reduced_to_what_the_cash_still_covers_after_a_gap_up() -> None:
    result = _run(
        CONFIG,
        ("AAPL", _bar(_at(10, 0), 100, 100, BUY)),
        ("AAPL", _bar(_at(10, 5), 130, 130)),
    )

    assert result.trades[0].quantity == 7


def test_open_position_is_valued_at_the_last_close_and_marked_open() -> None:
    result = _run(
        CONFIG,
        ("AAPL", _bar(_at(10, 0), 100, 100, BUY)),
        ("AAPL", _bar(_at(10, 5), 100, 104)),
    )

    (trade,) = result.trades
    assert (trade.exit_at, trade.exit_price, trade.exit_reason) == (None, None, None)
    assert trade.profit == pytest.approx(40)
    assert result.final_value == pytest.approx(1_040)


def test_capital_goes_to_the_first_stocks_in_alphabetical_order() -> None:
    sizing = replace(ALL_IN, max_position_pct=0.5)
    tickers = ("CCC", "AAA", "BBB")

    result = _run(
        replace(CONFIG, sizing=sizing),
        *[(ticker, _bar(_at(10, 0), 100, 100, BUY)) for ticker in tickers],
        *[(ticker, _bar(_at(10, 5), 100, 100)) for ticker in tickers],
    )

    assert [(t.ticker, t.quantity) for t in result.trades] == [("AAA", 5), ("BBB", 5)]


def test_an_exit_frees_its_capital_for_an_entry_of_the_same_moment() -> None:
    result = _run(
        CONFIG,
        ("ZZZ", _bar(_at(10, 0), 100, 100, BUY)),
        ("ZZZ", _bar(_at(10, 5), 100, 100, SELL)),
        ("AAA", _bar(_at(10, 5), 50, 50, BUY)),
        ("ZZZ", _bar(_at(10, 10), 100, 100)),
        ("AAA", _bar(_at(10, 10), 50, 50)),
    )

    assert [(t.ticker, t.quantity, t.exit_at) for t in result.trades] == [
        ("ZZZ", 10, _at(10, 10)),
        ("AAA", 20, None),
    ]


def test_atr_sizing_and_position_limit_follow_the_live_rules() -> None:
    sizing = Sizing(SizingMethod.ATR_RISK, 0.01, 1, 2.0, 1.0, 1, 0.0)
    before = [
        (ticker, Bar(_at(9, 55).astimezone(UTC), 100, 101, 100, 100, HOLD))
        for ticker in ("AAA", "BBB")
    ]
    signal = [
        (ticker, Bar(_at(10, 0).astimezone(UTC), 100, 102, 100, 100, BUY))
        for ticker in ("AAA", "BBB")
    ]

    result = _run(
        replace(CONFIG, initial_capital=10_000.0, sizing=sizing),
        *before,
        *signal,
        ("AAA", _bar(_at(10, 5), 100, 100)),
        ("BBB", _bar(_at(10, 5), 100, 100)),
    )

    # 1% of 10,000 risked over twice an ATR of 2 gives 25 shares; one position at most.
    assert [(t.ticker, t.quantity) for t in result.trades] == [("AAA", 25)]


# Take-profit and stop-loss -------------------------------------------------------------
def test_five_minute_stop_loss_is_decided_on_the_close_and_fills_at_the_next_open() -> None:
    config = replace(CONFIG, stop_loss_pct=0.02)

    result = _run(
        config,
        ("AAPL", _bar(_at(10, 0), 100, 100, BUY)),
        ("AAPL", Bar(_at(10, 5).astimezone(UTC), 100, 100, 95, 99, HOLD)),
        ("AAPL", _bar(_at(10, 10), 99, 97)),
        ("AAPL", _bar(_at(10, 15), 96, 96)),
    )

    (trade,) = result.trades
    assert (trade.exit_reason, trade.exit_at, trade.exit_price) == (
        "stop_loss",
        _at(10, 15),
        96,
    )


def _daily_exit(config: SimulationConfig, *later: tuple[float, float, float, float]) -> SimulatedTrade:
    """Buy at 100 on Tuesday, then add the given open/high/low/close days."""
    days = trading_days(MONDAY, FRIDAY)
    bars = [
        ("AAPL", _day_bar(days[0], 100, 100, 100, 100, BUY)),
        ("AAPL", _day_bar(days[1], 100, 100, 99.5, 100)),
        *[("AAPL", _day_bar(day, *prices)) for day, prices in zip(days[2:], later, strict=False)],
    ]
    (trade,) = _run(config, *bars).trades
    return trade


def test_daily_stop_loss_fills_at_the_threshold_less_slippage() -> None:
    config = replace(DAILY, stop_loss_pct=0.02)
    slipping = replace(config, costs=Costs(fee_bps=0, slippage_bps=3))

    trade = _daily_exit(config, (99, 99.5, 97, 98.5))
    with_slippage = _daily_exit(slipping, (99, 99.5, 97, 98.5))

    assert (trade.exit_reason, trade.exit_price) == ("stop_loss", 98)
    assert trade.exit_at == _at(16, 0, date(2025, 2, 5))
    assert with_slippage.exit_price == pytest.approx(100.03 * 0.98 * 0.9997)


def test_daily_gap_below_the_stop_loss_fills_at_the_open() -> None:
    trade = _daily_exit(replace(DAILY, stop_loss_pct=0.02), (95, 97, 94, 96))

    assert (trade.exit_reason, trade.exit_price) == ("stop_loss", 95)
    assert trade.exit_at == _at(9, 30, date(2025, 2, 5))


def test_daily_take_profit_fills_at_the_threshold_or_at_a_higher_open() -> None:
    config = replace(DAILY, take_profit_pct=0.05)

    assert _daily_exit(config, (101, 106, 100, 102)).exit_price == pytest.approx(105)
    assert _daily_exit(config, (108, 109, 107, 108)).exit_price == 108


def test_stop_loss_applies_when_one_bar_reaches_both_thresholds() -> None:
    config = replace(DAILY, take_profit_pct=0.05, stop_loss_pct=0.02)

    trade = _daily_exit(config, (100, 106, 97, 104))

    assert (trade.exit_reason, trade.exit_price) == ("stop_loss", 98)


def test_stop_loss_also_covers_the_bar_of_the_entry() -> None:
    result = _run(
        replace(DAILY, stop_loss_pct=0.02),
        ("AAPL", _day_bar(MONDAY, 100, 100, 100, 100, BUY)),
        ("AAPL", _day_bar(date(2025, 2, 4), 100, 101, 97, 100)),
    )

    assert result.trades[0].exit_price == 98


# Drawdown ------------------------------------------------------------------------------
def test_drawdown_stop_sells_everything_and_ends_trading() -> None:
    tuesday = date(2025, 2, 4)

    result = _run(
        replace(CONFIG, drawdown_stop_pct=0.05),
        ("AAPL", _bar(_at(10, 0), 100, 100, BUY)),
        ("AAPL", _bar(_at(10, 5), 100, 95)),
        ("AAPL", _bar(_at(10, 10), 94, 94, BUY)),
        ("AAPL", _bar(_at(9, 30, tuesday), 200, 200, BUY)),
        ("AAPL", _bar(_at(9, 35, tuesday), 200, 200)),
    )

    (trade,) = result.trades
    assert result.drawdown_stopped_at == _at(10, 10)
    assert (trade.exit_reason, trade.exit_price) == ("drawdown_kill_switch", 94)
    assert [value for _, value in result.daily_values] == [940.0] * 5
    assert result.max_drawdown == pytest.approx(0.06)


def test_drawdown_stop_cancels_buys_that_still_wait_for_their_open() -> None:
    result = _run(
        replace(CONFIG, drawdown_stop_pct=0.05, sizing=replace(ALL_IN, max_position_pct=0.5)),
        ("AAA", _bar(_at(10, 0), 100, 100, BUY)),
        ("AAA", _bar(_at(10, 5), 100, 100)),
        ("BBB", _bar(_at(10, 5), 100, 100, BUY)),
        ("AAA", _bar(_at(10, 10), 100, 85)),
        ("AAA", _bar(_at(10, 15), 85, 85)),
        ("BBB", _bar(_at(10, 15), 100, 100)),
    )

    assert [t.ticker for t in result.trades] == ["AAA"]


def test_time_invested_and_daily_values() -> None:
    result = _run(
        DAILY,
        ("AAPL", _day_bar(MONDAY, 100, 100, 100, 100, BUY)),
        ("AAPL", _day_bar(date(2025, 2, 4), 100, 110, 100, 110)),
        ("AAPL", _day_bar(date(2025, 2, 5), 110, 110, 110, 110, SELL)),
        ("AAPL", _day_bar(date(2025, 2, 6), 120, 120, 120, 120)),
    )

    assert result.time_invested_share == 0.5
    assert [value for _, value in result.daily_values] == [1000, 1100, 1100, 1200, 1200]


# No look-ahead -------------------------------------------------------------------------
class _RecordingStrategy:
    """Passes calls on and keeps each signal with the end of the window it saw."""

    def __init__(self, preset: BotPreset) -> None:
        self._strategy = registry.get_strategy(preset.strategy_key.value).strategy
        self.signals: list[tuple[datetime, bool, Signal]] = []

    def evaluate(
        self, bars: Sequence[Bar], position: PositionView | None, params: StrategyParams
    ) -> Signal:
        signal = self._strategy.evaluate(bars, position, params)
        self.signals.append((bars[-1].timestamp, position is not None, signal))
        return signal


_PERIODS = {
    BacktestBarSize.FIVE_MIN: (date(2025, 2, 3), date(2025, 2, 21)),
    BacktestBarSize.ONE_HOUR: (date(2024, 10, 1), date(2025, 2, 21)),
    BacktestBarSize.ONE_DAY: (date(2022, 1, 3), date(2025, 2, 21)),
}


@pytest.fixture(scope="module")
def price_series() -> dict[BacktestBarSize, list[tuple[str, Bar]]]:
    stub = StubHistoricalBars()
    return {
        size: sorted(
            stub.fetch(["AAPL", "MSFT"], size, MarketDataFeed.IEX, *period),
            key=lambda item: (item[1].timestamp, item[0]),
        )
        for size, period in _PERIODS.items()
    }


@pytest.mark.parametrize("bar_size", list(BacktestBarSize))
@pytest.mark.parametrize("preset", list_presets(), ids=lambda preset: preset.key)
def test_later_bars_never_change_an_earlier_decision(
    preset: BotPreset,
    bar_size: BacktestBarSize,
    price_series: dict[BacktestBarSize, list[tuple[str, Bar]]],
) -> None:
    bars = price_series[bar_size]
    first_day, last_day = _PERIODS[bar_size]
    cut = bars[len(bars) * 3 // 4][1].timestamp
    noise = random.Random(1)

    def altered(bar: Bar) -> Bar:
        factor = noise.uniform(0.5, 2.0)
        return replace(
            bar,
            open=bar.open * factor,
            high=bar.high * factor,
            low=bar.low * factor,
            close=bar.close * factor,
        )

    changed = [(t, bar if bar.timestamp <= cut else altered(bar)) for t, bar in bars]
    _, decided_until = bar_times(bar_size, cut)

    def decisions(series: list[tuple[str, Bar]]) -> tuple[object, object]:
        strategy = _RecordingStrategy(preset)
        config = SimulationConfig(
            strategy=strategy,
            params=registry.get_strategy(preset.strategy_key.value).parse_params(
                dict(preset.strategy_params)
            ),
            take_profit_pct=preset.take_profit_pct,
            stop_loss_pct=preset.stop_loss_pct,
            drawdown_stop_pct=0.9,
            bar_size=bar_size,
            initial_capital=100_000.0,
            costs=FREE,
            sizing=Sizing(SizingMethod.ATR_RISK, 0.01, 14, 2.0, 0.25, 10, 0.02),
        )
        trades = simulate(config, series, first_day, last_day).trades
        fills = [
            (t.ticker, t.quantity, t.entry_at, t.entry_price, t.entry_reason)
            for t in trades
            if t.entry_at < decided_until
        ] + [
            (t.ticker, t.quantity, t.exit_at, t.exit_price, t.exit_reason)
            for t in trades
            if t.exit_at is not None and t.exit_at < decided_until
        ]
        return [s for s in strategy.signals if s[0] <= cut], sorted(fills, key=str)

    assert decisions(bars) == decisions(changed)
