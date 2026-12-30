"""Portfolio backtests: defaults, validation, creation and reads.

Cancelling, deleting and listing are the same for both kinds of runs, see :mod:`.service`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.ai_portfolio.params import AIBuildParams
from cadence.assets.category import AssetList, UniverseKey
from cadence.backtests import service
from cadence.backtests.calendar import trading_days
from cadence.backtests.constants import (
    DEFAULT_FEE_BPS,
    DEFAULT_INITIAL_CAPITAL,
    DEFAULT_SLIPPAGE_BPS,
    PORTFOLIO_DEFAULT_FEED,
    PORTFOLIO_EARLIEST_STARTS,
    PORTFOLIO_HIGHER_SLIPPAGE_BPS,
    PORTFOLIO_MIN_CAPITAL,
    PORTFOLIO_MIN_STOCKS,
    BacktestKind,
    PortfolioSeries,
    series_of,
)
from cadence.backtests.errors import InvalidBacktestError
from cadence.backtests.metrics import Costs
from cadence.backtests.models import BacktestRun, PortfolioBacktestResult
from cadence.backtests.portfolio_documents import PortfolioSettings
from cadence.backtests.portfolio_simulator import TradingLimits
from cadence.config import settings
from cadence.credentials.constants import Provider
from cadence.credentials.service import KeySet
from cadence.portfolio_rules.rules import VARIANTS
from cadence.strategy_bots.constants import MarketDataFeed
from cadence.universe.constants import UNIVERSES

#: Longer than any closure of the market.
_MAX_CLOSED_DAYS = 10


@dataclass(frozen=True)
class PortfolioRequest:
    """What a user chose."""

    start: date
    end: date
    initial_capital: float
    costs: Costs
    feed: MarketDataFeed
    universe: UniverseKey = UniverseKey.SP500


def default_request(today: date) -> PortfolioRequest:
    """The settings whose result counts for the decision about live portfolios."""
    yesterday = today - timedelta(days=1)
    return PortfolioRequest(
        start=PORTFOLIO_EARLIEST_STARTS[PORTFOLIO_DEFAULT_FEED],
        end=trading_days(yesterday - timedelta(days=_MAX_CLOSED_DAYS), yesterday)[-1],
        initial_capital=DEFAULT_INITIAL_CAPITAL,
        costs=Costs(fee_bps=DEFAULT_FEE_BPS, slippage_bps=DEFAULT_SLIPPAGE_BPS),
        feed=PORTFOLIO_DEFAULT_FEED,
    )


def create_run(
    session: Session,
    request: PortfolioRequest,
    *,
    owner_user_id: uuid.UUID,
    keys: KeySet,
    today: date | None = None,
) -> BacktestRun:
    """Validate ``request`` and store it as a queued run (not committed)."""
    keys.require(Provider.ALPACA)
    today = today or service.market_today()
    _validate(request, today)
    stocks = service.eligible_stocks(session, [AssetList(request.universe.value)])
    if len(stocks) < PORTFOLIO_MIN_STOCKS:
        raise InvalidBacktestError(
            f"Only {len(stocks)} stocks of the {UNIVERSES[request.universe].name} universe are "
            f"eligible; at least {PORTFOLIO_MIN_STOCKS} are needed"
        )
    run_settings = PortfolioSettings(
        universe=request.universe,
        stocks=stocks,
        start=request.start,
        end=request.end,
        initial_capital=request.initial_capital,
        costs=request.costs,
        higher_slippage_bps=PORTFOLIO_HIGHER_SLIPPAGE_BPS,
        feed=request.feed,
        limits=TradingLimits(
            cash_reserve=settings.REBALANCE_CASH_BUFFER_PCT,
            drift_band=AIBuildParams.churn_drift_band_pct,
            min_trade_usd=AIBuildParams.churn_min_trade_usd,
        ),
        variants=dict(VARIANTS),
        is_default=replace(default_request(today), universe=request.universe) == request,
    )
    return service.queue_run(
        session,
        BacktestKind.PORTFOLIO,
        run_settings,
        owner_user_id=owner_user_id,
        simulations=len(series_of(request.universe)),
    )


def _validate(request: PortfolioRequest, today: date) -> None:
    earliest = PORTFOLIO_EARLIEST_STARTS[request.feed]
    if request.start < earliest:
        raise InvalidBacktestError(
            f"With {request.feed.upper()} prices the period cannot start before {earliest}, "
            "because the rules need a year of earlier prices"
        )
    if request.end >= today:
        raise InvalidBacktestError("The period must end before today")
    if not _covers_a_year(request.start, request.end):
        raise InvalidBacktestError("The period must be at least 12 months long")
    if request.initial_capital < PORTFOLIO_MIN_CAPITAL:
        raise InvalidBacktestError(
            f"The starting capital must be at least {PORTFOLIO_MIN_CAPITAL:,.0f} USD"
        )


def _covers_a_year(start: date, end: date) -> bool:
    after = end + timedelta(days=1)
    return (after.year - 1, after.month, after.day) >= (start.year, start.month, start.day)


def results(
    session: Session, run_id: uuid.UUID
) -> dict[PortfolioSeries, PortfolioBacktestResult]:
    """The stored simulations in their fixed order."""
    rows = session.execute(
        select(PortfolioBacktestResult).where(PortfolioBacktestResult.run_id == run_id)
    ).scalars()
    by_series = {PortfolioSeries(row.series): row for row in rows}
    return {series: by_series[series] for series in PortfolioSeries if series in by_series}
