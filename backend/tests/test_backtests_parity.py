"""The simulator must trade like the live tick when both see the same bars."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from cadence.assets.models import Asset
from cadence.backtests.bars import StubHistoricalBars
from cadence.backtests.calendar import MARKET_TIMEZONE
from cadence.backtests.constants import BacktestBarSize
from cadence.backtests.metrics import Costs, SimulationResult
from cadence.backtests.simulator import SimulationConfig, Sizing, simulate
from cadence.broker import stub
from cadence.broker.stub import StubBroker
from cadence.strategy_bots import registry, service
from cadence.strategy_bots.constants import MarketDataFeed, SizingMethod
from cadence.strategy_bots.market_data import BarsResult
from cadence.strategy_bots.models import BotSession, BotTrade
from cadence.strategy_bots.presets import BotPreset, list_presets
from cadence.strategy_bots.strategy import Bar

TICKERS = ("AAPL", "MSFT", "NVDA")
HISTORY_START, FIRST_DAY, LAST_DAY = date(2025, 1, 13), date(2025, 2, 3), date(2025, 2, 5)
CAPITAL = 50_000.0
FIVE_MINUTES = timedelta(minutes=5)

Series = dict[str, list[Bar]]
#: Side, ticker, quantity, price and reason of one fill.
Fill = tuple[str, str, float, float, str]


class _OpenBroker(StubBroker):
    def is_market_open(self) -> bool:
        return True


class _SeriesMarketData:
    """Serves the bars that had ended at the time of the tick."""

    def __init__(self, series: Series) -> None:
        self._series = series
        self.ended = 0

    def latest_bars(self, symbol: str, timeframe: str, count: int, *, now: datetime) -> BarsResult:
        bars = self._series[symbol][max(0, self.ended - count) : self.ended]
        return BarsResult(bars=bars, as_of=bars[-1].timestamp, fresh=True)


@pytest.fixture(scope="module")
def series() -> Series:
    """Bars that open at the previous close, so a live fill at the close of one bar and a
    simulated fill at the open of the next have the same price."""
    result: Series = {ticker: [] for ticker in TICKERS}
    fetched = StubHistoricalBars().fetch(
        TICKERS, BacktestBarSize.FIVE_MIN, MarketDataFeed.IEX, HISTORY_START, LAST_DAY
    )
    for ticker, bar in fetched:
        previous = result[ticker][-1].close if result[ticker] else bar.open
        result[ticker].append(
            replace(
                bar,
                open=previous,
                high=max(bar.high, previous),
                low=min(bar.low, previous),
                volume=bar.volume * (5 if len(result[ticker]) % 13 == 0 else 1),
            )
        )
    return result


@pytest.fixture
def live_fills() -> Iterator[list[Fill]]:
    """Every live trade in the order the engine books it; the journal's timestamps are equal
    within one database transaction."""
    fills: list[Fill] = []

    def record(_trade: BotTrade, _args: object, values: dict[str, Any]) -> None:
        price = round(values["filled_price"], 6)
        fills.append(
            (values["side"], values["ticker"], values["quantity"], price, values["reason"])
        )

    event.listen(BotTrade, "init", record)
    yield fills
    event.remove(BotTrade, "init", record)


def _live(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, series: Series, preset: BotPreset
) -> BotSession:
    prices: dict[str, float] = {}
    monkeypatch.setattr(stub, "_deterministic_price", lambda symbol: prices[symbol])
    for ticker in TICKERS:
        db_session.add(
            Asset(
                ticker=ticker,
                name=ticker,
                sector="technology",
                category="stock",
                currency="USD",
                is_eligible=True,
                criteria_results=[],
            )
        )
    db_session.flush()
    bot = service.create_bot_session(
        db_session,
        preset_key=preset.key,
        tickers=list(TICKERS),
        initial_capital=CAPITAL,
        benchmark="SP500",
    )
    broker, market_data = _OpenBroker(), _SeriesMarketData(series)
    # The last bar has no next open, so the simulator cannot fill what it triggers.
    for index, bar in enumerate(series[TICKERS[0]][:-1]):
        if bar.timestamp.astimezone(MARKET_TIMEZONE).date() < FIRST_DAY:
            continue
        market_data.ended = index + 1
        prices.update({ticker: bars[index].close for ticker, bars in series.items()})
        service.run_tick(
            db_session, broker=broker, market_data=market_data, now=bar.timestamp + FIVE_MINUTES
        )
        # Every real tick starts with a new session.
        db_session.expire_all()
    return bot


def _simulated(series: Series, preset: BotPreset, bot: BotSession) -> SimulationResult:
    registration = registry.get_strategy(preset.strategy_key.value)
    config = SimulationConfig(
        strategy=registration.strategy,
        params=registration.parse_params(dict(preset.strategy_params)),
        take_profit_pct=preset.take_profit_pct,
        stop_loss_pct=preset.stop_loss_pct,
        drawdown_stop_pct=preset.drawdown_stop_pct,
        bar_size=BacktestBarSize.FIVE_MIN,
        initial_capital=CAPITAL,
        costs=Costs(fee_bps=0, slippage_bps=0),
        sizing=Sizing(
            method=SizingMethod(bot.sizing_method),
            risk_pct=bot.risk_pct,
            atr_period=bot.atr_period,
            atr_k=bot.atr_k,
            max_position_pct=bot.max_position_pct,
            max_positions=bot.max_positions,
            cash_buffer_pct=bot.cash_buffer_pct,
        ),
    )
    bars = sorted(
        ((ticker, bar) for ticker, ticker_bars in series.items() for bar in ticker_bars),
        key=lambda item: (item[1].timestamp, item[0]),
    )
    return simulate(config, bars, FIRST_DAY, LAST_DAY)


def _fills(result: SimulationResult) -> list[Fill]:
    """By time, then sells before buys, then ticker."""
    fills: list[tuple[datetime, Fill]] = []
    for trade in result.trades:
        entry: Fill = ("buy", trade.ticker, trade.quantity, trade.entry_price, trade.entry_reason)
        fills.append((trade.entry_at, entry))
        if trade.exit_at is not None and trade.exit_price is not None:
            leave: Fill = (
                "sell",
                trade.ticker,
                trade.quantity,
                trade.exit_price,
                trade.exit_reason or "",
            )
            fills.append((trade.exit_at, leave))
    ordered = sorted(fills, key=lambda item: (item[0], item[1][0] == "buy", item[1][1]))
    return [
        (side, ticker, quantity, round(price, 6), reason)
        for _, (side, ticker, quantity, price, reason) in ordered
    ]


@pytest.mark.parametrize(
    "preset",
    [preset for preset in list_presets() if preset.is_default],
    ids=lambda preset: preset.key,
)
def test_simulated_trades_match_the_live_tick(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    series: Series,
    live_fills: list[Fill],
    preset: BotPreset,
) -> None:
    bot = _live(db_session, monkeypatch, series, preset)

    simulated = _simulated(series, preset, bot)

    assert live_fills
    assert _fills(simulated) == live_fills
    assert (simulated.drawdown_stopped_at is not None) == (bot.status == "stopped")
