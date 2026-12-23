"""Domain errors for backtests. The router maps each to an HTTP status."""

from __future__ import annotations


class BacktestError(Exception):
    """Base class for every backtest domain error."""


class BacktestNotFoundError(BacktestError):
    """No run (or result of that run) with the requested id exists (404)."""


class InvalidBacktestError(BacktestError):
    """The requested run breaks a rule or limit (422)."""


class BacktestStateError(BacktestError):
    """The run's status does not allow the operation (409)."""


class NoPriceDataError(BacktestError):
    """No stock of the run has any bar in its period; the run fails with this message."""
