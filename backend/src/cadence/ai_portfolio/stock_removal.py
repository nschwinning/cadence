"""Get rid of removed stocks: every active portfolio sells them, then they are deleted."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.accounts.lookups import session_owner_id
from cadence.ai_portfolio.background import AIPortfolioJobRunner
from cadence.ai_portfolio.constants import MANAGED_STRATEGY_KEYS
from cadence.ai_portfolio.forced_exit import ExitCause, ForcedExit, sell_position
from cadence.ai_portfolio.notifications import _notify_safely, _signed_money
from cadence.assets.category import AssetMembership
from cadence.assets.models import Asset
from cadence.assets.service import delete_asset
from cadence.broker.models import AssetClass
from cadence.broker.symbols import symbol_key
from cadence.credentials.jobs import OwnerJobs
from cadence.notify.base import Notifier
from cadence.orders import journal
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import (
    UNIVERSE_REMOVAL_RUN_TRIGGER,
    UNIVERSE_REMOVAL_SIGNAL_TYPE,
    WATCHLIST_REMOVAL_RUN_TRIGGER,
    WATCHLIST_REMOVAL_SIGNAL_TYPE,
    SessionStatus,
)
from cadence.paper_trading.models import PaperTradingSession

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RemovalList:
    """The list stocks are removed from, and the cause its sales are recorded with."""

    membership: AssetMembership
    cause: ExitCause

    @property
    def name(self) -> str:
        return self.membership.value


FROM_WATCHLIST = RemovalList(
    AssetMembership.WATCHLIST,
    ExitCause(WATCHLIST_REMOVAL_SIGNAL_TYPE, WATCHLIST_REMOVAL_RUN_TRIGGER),
)
FROM_UNIVERSE = RemovalList(
    AssetMembership.UNIVERSE,
    ExitCause(UNIVERSE_REMOVAL_SIGNAL_TYPE, UNIVERSE_REMOVAL_RUN_TRIGGER),
)


def count_holders(session: Session) -> Counter[str]:
    """How many active portfolios hold each stock, by symbol key."""
    return Counter(
        ticker
        for portfolio in _active_portfolios(session)
        for ticker in {symbol_key(ticker) for ticker in _held_tickers(session, portfolio)}
    )


def sell_marked_stocks(
    session: Session, removal: RemovalList, jobs: OwnerJobs, job_runner: AIPortfolioJobRunner
) -> int:
    """Sell every marked stock active portfolios hold; return the number of orders sent.

    A portfolio that cannot sell now keeps the stock until a later call.
    """
    marked = {symbol_key(asset.ticker) for asset in _marked_stocks(session, removal)}
    if not marked:
        return 0
    orders = 0
    for portfolio in _active_portfolios(session):
        portfolio_id = portfolio.id
        try:
            tickers = [
                ticker
                for ticker in _held_tickers(session, portfolio)
                if symbol_key(ticker) in marked
            ]
            if tickers:
                orders += len(_sell(session, removal, portfolio, tickers, jobs, job_runner))
        except Exception:
            session.rollback()
            logger.exception("%s removal failed for session %s", removal.name, portfolio_id)
    return orders


def delete_unused_stocks(
    session: Session, removal: RemovalList, job_runner: AIPortfolioJobRunner
) -> list[str]:
    """Delete the marked stocks nobody holds, orders or could still buy; return their tickers."""
    marked = _marked_stocks(session, removal)
    if not marked:
        return []
    portfolios = _active_portfolios(session)
    if any(job_runner.is_rebalancing(session, portfolio.id) for portfolio in portfolios):
        logger.info("%s removal: a rebalance is running; deleting later", removal.name)
        return []
    in_use = {symbol_key(order.ticker) for order in journal.list_unresolved(session)}
    for portfolio in portfolios:
        in_use.update(map(symbol_key, _held_tickers(session, portfolio)))
    unused = [asset for asset in marked if symbol_key(asset.ticker) not in in_use]
    return [asset.ticker for asset in unused if _delete(session, removal, asset)]


def _marked_stocks(session: Session, removal: RemovalList) -> list[Asset]:
    return list(
        session.scalars(
            select(Asset)
            .where(
                Asset.membership == removal.membership.value,
                Asset.removal_requested_at.is_not(None),
            )
            .order_by(Asset.ticker)
        )
    )


def _held_tickers(session: Session, portfolio: PaperTradingSession) -> list[str]:
    return [
        position.ticker
        for position in paper_service.list_open_positions(session, portfolio.id)
        if position.quantity
    ]


def _active_portfolios(session: Session) -> list[PaperTradingSession]:
    sessions = paper_service.list_sessions(session, status=SessionStatus.ACTIVE, limit=500)
    return [row for row in sessions if row.strategy_key in MANAGED_STRATEGY_KEYS]


def _sell(
    session: Session,
    removal: RemovalList,
    portfolio: PaperTradingSession,
    tickers: Sequence[str],
    jobs: OwnerJobs,
    job_runner: AIPortfolioJobRunner,
) -> list[ForcedExit]:
    if job_runner.is_rebalancing(session, portfolio.id):
        logger.info(
            "%s removal: session %s is rebalancing; selling later", removal.name, portfolio.id
        )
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
                cause=removal.cause,
            )
        except Exception:
            session.rollback()
            logger.exception("%s removal: selling %s failed", removal.name, ticker)
            continue
        if sale is not None:
            sales.append(sale)
    if sales:
        name = portfolio.portfolio_name or portfolio.strategy_key
        _notify_sales(clients.notifier, removal, name, sales)
    return sales


def _notify_sales(
    notifier: Notifier, removal: RemovalList, portfolio_name: str, sales: Sequence[ForcedExit]
) -> None:
    _notify_safely(
        notifier,
        title=f"Cadence: {portfolio_name} {removal.name} removal",
        message="\n".join(
            [
                f"{portfolio_name}: selling stocks removed from the {removal.name}",
                *map(_sale_line, sales),
            ]
        ),
    )


def _sale_line(sale: ForcedExit) -> str:
    if sale.is_pending:
        return f"SELL {sale.shares:g} {sale.ticker} sent, awaiting fill (~${sale.price:,.2f})"
    return (
        f"SELL {sale.shares:g} {sale.ticker} @ ${sale.price:,.2f}, "
        f"realized P&L: {_signed_money(sale.realized_pnl)}"
    )


def _delete(session: Session, removal: RemovalList, asset: Asset) -> bool:
    ticker = asset.ticker
    try:
        return delete_asset(session, asset.id)
    except Exception:
        session.rollback()
        logger.exception("%s removal: deleting %s failed", removal.name, ticker)
        return False
