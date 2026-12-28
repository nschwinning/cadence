"""Get rid of the stocks an update removed: every portfolio sells them, then they are deleted."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from sqlalchemy.orm import Session

from cadence.accounts.lookups import session_owner_id
from cadence.ai_portfolio.background import AIPortfolioJobRunner
from cadence.ai_portfolio.constants import MANAGED_STRATEGY_KEYS
from cadence.ai_portfolio.forced_exit import ExitCause, ForcedExit, sell_position
from cadence.assets.models import Asset
from cadence.assets.service import delete_asset
from cadence.broker.models import AssetClass
from cadence.broker.symbols import symbol_key
from cadence.credentials.jobs import OwnerJobs
from cadence.orders import journal
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import (
    WATCHLIST_REMOVAL_RUN_TRIGGER,
    WATCHLIST_REMOVAL_SIGNAL_TYPE,
    SessionStatus,
)
from cadence.paper_trading.models import PaperTradingSession
from cadence.watchlist.notifications import notify_sales
from cadence.watchlist.service import list_stocks

logger = logging.getLogger(__name__)

_WATCHLIST_REMOVAL = ExitCause(WATCHLIST_REMOVAL_SIGNAL_TYPE, WATCHLIST_REMOVAL_RUN_TRIGGER)


def sell_marked_stocks(
    session: Session, jobs: OwnerJobs, job_runner: AIPortfolioJobRunner
) -> int:
    """Sell every marked stock active portfolios hold; return the number of orders sent.

    A portfolio that cannot sell now keeps the stock until a later call.
    """
    marked = {symbol_key(asset.ticker) for asset in list_stocks(session, marked=True)}
    if not marked:
        return 0
    orders = 0
    for portfolio in _active_portfolios(session):
        portfolio_id = portfolio.id
        try:
            tickers = [
                position.ticker
                for position in paper_service.list_open_positions(session, portfolio_id)
                if position.quantity and symbol_key(position.ticker) in marked
            ]
            if tickers:
                orders += len(_sell(session, portfolio, tickers, jobs, job_runner))
        except Exception:
            session.rollback()
            logger.exception("watchlist removal failed for session %s", portfolio_id)
    return orders


def delete_unused_stocks(session: Session, job_runner: AIPortfolioJobRunner) -> list[str]:
    """Delete the marked stocks nobody holds, orders or could still buy; return their tickers."""
    marked = list_stocks(session, marked=True)
    if not marked:
        return []
    portfolios = _active_portfolios(session)
    if any(job_runner.is_rebalancing(session, portfolio.id) for portfolio in portfolios):
        logger.info("watchlist removal: a rebalance is running; deleting later")
        return []
    in_use = {symbol_key(order.ticker) for order in journal.list_unresolved(session)}
    for portfolio in portfolios:
        in_use.update(
            symbol_key(position.ticker)
            for position in paper_service.list_open_positions(session, portfolio.id)
            if position.quantity
        )
    unused = [asset for asset in marked if symbol_key(asset.ticker) not in in_use]
    return [asset.ticker for asset in unused if _delete(session, asset)]


def _active_portfolios(session: Session) -> list[PaperTradingSession]:
    sessions = paper_service.list_sessions(session, status=SessionStatus.ACTIVE, limit=500)
    return [row for row in sessions if row.strategy_key in MANAGED_STRATEGY_KEYS]


def _sell(
    session: Session,
    portfolio: PaperTradingSession,
    tickers: Sequence[str],
    jobs: OwnerJobs,
    job_runner: AIPortfolioJobRunner,
) -> list[ForcedExit]:
    if job_runner.is_rebalancing(session, portfolio.id):
        logger.info("watchlist removal: session %s is rebalancing; selling later", portfolio.id)
        return []
    clients = jobs.clients(session_owner_id(session, portfolio.id))
    if clients is None or not clients.broker.is_market_open():
        return []

    sales: list[ForcedExit] = []
    for ticker in tickers:
        try:
            sale = sell_position(
                session,
                portfolio,
                ticker,
                AssetClass.EQUITY,
                broker=clients.broker,
                cause=_WATCHLIST_REMOVAL,
            )
        except Exception:
            session.rollback()
            logger.exception("watchlist removal: selling %s failed", ticker)
            continue
        if sale is not None:
            sales.append(sale)
    if sales:
        notify_sales(clients.notifier, portfolio.portfolio_name or portfolio.strategy_key, sales)
    return sales


def _delete(session: Session, asset: Asset) -> bool:
    ticker = asset.ticker
    try:
        return delete_asset(session, asset.id)
    except Exception:
        session.rollback()
        logger.exception("watchlist removal: deleting %s failed", ticker)
        return False
