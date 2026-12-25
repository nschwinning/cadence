"""All simulations of a portfolio backtest over the same made-up prices."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from random import Random

from cadence.backtests.calendar import trading_days
from cadence.backtests.constants import MARKET_SYMBOL, PortfolioSeries
from cadence.backtests.documents import Stock
from cadence.backtests.metrics import Costs
from cadence.backtests.portfolio_documents import OrderRecord, PortfolioSettings
from cadence.backtests.portfolio_series import SeriesResult, simulate_all_series
from cadence.backtests.portfolio_simulator import DailyPrices, TradingLimits
from cadence.broker.models import OrderSide
from cadence.portfolio_rules.rules import VARIANTS, read_market
from cadence.strategy_bots.constants import MarketDataFeed

HISTORY = trading_days(date(2021, 6, 1), date(2023, 6, 30))
START, END = date(2022, 7, 1), date(2023, 6, 30)


def _random_prices() -> tuple[DailyPrices, DailyPrices]:
    """40 stocks that rise and fall at random, one of them with a gap, and SPY."""
    random = Random(20261225)
    opens: dict[str, dict[date, float]] = {}
    closes: dict[str, dict[date, float]] = {}
    for ticker in [*(f"S{index:02}" for index in range(40)), MARKET_SYMBOL]:
        drift = random.uniform(-0.001, 0.003)
        close = random.uniform(20, 400)
        opens[ticker], closes[ticker] = {}, {}
        for day in HISTORY:
            opens[ticker][day] = close * (1 + random.uniform(-0.01, 0.01))
            close *= 1 + drift + random.uniform(-0.03, 0.03)
            closes[ticker][day] = close
    for day in trading_days(date(2023, 1, 31), date(2023, 2, 6)):
        del opens["S07"][day], closes["S07"][day]
    market = DailyPrices(
        opens={MARKET_SYMBOL: opens.pop(MARKET_SYMBOL)},
        closes={MARKET_SYMBOL: closes.pop(MARKET_SYMBOL)},
    )
    return DailyPrices(opens=opens, closes=closes), market


def _run_all(
    prices: DailyPrices, market: DailyPrices, start: date = START, end: date = END
) -> dict[PortfolioSeries, SeriesResult]:
    settings = PortfolioSettings(
        stocks=[Stock(ticker=ticker, symbol=ticker) for ticker in prices.closes],
        start=start,
        end=end,
        initial_capital=10_000.0,
        costs=Costs(fee_bps=1, slippage_bps=3),
        higher_slippage_bps=10.0,
        feed=MarketDataFeed.SIP,
        limits=TradingLimits(cash_reserve=0.015, drift_band=0.02, min_trade_usd=100.0),
        variants=dict(VARIANTS),
        is_default=False,
    )
    return simulate_all_series(
        settings, prices, market, lambda day: read_market(prices.closes, HISTORY, day)
    )


def _fingerprint(result: SeriesResult) -> str:
    """Changes with every stored value: orders with reasons, rankings and daily values."""
    simulation = result.simulation
    document = [
        [OrderRecord.model_validate(vars(order)).model_dump(mode="json")
         for order in simulation.orders],
        [ranking.model_dump(mode="json") for ranking in result.rankings],
        [[day.isoformat(), value] for day, value in simulation.daily_values],
        [simulation.average_positions, simulation.average_cash_share],
        [simulation.traded_value, simulation.total_cost],
    ]
    rounded = json.loads(json.dumps(document), parse_float=lambda text: round(float(text), 6))
    return hashlib.sha256(json.dumps(rounded).encode()).hexdigest()[:16]


def test_the_monthly_series_keep_their_recorded_results() -> None:
    results = _run_all(*_random_prices())

    # Recorded before the weekly and daily schedules were added.
    # Final value, orders and fingerprint.
    recorded = {
        PortfolioSeries.MAIN: (17555.51, 23, "72c28645aaf6b289"),
        PortfolioSeries.BROADER: (18218.36, 33, "ccb8f04cf807967e"),
        PortfolioSeries.SHORTER_LOOKBACK: (16358.16, 34, "99d7ee316dd18740"),
        PortfolioSeries.WITHOUT_INDICATORS: (22072.66, 23, "3bd01739ea443e51"),
        PortfolioSeries.EQUAL_WEIGHT: (14055.61, 472, "d9351126283d14d1"),
        PortfolioSeries.SPY: (9993.69, 1, "e09dbea54225e4d5"),
        PortfolioSeries.MAIN_10BPS: (17525.45, 23, "2d4a0d0392fa1bdd"),
        PortfolioSeries.EQUAL_WEIGHT_10BPS: (14038.82, 472, "499753840a3a9e4c"),
    }
    actual = {
        series: (
            round(results[series].simulation.daily_values[-1][1], 2),
            len(results[series].simulation.orders),
            _fingerprint(results[series]),
        )
        for series in recorded
    }
    assert actual == recorded


def _accelerating(**changes: dict[date, float]) -> tuple[DailyPrices, DailyPrices]:
    """Eight stocks that meet every indicator condition, S7 with the best rank, and SPY."""
    curves = {
        f"S{index}": {
            day: 100.0 + (1 + index) * number**2 / 1000 for number, day in enumerate(HISTORY)
        }
        for index in range(8)
    }
    for ticker, prices in changes.items():
        curves[ticker] = curves[ticker] | prices
    market = {MARKET_SYMBOL: curves["S0"]}
    return DailyPrices(opens=curves, closes=curves), DailyPrices(opens=market, closes=market)


def test_a_trend_break_in_mid_month_is_sold_at_the_next_decision_of_each_schedule() -> None:
    # S7 falls below its averages on Wednesday 15 March 2023.
    fallen = {day: 60.0 for day in HISTORY if day >= date(2023, 3, 15)}
    results = _run_all(*_accelerating(S7=fallen), date(2023, 2, 1), date(2023, 4, 28))

    def sold_on(series: PortfolioSeries) -> list[date]:
        return [
            order.day
            for order in results[series].simulation.orders
            if order.ticker == "S7" and order.side is OrderSide.SELL
        ]

    assert sold_on(PortfolioSeries.MAIN_DAILY) == [date(2023, 3, 16)]
    assert sold_on(PortfolioSeries.MAIN_WEEKLY) == [date(2023, 3, 20)]
    assert sold_on(PortfolioSeries.MAIN) == [date(2023, 4, 3)]


def test_a_daily_decision_without_a_reason_to_trade_places_no_order() -> None:
    results = _run_all(*_accelerating(), date(2023, 3, 1), date(2023, 3, 31))

    orders = results[PortfolioSeries.MAIN_DAILY].simulation.orders
    assert {order.day for order in orders} == {date(2023, 3, 1)}
    assert sorted(order.ticker for order in orders) == ["S3", "S4", "S5", "S6", "S7"]
