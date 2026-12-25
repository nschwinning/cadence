"""Shared builders for the portfolio backtest tests."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session
from tests.backtest_fixtures import KEYS, TODAY, add_stock

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.backtests import portfolio_service
from cadence.backtests.constants import BacktestStatus
from cadence.backtests.models import BacktestRun
from cadence.backtests.portfolio_simulator import (
    Choose,
    DailyPrices,
    PortfolioSimulation,
    PortfolioSimulator,
    follow_rules,
    simulate_together,
)
from cadence.paper_trading.constants import RebalanceCadence
from cadence.portfolio_rules.rules import PortfolioDecision, RuleParameters, read_market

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


def simulate_alone(
    prices: DailyPrices,
    first_day: date,
    last_day: date,
    choose: Choose,
    *,
    history: Sequence[date] = (),
    cadence: RebalanceCadence = RebalanceCadence.MONTHLY,
    **options: Any,
) -> PortfolioSimulation:
    """One simulation; without a ``history`` its decisions get no readings."""
    simulator = PortfolioSimulator(prices, first_day, cadence=cadence, choose=choose, **options)
    simulate_together(
        [simulator],
        first_day,
        last_day,
        lambda day: read_market(prices.closes, history, day) if history else {},
    )
    return simulator.result()


@dataclass(frozen=True)
class RulesSimulation:
    simulation: PortfolioSimulation
    decisions: list[tuple[date, PortfolioDecision]]


def simulate_rules(
    prices: DailyPrices,
    parameters: RuleParameters,
    first_day: date,
    last_day: date,
    **options: Any,
) -> RulesSimulation:
    decisions: list[tuple[date, PortfolioDecision]] = []
    choose = follow_rules(
        parameters, prices.closes.keys(), lambda day, decision: decisions.append((day, decision))
    )
    simulation = simulate_alone(prices, first_day, last_day, choose, **options)
    return RulesSimulation(simulation, decisions)
