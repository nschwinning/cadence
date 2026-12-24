"""The worker processing a portfolio backtest."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from datetime import date

import pytest
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session
from tests.portfolio_backtest_fixtures import TICKERS, add_stocks, create_portfolio_run

from cadence.assets.models import Asset
from cadence.backtests import portfolio_service, worker
from cadence.backtests.bars import StubHistoricalBars
from cadence.backtests.calendar import trading_days
from cadence.backtests.constants import BacktestBarSize, PortfolioSeries
from cadence.backtests.models import (
    BacktestRun,
    HistoricalBarDay,
    HistoricalBarRange,
    PortfolioBacktestResult,
)
from cadence.backtests.portfolio_documents import (
    MonthlyRanking,
    OrderRecord,
    PortfolioFigures,
)
from cadence.backtests.service import cancel_run
from cadence.config import settings
from cadence.strategy_bots.constants import MarketDataFeed
from cadence.strategy_bots.strategy import Bar

ALL_SERIES = list(PortfolioSeries)


class _Source(StubHistoricalBars):
    """The stub without the bars of some symbols, and a hook on every request."""

    def __init__(
        self, *, without: Sequence[str] = (), on_fetch: Callable[[], object] = lambda: None
    ) -> None:
        self._without = without
        self._on_fetch = on_fetch

    def fetch(
        self,
        symbols: Sequence[str],
        bar_size: BacktestBarSize,
        feed: MarketDataFeed,
        start: date,
        end: date,
    ) -> Iterator[tuple[str, Bar]]:
        self._on_fetch()
        for symbol, bar in super().fetch(symbols, bar_size, feed, start, end):
            if symbol not in self._without:
                yield symbol, bar


@pytest.fixture(autouse=True)
def stocks(request: pytest.FixtureRequest) -> None:
    if "db_session" in request.fixturenames:
        add_stocks(request.getfixturevalue("db_session"))


def _execute(session: Session, run: BacktestRun, source: StubHistoricalBars) -> BacktestRun:
    worker.execute_run(session, run.id, source)
    return session.get_one(BacktestRun, run.id, populate_existing=True)


def _result_count(session: Session, run: BacktestRun) -> int:
    query = select(func.count()).where(PortfolioBacktestResult.run_id == run.id)
    return session.execute(query).scalar_one()


def test_a_run_stores_all_eight_simulations(db_session: Session) -> None:
    run = _execute(db_session, create_portfolio_run(db_session), _Source())

    assert (run.status, run.error, run.step) == ("succeeded", None, None)
    assert (run.combinations_done, run.combinations_total) == (8, 8)
    results = portfolio_service.results(db_session, run.id)
    assert list(results) == ALL_SERIES
    days = [day.isoformat() for day in trading_days(date(2024, 1, 2), date(2025, 1, 2))]
    for result in results.values():
        assert [day for day, _ in result.daily_values] == days
        figures = PortfolioFigures.model_validate(result.figures)
        assert result.daily_values[-1][1] == pytest.approx(10_000 * (1 + figures.total_return))
        orders = [OrderRecord.model_validate(order) for order in result.orders]
        assert figures.orders == sum(order.price is not None for order in orders) > 0


def test_the_variants_store_a_ranking_of_all_stocks_for_each_decision(
    db_session: Session,
) -> None:
    run = _execute(db_session, create_portfolio_run(db_session), _Source())
    results = portfolio_service.results(db_session, run.id)

    rankings = [
        MonthlyRanking.model_validate(row) for row in results[PortfolioSeries.MAIN].rankings
    ]
    # The last closes of 2023 and of each month of 2024.
    assert [ranking.day for ranking in rankings][:2] == [date(2023, 12, 29), date(2024, 1, 31)]
    assert len(rankings) == 13
    assert all({row.ticker for row in ranking.stocks} == set(TICKERS) for ranking in rankings)
    assert results[PortfolioSeries.EQUAL_WEIGHT].rankings == []
    assert results[PortfolioSeries.SPY].rankings == []


def test_spy_is_compared_but_never_ranked_or_listed_as_a_stock(db_session: Session) -> None:
    run = _execute(db_session, create_portfolio_run(db_session), _Source())
    results = portfolio_service.results(db_session, run.id)

    assert [order["ticker"] for order in results[PortfolioSeries.SPY].orders] == ["SPY"]
    assert "SPY" not in {order["ticker"] for order in results[PortfolioSeries.EQUAL_WEIGHT].orders}
    assert "SPY" not in {row["ticker"] for row in run.coverage}


def test_a_stock_without_bars_is_left_out_and_named(db_session: Session) -> None:
    run = _execute(db_session, create_portfolio_run(db_session), _Source(without=["T00"]))

    assert run.status == "succeeded"
    assert [row["ticker"] for row in run.coverage if row["first_day"] is None] == ["T00"]
    ranking = portfolio_service.results(db_session, run.id)[PortfolioSeries.MAIN].rankings[0]
    assert "T00" not in {row["ticker"] for row in ranking["stocks"]}


@pytest.mark.parametrize(
    ("missing", "reason"),
    [
        (TICKERS, "No stock of this run has any price data in its period"),
        (["SPY"], "SPY has no price on 2024-01-02"),
    ],
)
def test_a_run_without_the_needed_prices_fails_with_the_reason(
    db_session: Session, missing: list[str], reason: str
) -> None:
    run = _execute(db_session, create_portfolio_run(db_session), _Source(without=missing))
    assert (run.status, run.error) == ("failed", reason)
    assert _result_count(db_session, run) == 0


def test_a_run_cancelled_while_it_works_stays_cancelled(db_session: Session) -> None:
    run = create_portfolio_run(db_session)
    run = _execute(db_session, run, _Source(on_fetch=lambda: cancel_run(db_session, run.id)))
    assert (run.status, run.combinations_done) == ("cancelled", 0)
    assert _result_count(db_session, run) == 0


def test_the_worker_process_completes_a_run(test_engine: Engine) -> None:
    with Session(test_engine) as session:
        add_stocks(session)
        run_id = create_portfolio_run(session).id
        session.execute(delete(Asset))
        session.commit()
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "cadence.backtests.worker", str(run_id)],
                env={
                    **os.environ,
                    "DATABASE_URL": settings.TEST_DATABASE_URL,
                    "ALPACA_STUB": "true",
                },
                check=False,
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert completed.returncode == 0, completed.stderr
            run = session.get_one(BacktestRun, run_id, populate_existing=True)
            assert (run.status, run.error) == ("succeeded", None)
            assert _result_count(session, run) == 8
        finally:
            session.rollback()
            for model in (BacktestRun, HistoricalBarDay, HistoricalBarRange):
                session.execute(delete(model))
            session.commit()
