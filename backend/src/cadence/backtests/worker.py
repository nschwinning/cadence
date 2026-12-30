"""The process that works on one backtest run: ``python -m cadence.backtests.worker <run_id>``.

A process of its own, at low priority, keeps the long calculation from slowing down the
API and the live bots' checks. It reports every step to the run's row and stops as soon as
the run is no longer live, for example because the user cancelled it.
"""

from __future__ import annotations

import logging
import os
import sys
import uuid
from abc import ABC, abstractmethod
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import insert
from sqlalchemy.orm import Session

from cadence.backtests import service
from cadence.backtests.bars import BarStore, HistoricalBars
from cadence.backtests.calendar import MARKET_TIMEZONE, trading_days
from cadence.backtests.constants import (
    EARLIEST_START,
    MARKET_SYMBOL,
    BacktestBarSize,
    BacktestKind,
    BacktestSegment,
    BacktestStatus,
)
from cadence.backtests.documents import (
    BacktestSettings,
    Comparison,
    Coverage,
    HoldFigures,
    PresetSettings,
)
from cadence.backtests.errors import NoPriceDataError
from cadence.backtests.metrics import buy_and_hold, figures
from cadence.backtests.models import (
    BacktestResult,
    BacktestRun,
    BacktestTrade,
    PortfolioBacktestResult,
)
from cadence.backtests.portfolio_documents import OrderRecord, PortfolioSettings
from cadence.backtests.portfolio_figures import portfolio_figures
from cadence.backtests.portfolio_series import simulate_all_series
from cadence.backtests.portfolio_simulator import DailyPrices, Readings
from cadence.backtests.simulator import SimulationConfig, simulate
from cadence.config import settings as app_settings
from cadence.credentials.resolver import KeyResolver, historical_bars_for
from cadence.database import SessionLocal
from cadence.logging_config import configure_logging
from cadence.portfolio_rules.rules import read_market
from cadence.strategy_bots import registry
from cadence.strategy_bots.market_data import lookback_days
from cadence.universe.constants import UNIVERSES

logger = logging.getLogger(__name__)

#: Added to the process's niceness; the API and the live jobs keep the default.
_NICENESS = 15
#: Calendar days of prices before a portfolio run, enough for the rules' window.
_PORTFOLIO_HISTORY_DAYS = 400


class _RunEndedError(Exception):
    """The run was cancelled or deleted while it was being processed."""


def execute_run(
    session: Session, run_id: uuid.UUID, source: HistoricalBars | None = None
) -> None:
    """Process a queued run to its end and record the outcome; never raises.

    ``source`` replaces Alpaca (or its stub) with the owner's keys.
    """
    try:
        run = service.get_run(session, run_id)
        job = _job(session, run)
        job.report(status=BacktestStatus.RUNNING, started_at=datetime.now(UTC))
        job.process(source or historical_bars_for(KeyResolver(session).keys(run.owner_user_id)))
        job.report(status=BacktestStatus.SUCCEEDED, step=None, finished_at=datetime.now(UTC))
        logger.info("backtest %s succeeded", run_id)
    except _RunEndedError:
        logger.info("backtest %s was ended by its user", run_id)
    except Exception as exc:
        logger.exception("backtest %s failed", run_id)
        session.rollback()
        service.update_live_run(
            session,
            run_id,
            status=BacktestStatus.FAILED,
            step=None,
            error=str(exc) or type(exc).__name__,
            finished_at=datetime.now(UTC),
        )
        session.commit()


class _Job[Settings: (BacktestSettings, PortfolioSettings)](ABC):
    """One run in progress: progress reports and the run's price bars."""

    def __init__(self, session: Session, run_id: uuid.UUID, settings: Settings) -> None:
        self._session = session
        self._run_id = run_id
        self._settings: Settings = settings
        self._stock_tickers = {stock.symbol: stock.ticker for stock in settings.stocks}
        self._market_symbol = MARKET_SYMBOL

    @abstractmethod
    def process(self, source: HistoricalBars) -> None:
        """Load the prices, simulate and store the results."""

    def report(self, **values: Any) -> None:
        """Commit ``values`` on the run together with everything written before."""
        if not service.update_live_run(self._session, self._run_id, **values):
            self._session.rollback()
            raise _RunEndedError
        self._session.commit()

    def _store(self, bar_size: BacktestBarSize) -> BarStore:
        return BarStore(self._session, bar_size, self._settings.feed)

    def _load_prices(
        self, source: HistoricalBars, history_starts: dict[BacktestBarSize, date]
    ) -> None:
        """Download what is missing and record each stock's bars, by bar size."""
        coverage: list[Coverage] = []
        for bar_size, start in history_starts.items():
            self._download(source, bar_size, start)
            coverage += self._coverage(bar_size)
        self.report(coverage=[row.model_dump(mode="json") for row in coverage])
        if all(row.missing for row in coverage):
            raise NoPriceDataError("No stock of this run has any price data in its period")

    def _download(self, source: HistoricalBars, bar_size: BacktestBarSize, start: date) -> None:
        self.report(step=f"Checking stored prices ({bar_size})")
        self._store(bar_size).ensure(
            source,
            [*self._stock_tickers, self._market_symbol],
            start,
            self._settings.end,
            on_progress=lambda done, total: self.report(
                step=f"Downloading prices ({bar_size}): request {done + 1} of {total}"
            ),
        )

    def _coverage(self, bar_size: BacktestBarSize) -> list[Coverage]:
        start, end = self._settings.start, self._settings.end
        first_trading_day = trading_days(start, end)[0]
        covered = self._store(bar_size).coverage(list(self._stock_tickers), start, end)
        rows = []
        for symbol, ticker in self._stock_tickers.items():
            first_day, last_day, days, bars = covered.get(symbol, (None, None, 0, 0))
            rows.append(
                Coverage(
                    bar_size=bar_size,
                    ticker=ticker,
                    first_day=first_day,
                    last_day=last_day,
                    days=days,
                    bars=bars,
                    starts_late=first_day is not None and first_day > first_trading_day,
                )
            )
        return rows


class _BotJob(_Job[BacktestSettings]):
    def __init__(self, session: Session, run_id: uuid.UUID, settings: BacktestSettings) -> None:
        super().__init__(session, run_id, settings)
        self._configs = {
            (preset.key, bar_size): _config(settings, preset, bar_size)
            for preset in settings.presets
            for bar_size in settings.bar_sizes
        }

    def process(self, source: HistoricalBars) -> None:
        self._load_prices(
            source,
            {
                bar_size: _history_start(
                    self._settings.start,
                    bar_size,
                    max(
                        config.history_length
                        for (_, size), config in self._configs.items()
                        if size is bar_size
                    ),
                )
                for bar_size in self._settings.bar_sizes
            },
        )
        comparisons: list[Comparison] = []
        done = 0
        for bar_size in self._settings.bar_sizes:
            self.report(step=f"Calculating buy-and-hold ({bar_size})")
            comparisons += self._comparisons(bar_size)
            self.report(buy_and_hold=[row.model_dump(mode="json") for row in comparisons])
            traded = {
                row.segment
                for row in comparisons
                if row.bar_size is bar_size and row.equal_weight is not None
            }
            for preset in self._settings.presets:
                self.report(step=f"Simulating {preset.display_name} ({bar_size})")
                for segment, (first_day, last_day) in self._settings.segments().items():
                    # Without a single bar there is nothing to report, not a return of zero.
                    if segment in traded:
                        self._simulate(preset, bar_size, segment, first_day, last_day)
                done += 1
                self.report(combinations_done=done)

    def _comparisons(self, bar_size: BacktestBarSize) -> list[Comparison]:
        return [
            Comparison(
                bar_size=bar_size,
                segment=segment,
                equal_weight=self._hold(self._stock_tickers, bar_size, first_day, last_day),
                market=self._hold({MARKET_SYMBOL: MARKET_SYMBOL}, bar_size, first_day, last_day),
            )
            for segment, (first_day, last_day) in self._settings.segments().items()
        ]

    def _hold(
        self, tickers: dict[str, str], bar_size: BacktestBarSize, first_day: date, last_day: date
    ) -> HoldFigures | None:
        store = self._store(bar_size)
        held = {
            symbol: tickers[symbol]
            for symbol in store.coverage(list(tickers), first_day, last_day)
        }
        result = buy_and_hold(
            store.read(held, first_day, last_day),
            held.values(),
            bar_size=bar_size,
            capital=self._settings.initial_capital,
            costs=self._settings.costs,
            first_day=first_day,
            last_day=last_day,
        )
        return None if result is None else HoldFigures.model_validate(asdict(result))

    def _simulate(
        self,
        preset: PresetSettings,
        bar_size: BacktestBarSize,
        segment: BacktestSegment,
        first_day: date,
        last_day: date,
    ) -> None:
        config = self._configs[preset.key, bar_size]
        bars = self._store(bar_size).read(
            self._stock_tickers,
            _history_start(first_day, bar_size, config.history_length),
            last_day,
        )
        simulated = simulate(config, bars, first_day, last_day)
        result = BacktestResult(
            run_id=self._run_id,
            preset_key=preset.key,
            bar_size=bar_size,
            segment=segment,
            daily_values=[[day.isoformat(), value] for day, value in simulated.daily_values],
            **asdict(figures(simulated, config.initial_capital)),
        )
        self._session.add(result)
        self._session.flush()
        if simulated.trades:
            self._session.execute(
                insert(BacktestTrade),
                [{"result_id": result.id, **asdict(trade)} for trade in simulated.trades],
            )


class _PortfolioJob(_Job[PortfolioSettings]):
    def process(self, source: HistoricalBars) -> None:
        settings = self._settings
        market_symbol = self._market_symbol = UNIVERSES[settings.universe].fund
        history_start = max(
            settings.start - timedelta(days=_PORTFOLIO_HISTORY_DAYS), EARLIEST_START
        )
        self._load_prices(source, {BacktestBarSize.ONE_DAY: history_start})
        self.report(step="Reading prices")
        prices = self._daily_prices(self._stock_tickers, history_start)
        market_prices = self._daily_prices({market_symbol: market_symbol}, history_start)
        days = trading_days(settings.start, settings.end)
        if days[0] not in market_prices.opens[market_symbol]:
            raise NoPriceDataError(f"{market_symbol} has no price on {days[0]}")

        history = trading_days(history_start, settings.end)

        def read(decision_day: date) -> Readings:
            self.report(step=f"Simulating {decision_day:%Y-%m}")
            return read_market(prices.closes, history, decision_day)

        results = simulate_all_series(settings, prices, market_prices, read)
        for done, (series, result) in enumerate(results.items(), start=1):
            simulation = result.simulation
            figures = portfolio_figures(simulation, settings.initial_capital)
            self._session.add(
                PortfolioBacktestResult(
                    run_id=self._run_id,
                    series=series,
                    figures=figures.model_dump(mode="json"),
                    daily_values=[
                        [day.isoformat(), value] for day, value in simulation.daily_values
                    ],
                    rankings=[row.model_dump(mode="json") for row in result.rankings],
                    orders=[
                        OrderRecord.model_validate(asdict(order)).model_dump(mode="json")
                        for order in simulation.orders
                    ],
                )
            )
            self.report(combinations_done=done)

    def _daily_prices(self, tickers: dict[str, str], start: date) -> DailyPrices:
        opens: dict[str, dict[date, float]] = {ticker: {} for ticker in tickers.values()}
        closes: dict[str, dict[date, float]] = {ticker: {} for ticker in tickers.values()}
        bars = self._store(BacktestBarSize.ONE_DAY).read(tickers, start, self._settings.end)
        for ticker, bar in bars:
            day = bar.timestamp.astimezone(MARKET_TIMEZONE).date()
            opens[ticker][day] = bar.open
            closes[ticker][day] = bar.close
        return DailyPrices(opens=opens, closes=closes)


def _job(session: Session, run: BacktestRun) -> _BotJob | _PortfolioJob:
    if run.kind == BacktestKind.PORTFOLIO:
        return _PortfolioJob(session, run.id, PortfolioSettings.model_validate(run.settings))
    return _BotJob(session, run.id, BacktestSettings.model_validate(run.settings))


def _config(
    settings: BacktestSettings, preset: PresetSettings, bar_size: BacktestBarSize
) -> SimulationConfig:
    registration = registry.get_strategy(preset.strategy_key)
    return SimulationConfig(
        strategy=registration.strategy,
        params=registration.parse_params(preset.strategy_params),
        take_profit_pct=preset.take_profit_pct,
        stop_loss_pct=preset.stop_loss_pct,
        drawdown_stop_pct=preset.drawdown_stop_pct,
        bar_size=bar_size,
        initial_capital=settings.initial_capital,
        costs=settings.costs,
        sizing=settings.sizing,
    )


def _history_start(first_day: date, bar_size: BacktestBarSize, history_length: int) -> date:
    return first_day - timedelta(days=lookback_days(bar_size.value, history_length))


def main() -> None:
    os.nice(_NICENESS)
    configure_logging(app_settings)
    with SessionLocal() as session:
        execute_run(session, uuid.UUID(sys.argv[1]))


if __name__ == "__main__":
    main()
