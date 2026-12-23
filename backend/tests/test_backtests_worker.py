"""The backtest worker and its queue."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, nullcontext
from datetime import date
from queue import Queue
from threading import Event

import pytest
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session
from tests.backtest_fixtures import OTHER_PRESET, PRESET, add_stock, create_run

from cadence.assets.models import Asset
from cadence.backtests import worker
from cadence.backtests.background import BacktestRunner
from cadence.backtests.bars import StubHistoricalBars
from cadence.backtests.constants import BacktestBarSize, BacktestStatus
from cadence.backtests.models import (
    BacktestResult,
    BacktestRun,
    BacktestTrade,
    HistoricalBarDay,
    HistoricalBarRange,
)
from cadence.backtests.service import cancel_run
from cadence.config import settings
from cadence.strategy_bots.constants import MarketDataFeed
from cadence.strategy_bots.strategy import Bar

DAY = BacktestBarSize.ONE_DAY


class _Source(StubHistoricalBars):
    """The stub, with some bars missing and a hook on every request."""

    def __init__(
        self,
        *,
        without: Sequence[str] = (),
        starts: dict[str, date] | None = None,
        on_fetch: Callable[[], object] = lambda: None,
    ) -> None:
        self._without = without
        self._starts = starts or {}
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
            if symbol in self._without:
                continue
            if bar.timestamp.date() >= self._starts.get(symbol, date.min):
                yield symbol, bar


@pytest.fixture(autouse=True)
def stocks(request: pytest.FixtureRequest) -> None:
    if "db_session" in request.fixturenames:
        session: Session = request.getfixturevalue("db_session")
        add_stock(session, "AAPL")
        add_stock(session, "MSFT")


def _execute(session: Session, run: BacktestRun, source: StubHistoricalBars) -> BacktestRun:
    worker.execute_run(session, run.id, source)
    return session.get_one(BacktestRun, run.id, populate_existing=True)


def _results(session: Session, run_id: uuid.UUID) -> list[BacktestResult]:
    query = select(BacktestResult).where(BacktestResult.run_id == run_id)
    return list(session.execute(query).scalars())


# Processing ----------------------------------------------------------------------------
def test_a_run_stores_both_periods_of_every_combination(db_session: Session) -> None:
    run = create_run(
        db_session,
        preset_keys=[PRESET, OTHER_PRESET],
        bar_sizes=[DAY, BacktestBarSize.ONE_HOUR],
        tickers=["AAPL", "MSFT"],
    )
    run = _execute(db_session, run, _Source())

    assert (run.status, run.error, run.step) == ("succeeded", None, None)
    assert (run.combinations_done, run.combinations_total) == (4, 4)
    results = _results(db_session, run.id)
    assert len({(row.preset_key, row.bar_size, row.segment) for row in results}) == 8
    assert sum(row.closed_trades for row in results) > 0
    for row in results:
        assert len(row.trades) == row.closed_trades + row.open_positions
    assert {(row["bar_size"], row["segment"]) for row in run.buy_and_hold} == {
        (size, segment) for size in ("1Day", "1Hour") for segment in ("selection", "test")
    }
    assert all(row["equal_weight"] and row["market"] for row in run.buy_and_hold)


def test_a_stock_without_bars_is_left_out_and_named(db_session: Session) -> None:
    run = create_run(db_session, tickers=["AAPL", "MSFT"])
    run = _execute(db_session, run, _Source(without=["MSFT"]))
    assert run.status == "succeeded"
    assert {row["ticker"]: row["first_day"] for row in run.coverage} == {
        "AAPL": "2025-01-02",
        "MSFT": None,
    }


def test_a_stock_that_starts_later_is_reported_with_its_first_day(db_session: Session) -> None:
    run = create_run(db_session, tickers=["AAPL", "MSFT"])
    run = _execute(db_session, run, _Source(starts={"MSFT": date(2025, 3, 3)}))
    late = {row["ticker"]: (row["starts_late"], row["first_day"]) for row in run.coverage}
    assert late == {"AAPL": (False, "2025-01-02"), "MSFT": (True, "2025-03-03")}


def test_a_period_before_the_first_bar_has_no_result(db_session: Session) -> None:
    run = create_run(db_session)
    run = _execute(db_session, run, _Source(starts={"AAPL": date(2025, 12, 1)}))
    assert run.status == "succeeded"
    assert [row.segment for row in _results(db_session, run.id)] == ["test"]


def test_a_run_without_any_bars_fails_with_the_reason(db_session: Session) -> None:
    run = _execute(db_session, create_run(db_session), _Source(without=["AAPL"]))
    assert run.status == "failed"
    assert run.error == "No stock of this run has any price data in its period"


def test_a_failing_download_is_recorded(db_session: Session) -> None:
    def fail() -> None:
        raise RuntimeError("Alpaca is down")

    run = _execute(db_session, create_run(db_session), _Source(on_fetch=fail))
    assert (run.status, run.error, run.step) == ("failed", "Alpaca is down", None)
    assert run.finished_at is not None


def test_a_run_whose_owner_removed_the_keys_fails(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = create_run(db_session)
    monkeypatch.setattr(settings, "ALPACA_STUB", False)
    worker.execute_run(db_session, run.id)
    db_session.refresh(run)
    assert run.status == "failed"
    assert "Alpaca" in (run.error or "")


def test_a_run_cancelled_while_it_works_stays_cancelled(db_session: Session) -> None:
    run = create_run(db_session)
    source = _Source(on_fetch=lambda: cancel_run(db_session, run.id))
    run = _execute(db_session, run, source)
    assert (run.status, run.combinations_done) == ("cancelled", 0)
    assert _results(db_session, run.id) == []


# Queue ---------------------------------------------------------------------------------
class _FakeProcess:
    def __init__(self) -> None:
        self._ended = Event()
        self._exit_code = 0
        self.terminated = False

    def end(self, exit_code: int = 0) -> None:
        self._exit_code = exit_code
        self._ended.set()

    def wait(self) -> int:
        assert self._ended.wait(timeout=5)
        return self._exit_code

    def terminate(self) -> None:
        self.terminated = True
        self.end(-15)


class _Queue:
    """A runner whose processes the test ends by hand.

    The database session belongs to the runner's thread between ``submit`` and ``finish``.
    """

    def __init__(self, session: Session) -> None:
        self.started: Queue[tuple[uuid.UUID, _FakeProcess]] = Queue()

        def session_factory() -> AbstractContextManager[Session]:
            return nullcontext(session)

        def launch(run_id: uuid.UUID) -> _FakeProcess:
            process = _FakeProcess()
            self.started.put((run_id, process))
            return process

        self.runner = BacktestRunner(session_factory=session_factory, launch=launch)

    def next_started(self) -> tuple[uuid.UUID, _FakeProcess]:
        return self.started.get(timeout=5)

    def finish(self) -> None:
        self.runner._executor.shutdown(wait=True)


def test_a_second_run_waits_until_the_first_has_ended(db_session: Session) -> None:
    first, second = create_run(db_session).id, create_run(db_session).id
    queue = _Queue(db_session)
    queue.runner.submit(first)
    queue.runner.submit(second)

    run_id, process = queue.next_started()
    assert run_id == first
    assert queue.started.empty()
    process.end()
    run_id, process = queue.next_started()
    assert run_id == second
    process.end()
    queue.finish()


def test_a_process_that_dies_fails_its_run(db_session: Session) -> None:
    run = create_run(db_session)
    queue = _Queue(db_session)
    queue.runner.submit(run.id)
    queue.next_started()[1].end(exit_code=-9)
    queue.finish()
    db_session.refresh(run)
    assert run.status == "failed"
    assert "exit code -9" in (run.error or "")


def test_a_process_that_cannot_start_fails_its_run(db_session: Session) -> None:
    def launch(run_id: uuid.UUID) -> _FakeProcess:
        raise OSError("Cannot allocate memory")

    run = create_run(db_session)
    runner = BacktestRunner(session_factory=lambda: nullcontext(db_session), launch=launch)
    runner.submit(run.id)
    runner._executor.shutdown(wait=True)
    db_session.refresh(run)
    assert run.status == "failed"
    assert "Cannot allocate memory" in (run.error or "")


def test_cancelling_ends_the_process_of_that_run_only(db_session: Session) -> None:
    run = create_run(db_session, status=BacktestStatus.QUEUED)
    queue = _Queue(db_session)
    queue.runner.submit(run.id)
    process = queue.next_started()[1]
    queue.runner.cancel(uuid.uuid4())
    assert not process.terminated
    cancel_run(db_session, run.id)
    queue.runner.cancel(run.id)
    queue.finish()
    assert process.terminated
    db_session.refresh(run)
    assert run.status == "cancelled"


def test_a_run_cancelled_in_the_queue_never_starts(db_session: Session) -> None:
    run = create_run(db_session)
    cancel_run(db_session, run.id)
    queue = _Queue(db_session)
    queue.runner.submit(run.id)
    queue.finish()
    assert queue.started.empty()


def test_shutdown_ends_the_process_and_leaves_the_run_to_the_next_start(
    db_session: Session,
) -> None:
    run = create_run(db_session)
    queue = _Queue(db_session)
    queue.runner.submit(run.id)
    process = queue.next_started()[1]
    queue.runner.shutdown()
    queue.finish()
    assert process.terminated
    db_session.refresh(run)
    assert run.status == "queued"


# The real process ----------------------------------------------------------------------
def test_the_worker_process_completes_a_run(test_engine: Engine) -> None:
    with Session(test_engine) as session:
        add_stock(session, "AAPL")
        run_id = create_run(session).id
        session.execute(delete(Asset))
        session.commit()
        try:
            environment = {
                **os.environ,
                "DATABASE_URL": settings.TEST_DATABASE_URL,
                "ALPACA_STUB": "true",
            }
            completed = subprocess.run(
                [sys.executable, "-m", "cadence.backtests.worker", str(run_id)],
                env=environment,
                check=False,
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert completed.returncode == 0, completed.stderr
            run = session.get_one(BacktestRun, run_id, populate_existing=True)
            assert (run.status, run.error) == ("succeeded", None)
            trades = select(BacktestTrade).join(BacktestResult).where(
                BacktestResult.run_id == run_id
            )
            assert session.execute(trades).first() is not None
        finally:
            session.rollback()
            for model in (BacktestRun, HistoricalBarDay, HistoricalBarRange):
                session.execute(delete(model))
            session.commit()
