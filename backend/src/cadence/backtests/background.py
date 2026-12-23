"""The queue of backtest runs: one worker process at a time, in the order of the starts.

The endpoint commits a queued run and submits its id. A single thread starts the worker
process (:mod:`.worker`) and waits for it. Runs left unfinished by a restart are failed at
startup (:func:`cleanup_orphaned_runs_on_startup`).
"""

from __future__ import annotations

import logging
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime
from threading import Lock
from typing import Protocol

from sqlalchemy.orm import Session

from cadence.backtests import service
from cadence.backtests.constants import BacktestStatus
from cadence.backtests.models import BacktestRun
from cadence.database import SessionLocal
from cadence.logging_config import submit_logged

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractContextManager[Session]]


class WorkerProcess(Protocol):
    def wait(self) -> int: ...

    def terminate(self) -> None: ...


@contextmanager
def _open_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def _launch(run_id: uuid.UUID) -> WorkerProcess:
    return subprocess.Popen([sys.executable, "-m", "cadence.backtests.worker", str(run_id)])


class BacktestRunner:
    """Owns the waiting thread and the worker process it is waiting for."""

    def __init__(
        self,
        session_factory: SessionFactory = _open_session,
        launch: Callable[[uuid.UUID], WorkerProcess] = _launch,
        executor: Executor | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._launch = launch
        self._executor = executor or ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="cadence-backtest"
        )
        self._lock = Lock()
        self._current: tuple[uuid.UUID, WorkerProcess] | None = None
        self._stopping = False

    def submit(self, run_id: uuid.UUID) -> None:
        """Process a committed, queued run once the runs before it have ended."""
        submit_logged(self._executor, logger, f"backtest {run_id}", self._job, run_id)

    def cancel(self, run_id: uuid.UUID) -> None:
        """End the process of a run already marked as cancelled, if it has one."""
        with self._lock:
            if self._current is not None and self._current[0] == run_id:
                self._current[1].terminate()

    def shutdown(self) -> None:
        """End the current process and drop the queue; the next start fails those runs."""
        with self._lock:
            self._stopping = True
            if self._current is not None:
                self._current[1].terminate()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _job(self, run_id: uuid.UUID) -> None:
        with self._session_factory() as session:
            run = session.get(BacktestRun, run_id)
            if run is None or run.status != BacktestStatus.QUEUED:
                return
        with self._lock:
            if self._stopping:
                return
            try:
                process = self._launch(run_id)
            except OSError as exc:
                self._fail_if_live(run_id, f"The worker process could not start: {exc}")
                return
            self._current = (run_id, process)
        exit_code = process.wait()
        with self._lock:
            self._current = None
            if self._stopping:
                return
        self._fail_if_live(
            run_id, f"The worker process ended unexpectedly (exit code {exit_code})"
        )

    def _fail_if_live(self, run_id: uuid.UUID, reason: str) -> None:
        """Does nothing when the worker has recorded an outcome or the user cancelled."""
        with self._session_factory() as session:
            if service.update_live_run(
                session,
                run_id,
                status=BacktestStatus.FAILED,
                step=None,
                error=reason,
                finished_at=datetime.now(UTC),
            ):
                logger.error("backtest %s failed: %s", run_id, reason)
            session.commit()


_runner: BacktestRunner | None = None


def get_backtest_runner() -> BacktestRunner:
    """The process-wide runner (a FastAPI dependency; tests override it)."""
    global _runner
    if _runner is None:
        _runner = BacktestRunner()
    return _runner


def shutdown_backtest_runner() -> None:
    """End the process-wide runner, if it was ever used."""
    global _runner
    if _runner is not None:
        _runner.shutdown()
        _runner = None


def cleanup_orphaned_runs_on_startup() -> int:
    """Fail any runs a previous process left queued or running."""
    with _open_session() as session:
        return service.fail_orphaned_runs(session)
