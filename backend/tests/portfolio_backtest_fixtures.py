"""Shared builders for the portfolio backtest tests."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy.orm import Session
from tests.backtest_fixtures import KEYS, TODAY, add_stock

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.backtests import portfolio_service
from cadence.backtests.constants import BacktestStatus
from cadence.backtests.models import BacktestRun

TICKERS = [f"T{number:02}" for number in range(30)]


def add_stocks(session: Session) -> None:
    """The smallest universe a portfolio backtest accepts."""
    for ticker in TICKERS:
        add_stock(session, ticker)


def portfolio_request(**changes: Any) -> portfolio_service.PortfolioRequest:
    defaults = portfolio_service.default_request(TODAY)
    return portfolio_service.PortfolioRequest(**{**vars(defaults), **changes})


def create_portfolio_run(
    session: Session,
    *,
    owner: uuid.UUID = LEGACY_OWNER_ID,
    status: BacktestStatus = BacktestStatus.QUEUED,
    **changes: Any,
) -> BacktestRun:
    """A run over one year, unless ``changes`` name another period."""
    values = {"start": date(2024, 1, 2), "end": date(2025, 1, 2), **changes}
    run = portfolio_service.create_run(
        session, portfolio_request(**values), owner_user_id=owner, keys=KEYS, today=TODAY
    )
    run.status = status
    session.flush()
    return run
