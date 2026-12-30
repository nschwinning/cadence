"""Get rid of removed stocks: portfolios that no longer keep them sell, then they leave the list."""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.accounts.lookups import session_owner_id
from cadence.ai_portfolio._helpers import lists_of
from cadence.ai_portfolio.background import AIPortfolioJobRunner
from cadence.ai_portfolio.constants import MANAGED_STRATEGY_KEYS
from cadence.ai_portfolio.forced_exit import ExitCause, ForcedExit, sell_position
from cadence.ai_portfolio.notifications import _notify_safely, _signed_money
from cadence.assets.category import AssetList, UniverseKey
from cadence.assets.lists import is_kept
from cadence.assets.models import Asset, AssetListEntry
from cadence.assets.service import delete_asset
from cadence.broker.models import AssetClass
from cadence.broker.symbols import symbol_key
from cadence.credentials.jobs import OwnerJobs
from cadence.notify.base import Notifier
from cadence.orders import journal
from cadence.orders.models import OrderOwnerKind
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import (
    UNIVERSE_REMOVAL_RUN_TRIGGER,
    UNIVERSE_REMOVAL_SIGNAL_TYPE,
    WATCHLIST_REMOVAL_RUN_TRIGGER,
    WATCHLIST_REMOVAL_SIGNAL_TYPE,
    SessionStatus,
)
from cadence.paper_trading.models import PaperTradingSession
from cadence.universe.constants import UNIVERSES

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RemovalList:
    """The list stocks are removed from, and the cause its sales are recorded with."""

    asset_list: AssetList
    name: str
    cause: ExitCause


FROM_WATCHLIST = RemovalList(
    AssetList.WATCHLIST,
    "watchlist",
    ExitCause(WATCHLIST_REMOVAL_SIGNAL_TYPE, WATCHLIST_REMOVAL_RUN_TRIGGER),
)
FROM_UNIVERSES: dict[UniverseKey, RemovalList] = {
    universe.key: RemovalList(
        AssetList(universe.key.value),
        f"{universe.name} universe",
        ExitCause(UNIVERSE_REMOVAL_SIGNAL_TYPE, UNIVERSE_REMOVAL_RUN_TRIGGER),
    )
    for universe in UNIVERSES.values()
}


def count_sellers(
    session: Session, leaves: AssetList, *, joins: AssetList | None = None
) -> Counter[str]:
    """How many active portfolios would have to sell each stock of ``leaves`` if it left.

    ``joins`` is the list the stocks move to, if any. The keys are symbol keys.
    """
    assets = _by_symbol_key(
        session.scalars(select(Asset).join(AssetListEntry).where(AssetListEntry.list == leaves.value))
    )
    sellers: Counter[str] = Counter()
    for portfolio in _active_portfolios(session):
        own_lists = lists_of(portfolio)
        if joins in own_lists:
            continue
        remaining = [asset_list for asset_list in own_lists if asset_list is not leaves]
        sellers.update(
            key
            for key in set(map(symbol_key, _held_tickers(session, portfolio)))
            if key in assets and not is_kept(assets[key], remaining)
        )
    return sellers


def sell_marked_stocks(
    session: Session, removal: RemovalList, jobs: OwnerJobs, job_runner: AIPortfolioJobRunner
) -> int:
    """Sell the marked stocks in every active portfolio whose own lists do not keep them.

    Return the number of orders sent.

    A portfolio that cannot sell now keeps the stock until a later call.
    """
    marked = _by_symbol_key(_marked_stocks(session, removal))
    if not marked:
        return 0
    orders = 0
    for portfolio in _active_portfolios(session):
        portfolio_id = portfolio.id
        try:
            tickers = [
                ticker
                for ticker in _held_tickers(session, portfolio)
                if _must_sell(portfolio, marked.get(symbol_key(ticker)))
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
    """Take the marked stocks off the list that no portfolio must sell any more.

    Return their tickers. A stock that is in no other list is deleted.
    """
    marked = _marked_stocks(session, removal)
    if not marked:
        return []
    portfolios = _active_portfolios(session)
    if any(job_runner.is_rebalancing(session, portfolio.id) for portfolio in portfolios):
        logger.info("%s removal: a rebalance is running; deleting later", removal.name)
        return []
    marked_by_key = _by_symbol_key(marked)
    in_use: set[str] = set()
    keepers: dict[str, set[uuid.UUID]] = {}
    for portfolio in portfolios:
        held = set(map(symbol_key, _held_tickers(session, portfolio)))
        for key, asset in marked_by_key.items():
            if not _must_sell(portfolio, asset):
                keepers.setdefault(key, set()).add(portfolio.id)
            elif key in held:
                in_use.add(key)
    for order in journal.list_unresolved(session):
        key = symbol_key(order.ticker)
        is_keepers_order = (
            order.owner_kind == OrderOwnerKind.AI_SESSION.value
            and order.owner_id in keepers.get(key, set())
        )
        if not is_keepers_order:
            in_use.add(key)
    unused = [(asset, asset.ticker) for key, asset in marked_by_key.items() if key not in in_use]
    return [ticker for asset, ticker in unused if _delete(session, removal, asset)]


def _by_symbol_key(assets: Iterable[Asset]) -> dict[str, Asset]:
    return {symbol_key(asset.ticker): asset for asset in assets}


def _must_sell(portfolio: PaperTradingSession, asset: Asset | None) -> bool:
    """Whether the portfolio must not hold this marked stock (``None``: it is not marked)."""
    return asset is not None and not is_kept(asset, lists_of(portfolio))


def _marked_stocks(session: Session, removal: RemovalList) -> list[Asset]:
    return list(
        session.scalars(
            select(Asset)
            .join(AssetListEntry)
            .where(
                AssetListEntry.list == removal.asset_list.value,
                AssetListEntry.removal_requested_at.is_not(None),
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
        return delete_asset(session, asset.id, removal.asset_list)
    except Exception:
        session.rollback()
        logger.exception("%s removal: deleting %s failed", removal.name, ticker)
        return False
