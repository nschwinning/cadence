"""The universes: their limits, which assets a list has, and the numbers of ``GET /universes``."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.asset_list_fixtures import add_portfolio, mark
from tests.backtest_fixtures import add_stock
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401
from tests.test_strategy_bots_service import _add_asset

from cadence.ai_portfolio._helpers import lists_of
from cadence.assets.category import (
    STOCK_UNIVERSE_LISTS,
    UNIVERSE_LISTS,
    AssetList,
    UniverseKey,
)
from cadence.assets.lists import entry_of, in_lists, is_kept
from cadence.assets.models import Asset
from cadence.config import settings
from cadence.platform_settings.service import get_universe_target, set_universe_target
from cadence.universe.constants import UNIVERSES
from cadence.universe.models import UniverseUpdate

SP500, MIDCAP, WATCHLIST = AssetList.SP500, AssetList.SP_MIDCAP_400, AssetList.WATCHLIST
SMALLCAP, CRYPTO = AssetList.SP_SMALLCAP_600, AssetList.CRYPTO
TARGET_URL = "/api/v1/universe/target"
MONDAY = datetime(2026, 3, 2, 16, 15, tzinfo=UTC)


@pytest.fixture
def stocks(db_session: Session) -> Session:
    """One stock per combination of lists, and a crypto asset."""
    add_stock(db_session, "LARGE", "sp500")
    add_stock(db_session, "MID", "sp_midcap_400")
    add_stock(db_session, "BOTH", "sp500", "sp_midcap_400")
    add_stock(db_session, "WATCH", "watchlist")
    add_stock(db_session, "MIDWATCH", "sp_midcap_400", "watchlist")
    _add_asset(db_session, "BTC-USD", category="crypto")
    return db_session


def _asset(session: Session, ticker: str) -> Asset:
    return session.scalars(select(Asset).where(Asset.ticker == ticker)).one()


# --- Limits -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("universe", "smallest", "largest"),
    [
        (UniverseKey.SP500, 55, 400),
        (UniverseKey.SP_MIDCAP_400, 55, 300),
        (UniverseKey.SP_SMALLCAP_600, 55, 300),
    ],
)
def test_each_universe_has_its_own_target_range(
    client: TestClient, db_session: Session, universe: UniverseKey, smallest: int, largest: int
) -> None:
    for stocks in (smallest, largest):
        response = client.put(TARGET_URL, json={"universe": universe, "stocks": stocks})
        assert response.status_code == 200
        assert response.json()["universe"] == universe

    for stocks in (smallest - 1, largest + 1):
        response = client.put(TARGET_URL, json={"universe": universe, "stocks": stocks})
        assert response.status_code == 422
        assert f"between {smallest} and {largest} stocks" in response.text

    target = get_universe_target(db_session, universe)
    assert target is not None and target.stocks == largest
    others = [key for key in UNIVERSES if key is not universe]
    assert [get_universe_target(db_session, key) for key in others] == [None, None]


def test_unknown_universe_is_refused_everywhere(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RULES_PORTFOLIOS_ENABLED", True)
    unknown = {"universe": "nasdaq"}
    responses = [
        client.put(TARGET_URL, json={**unknown, "stocks": 130}),
        client.get("/api/v1/universe/update", params=unknown),
        client.get("/api/v1/universe/update/preview", params={**unknown, "target": 130}),
        client.get("/api/v1/assets", params={"list": "nasdaq"}),
        client.post("/api/v1/assets", json={**unknown, "ticker": "AAPL"}),
        client.post("/api/v1/portfolios/rules", json=unknown),
    ]

    assert [response.status_code for response in responses] == [422] * len(responses)
    assert get_universe_target(db_session, UniverseKey.SP500) is None
    assert db_session.scalars(select(Asset)).all() == []


def test_crypto_is_refused_where_a_stock_universe_is_needed(
    client: TestClient, stocks: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RULES_PORTFOLIOS_ENABLED", True)
    monkeypatch.setattr(settings, "BACKTESTS_ENABLED", True)
    crypto = {"universe": "crypto"}
    pin_url = f"/api/v1/assets/{_asset(stocks, 'BTC-USD').id}/pin"
    responses = [
        client.put(TARGET_URL, json={**crypto, "stocks": 130}),
        client.get("/api/v1/universe/update", params=crypto),
        client.get("/api/v1/universe/update/preview", params={**crypto, "target": 130}),
        client.put(pin_url, json={**crypto, "is_pinned": True}),
        client.post("/api/v1/portfolios/rules", json=crypto),
        client.post("/api/v1/ai-portfolio/build", json=crypto),
        client.post("/api/v1/backtests/portfolio", json=crypto),
    ]

    assert [response.status_code for response in responses] == [422] * len(responses)


# --- Which assets are in a list -----------------------------------------------------


@pytest.mark.parametrize(
    ("lists", "tickers"),
    [
        ([SP500], ["BOTH", "LARGE"]),
        ([MIDCAP], ["BOTH", "MID", "MIDWATCH"]),
        ([WATCHLIST], ["MIDWATCH", "WATCH"]),
        ([CRYPTO], ["BTC-USD"]),
        ([MIDCAP, WATCHLIST], ["BOTH", "MID", "MIDWATCH", "WATCH"]),
        ([MIDCAP, CRYPTO], ["BOTH", "BTC-USD", "MID", "MIDWATCH"]),
        (STOCK_UNIVERSE_LISTS, ["BOTH", "LARGE", "MID", "MIDWATCH"]),
        (UNIVERSE_LISTS, ["BOTH", "BTC-USD", "LARGE", "MID", "MIDWATCH"]),
        ([], []),
    ],
)
def test_assets_of_lists_are_returned_once_and_crypto_only_with_its_own_universe(
    stocks: Session, lists: Sequence[AssetList], tickers: list[str]
) -> None:
    found = stocks.scalars(select(Asset.ticker).where(in_lists(lists)).order_by(Asset.ticker))

    assert found.all() == tickers


def test_entry_of_finds_the_entry_of_one_list(stocks: Session) -> None:
    stock = _asset(stocks, "MIDWATCH")

    assert entry_of(stock, SP500) is None
    entry = entry_of(stock, WATCHLIST)
    assert entry is not None and entry.list == "watchlist"


def test_asset_is_kept_by_a_list_that_is_not_removing_it(stocks: Session) -> None:
    mark(stocks, "MIDWATCH", asset_list="sp_midcap_400")
    stock, coin = _asset(stocks, "MIDWATCH"), _asset(stocks, "BTC-USD")

    assert not is_kept(stock, [MIDCAP])
    assert is_kept(stock, [MIDCAP, WATCHLIST])
    assert not is_kept(stock, [SP500])
    assert not is_kept(stock, [])
    assert is_kept(coin, [CRYPTO])
    assert not is_kept(coin, [SP500, MIDCAP])
    assert not is_kept(coin, [WATCHLIST])


@pytest.mark.parametrize(
    ("universe", "include_watchlist", "lists"),
    [
        (UniverseKey.SP500, False, (SP500, CRYPTO)),
        (UniverseKey.SP500, True, (SP500, WATCHLIST, CRYPTO)),
        (UniverseKey.SP_MIDCAP_400, False, (MIDCAP, CRYPTO)),
        (UniverseKey.SP_MIDCAP_400, True, (MIDCAP, WATCHLIST, CRYPTO)),
        (UniverseKey.SP_SMALLCAP_600, False, (SMALLCAP, CRYPTO)),
        (UniverseKey.SP_SMALLCAP_600, True, (SMALLCAP, WATCHLIST, CRYPTO)),
    ],
)
def test_lists_of_a_portfolio(
    db_session: Session,
    universe: UniverseKey,
    include_watchlist: bool,
    lists: tuple[AssetList, ...],
) -> None:
    portfolio = add_portfolio(db_session, universe=universe, include_watchlist=include_watchlist)

    assert lists_of(portfolio) == lists


@pytest.mark.parametrize("strategy_key", ["technical_rules", "ranking_rules"])
def test_rules_based_portfolio_never_uses_crypto(db_session: Session, strategy_key: str) -> None:
    portfolio = add_portfolio(db_session, include_watchlist=True)
    portfolio.strategy_key = strategy_key

    assert lists_of(portfolio) == (SP500, WATCHLIST)


# --- GET /universes -----------------------------------------------------------------


def test_composition_metrics_of_one_universe_and_of_all(
    client: TestClient, stocks: Session
) -> None:
    def total(params: dict[str, str]) -> int:
        response = client.get("/api/v1/dashboard/metrics", params=params)
        return int(response.json()["assets"]["total"])

    # LARGE and BOTH; MID, BOTH and MIDWATCH; Bitcoin; each of them once.
    assert total({"universe": "sp500"}) == 2
    assert total({"universe": "sp_midcap_400"}) == 3
    assert total({"universe": "crypto"}) == 1
    assert total({}) == 5


def test_every_user_reads_all_universes_with_their_numbers(
    client: TestClient, stocks: Session, auth_on: None  # noqa: F811
) -> None:
    add_stock(stocks, "YOUNG", "sp_midcap_400", eligible=False)
    add_stock(stocks, "LEAVE", "sp_midcap_400")
    mark(stocks, "LEAVE", asset_list="sp_midcap_400")
    set_universe_target(stocks, UniverseKey.SP_MIDCAP_400, 100, updated_by=None)
    stocks.add(
        UniverseUpdate(
            universe="sp_midcap_400", status="succeeded", started_at=MONDAY, target_stocks=100
        )
    )
    stocks.flush()

    response = client.get("/api/v1/universes", headers=_bearer(_token("viewer")))
    large, mid, small, crypto = response.json()

    assert large == {
        "kind": "index",
        "key": "sp500",
        "name": "S&P 500",
        "index": "S&P 500",
        "benchmark": "SP500",
        "min_target_stocks": 55,
        "max_target_stocks": 400,
        "target_stocks": None,
        "current_stocks": 2,
        "eligible_stocks": 2,
        "last_update": None,
    }
    last_update = mid.pop("last_update")
    assert (last_update["universe"], last_update["status"]) == ("sp_midcap_400", "succeeded")
    assert mid == {
        "kind": "index",
        "key": "sp_midcap_400",
        "name": "S&P MidCap 400",
        "index": "S&P MidCap 400",
        "benchmark": "SP_MIDCAP_400",
        "min_target_stocks": 55,
        "max_target_stocks": 300,
        "target_stocks": 100,
        "current_stocks": 4,
        "eligible_stocks": 3,
    }
    assert small == {
        "kind": "index",
        "key": "sp_smallcap_600",
        "name": "S&P SmallCap 600",
        "index": "S&P SmallCap 600",
        "benchmark": "SP_SMALLCAP_600",
        "min_target_stocks": 55,
        "max_target_stocks": 300,
        "target_stocks": None,
        "current_stocks": 0,
        "eligible_stocks": 0,
        "last_update": None,
    }
    assert crypto == {
        "kind": "crypto",
        "key": "crypto",
        "name": "Crypto",
        "current_assets": 1,
        "eligible_assets": 1,
    }


def test_crypto_universe_is_listed_without_assets(client: TestClient, db_session: Session) -> None:
    crypto = client.get("/api/v1/universes").json()[-1]

    assert (crypto["key"], crypto["current_assets"], crypto["eligible_assets"]) == ("crypto", 0, 0)
