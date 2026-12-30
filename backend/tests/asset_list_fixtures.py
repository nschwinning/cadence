"""Shared helpers for the lists of a stock: the universes and the watchlist."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.assets.category import UniverseKey
from cadence.assets.models import Asset, AssetListEntry
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import Benchmark
from cadence.paper_trading.models import PaperTradingSession
from cadence.portfolios import service as portfolios_service

MARKED_AT = datetime(2026, 3, 2, 16, 15, tzinfo=UTC)


def add_portfolio(
    session: Session,
    *,
    universe: UniverseKey = UniverseKey.SP500,
    include_watchlist: bool = False,
) -> PaperTradingSession:
    """Store an active portfolio without holdings."""
    portfolio = portfolios_service.create_portfolio(
        session, name="Portfolio", stocks=[], allow_empty=True
    )
    return paper_service.create_session(
        session,
        portfolio_id=portfolio.id,
        strategy_key="ai_buy_hold",
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
        universe=universe,
        include_watchlist=include_watchlist,
    )


def entry_in(session: Session, ticker: str, asset_list: str = "sp500") -> AssetListEntry:
    """The stock's entry in the list; it must exist."""
    return session.scalars(
        select(AssetListEntry)
        .join(Asset)
        .where(Asset.ticker == ticker, AssetListEntry.list == asset_list)
    ).one()


def mark(session: Session, *tickers: str, asset_list: str = "sp500") -> None:
    """Mark the stocks for removal from the list."""
    for ticker in tickers:
        entry_in(session, ticker, asset_list).removal_requested_at = MARKED_AT
    session.commit()


def lists_in(session: Session, ticker: str) -> set[str]:
    """The names of the lists the stock is in; empty for an unknown stock."""
    return set(
        session.scalars(
            select(AssetListEntry.list).join(Asset).where(Asset.ticker == ticker)
        )
    )
