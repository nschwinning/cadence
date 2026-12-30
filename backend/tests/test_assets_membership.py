"""Membership isolation: watchlist assets never leak into universe reads.

The watchlist shares the ``assets`` table with the tradable universe, separated
only by its lists. Every trading/analytics read names the lists it needs, so that a
watchlist candidate is invisible to build/rebalance/evaluation while remaining directly readable by id/ticker.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.fakes import FakeBroker, FakeMarketDataProvider

from cadence.assets import service
from cadence.assets.category import UNIVERSE_LISTS, AssetCategory, AssetList, UniverseKey
from cadence.assets.market_data import AssetInfo, HistoryBar
from cadence.assets.models import Asset


def _provider() -> FakeMarketDataProvider:
    return FakeMarketDataProvider(
        info=AssetInfo(
            company_name="Test Co",
            exchange="XETRA",
            currency="USD",
            price=50.0,
            market_cap=5_000_000_000.0,
            quote_type="EQUITY",
        ),
        history=[
            HistoryBar(date=date(2005, 1, 1), close=50.0, volume=1_000_000.0),
            HistoryBar(date=date(2024, 1, 1), close=50.0, volume=1_000_000.0),
        ],
    )


def _broker() -> FakeBroker:
    return FakeBroker()


def _seed(db_session: Session) -> None:
    """One universe member (UNI) and one watchlist member (WATCH)."""
    service.add_asset(db_session, "UNI", _provider(), _broker())
    service.add_asset(
        db_session,
        "WATCH",
        _provider(),
        _broker(),
        lists={AssetCategory.STOCK: AssetList.WATCHLIST},
    )


def test_list_assets_of_the_universes_leaves_out_the_watchlist(db_session: Session) -> None:
    _seed(db_session)
    assert [a.ticker for a in service.list_assets(db_session, lists=UNIVERSE_LISTS)] == ["UNI"]
    assert service.count_assets(db_session, lists=UNIVERSE_LISTS) == 1


def test_list_assets_without_lists_returns_all(db_session: Session) -> None:
    _seed(db_session)
    tickers = {a.ticker for a in service.list_assets(db_session, lists=None)}
    assert tickers == {"UNI", "WATCH"}
    assert service.count_assets(db_session, lists=None) == 2


def test_list_assets_of_the_watchlist_returns_only_watchlist(
    db_session: Session,
) -> None:
    _seed(db_session)
    assert [
        a.ticker
        for a in service.list_assets(
            db_session, lists=[AssetList.WATCHLIST]
        )
    ] == ["WATCH"]
    assert (
        service.count_assets(db_session, lists=[AssetList.WATCHLIST]) == 1
    )


def test_get_universe_assets_excludes_watchlist(db_session: Session) -> None:
    _seed(db_session)
    assert [a.ticker for a in service.get_universe_assets(db_session, UniverseKey.SP500)] == ["UNI"]


def test_watchlist_asset_absent_from_candidates_but_readable_directly(
    db_session: Session,
) -> None:
    _seed(db_session)
    # Absent from the candidate read the AI build/rebalance flows use.
    universe = {a.ticker for a in service.list_assets(db_session, lists=UNIVERSE_LISTS)}
    assert "WATCH" not in universe
    # Still a real row, directly readable by ticker.
    watch = db_session.scalars(
        select(Asset).where(Asset.ticker == "WATCH")
    ).one()
    assert [entry.list for entry in watch.lists] == ["watchlist"]
