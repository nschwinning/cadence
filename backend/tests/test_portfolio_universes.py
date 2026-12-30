"""Portfolios built on one universe: building, candidates, discovery and shared features."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.asset_list_fixtures import lists_in, mark
from tests.fakes import FakeAIPortfolioAgent, FakeMarketDataProvider, ManualExecutor
from tests.rules_portfolio_fixtures import (
    BUILD_URL as RULES_BUILD_URL,
)
from tests.rules_portfolio_fixtures import (
    RulesPortfolios,
    add_watchlist_stock,
    rules,  # noqa: F401  (fixture)
    stocks_by_ticker,
)
from tests.test_ai_portfolio_api import _wire
from tests.test_ai_portfolio_service import (
    _below_trigger,
    _build_result,
    _crypto_provider,
    _ledger_by_ticker,
    _params,
    _provider,
    _StopLossBroker,
)

from cadence.ai_portfolio import service
from cadence.ai_portfolio.agent import _build_rebalance_input
from cadence.ai_portfolio.constants import EventStatus
from cadence.assets import service as assets_service
from cadence.assets.category import AssetCategory, AssetList, UniverseKey
from cadence.assets.errors import MarketDataUnavailableError
from cadence.assets.market_data import AssetInfo
from cadence.assets.models import Asset
from cadence.assets.sector import Sector
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.models import PaperTradingSession
from cadence.platform_settings.service import set_universe_target

AI_BUILD_URL = "/api/v1/ai-portfolio/build"
MIDCAP = UniverseKey.SP_MIDCAP_400
MIDCAP_STOCKS = [f"M{number:02}" for number in range(10)]


def _add(
    session: Session, *tickers: str, asset_list: AssetList = AssetList.SP_MIDCAP_400
) -> FakeMarketDataProvider:
    provider = _provider()
    for ticker in tickers:
        assets_service.add_asset(
            session,
            ticker,
            provider,
            _StopLossBroker(),
            lists={AssetCategory.STOCK: asset_list},
        )
    return provider


def _add_coin(session: Session, ticker: str) -> None:
    assets_service.add_asset(session, ticker, _crypto_provider(), _StopLossBroker())


class AIPortfolio:
    """A MidCap portfolio whose first rebalance buys the given stocks."""

    def __init__(self, session: Session, *picks: str, **params: Any) -> None:
        self.session = session
        self.broker = _StopLossBroker()
        self.agent = FakeAIPortfolioAgent(build_result=_build_result(*picks))
        options = {"universe": MIDCAP.value, **params}
        build = service.create_build_event(session, _params(**options))
        service.run_build_event(session, build.id, self.agent, self.broker, _provider())
        session_id = service.get_event(session, build.id).session_id
        assert session_id is not None
        self.id: uuid.UUID = session_id

    def rebalance(self, provider: FakeMarketDataProvider | None = None) -> EventStatus:
        event = service.create_rebalance_event(self.session, self.id)
        service.run_rebalance_event(
            self.session, event.id, self.agent, self.broker, provider or _provider()
        )
        return EventStatus(service.get_event(self.session, event.id).status)

    @property
    def candidates(self) -> list[str]:
        return [stock["ticker"] for stock in self.agent.rebalance_calls[-1]["candidates"]]

    @property
    def held(self) -> set[str]:
        positions = paper_service.list_open_positions(self.session, self.id)
        return {position.ticker for position in positions}


# --- Building -----------------------------------------------------------------------


def _build(client: TestClient, url: str, **options: Any) -> dict[str, Any]:
    response = client.post(url, json=options)
    assert response.status_code == 202, response.text
    event = client.get(f"{AI_BUILD_URL}/status/{response.json()['event_id']}").json()
    assert event["status"] == "succeeded", event
    sessions = client.get("/api/v1/paper-trading/sessions").json()["items"]
    portfolio: dict[str, Any]
    [portfolio] = [row for row in sessions if row["id"] == event["session_id"]]
    return portfolio


@pytest.mark.parametrize("url", [AI_BUILD_URL, RULES_BUILD_URL])
def test_portfolio_reports_the_universe_it_was_built_on(
    rules: RulesPortfolios, url: str  # noqa: F811
) -> None:
    _add(rules.db, "MID1")

    chosen = _build(rules.client, url, universe="sp_midcap_400")
    default = _build(rules.client, url)

    assert (chosen["universe"], default["universe"]) == ("sp_midcap_400", "sp500")


@pytest.mark.parametrize("url", [AI_BUILD_URL, RULES_BUILD_URL])
def test_unknown_or_empty_universe_is_refused_and_builds_nothing(
    rules: RulesPortfolios, url: str  # noqa: F811
) -> None:
    unknown = rules.client.post(url, json={"universe": "nasdaq"})
    empty = rules.client.post(url, json={"universe": "sp_midcap_400"})

    assert (unknown.status_code, empty.status_code) == (422, 422)
    assert empty.json()["detail"] == "The S&P MidCap 400 universe has no eligible stocks yet."
    assert rules.db.scalar(select(func.count()).select_from(PaperTradingSession)) == 0


def test_crypto_only_portfolio_needs_no_stock_in_its_universe(
    client: TestClient, db_session: Session
) -> None:
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), _StopLossBroker())
    _wire(db_session, ManualExecutor(run_immediately=True), agent=FakeAIPortfolioAgent())

    portfolio = _build(client, AI_BUILD_URL, asset_types="crypto", universe="sp_midcap_400")

    assert portfolio["universe"] == "sp_midcap_400"


def test_crypto_only_portfolio_needs_a_crypto_asset(
    client: TestClient, db_session: Session
) -> None:
    _add(db_session, "AAPL", asset_list=AssetList.SP500)
    _wire(db_session, ManualExecutor(run_immediately=True), agent=FakeAIPortfolioAgent())

    refused = client.post(AI_BUILD_URL, json={"asset_types": "crypto"})

    assert refused.status_code == 422
    assert refused.json()["detail"] == "There are no crypto assets yet."
    assert db_session.scalar(select(func.count()).select_from(PaperTradingSession)) == 0


def test_portfolio_of_stocks_and_crypto_can_be_built_without_crypto_assets(
    client: TestClient, db_session: Session
) -> None:
    _add(db_session, "AAPL", asset_list=AssetList.SP500)
    _wire(db_session, ManualExecutor(run_immediately=True), agent=FakeAIPortfolioAgent())

    assert _build(client, AI_BUILD_URL, asset_types="both")["universe"] == "sp500"


# --- Candidates ---------------------------------------------------------------------


def test_ai_sees_its_universe_and_crypto_but_no_stock_of_another_list(
    db_session: Session,
) -> None:
    _add(db_session, "AAPL", asset_list=AssetList.SP500)
    _add(db_session, "WATCH", asset_list=AssetList.WATCHLIST)
    _add(db_session, "MID1", "MID2")
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), _StopLossBroker())
    portfolio = AIPortfolio(db_session, "MID1", "MID2")

    assert portfolio.rebalance() is EventStatus.SUCCEEDED

    assert sorted(portfolio.candidates) == ["BTC-USD", "MID1", "MID2"]
    assert portfolio.held == {"MID1", "MID2"}


@pytest.mark.parametrize(
    ("asset_types", "candidates"),
    [
        ("stocks", ["MID1", "MID2"]),
        ("both", ["BTC-USD", "MID1", "MID2"]),
        ("crypto", ["BTC-USD"]),
    ],
)
def test_scope_decides_whether_the_crypto_universe_is_used(
    db_session: Session, asset_types: str, candidates: list[str]
) -> None:
    _add(db_session, "MID1", "MID2")
    _add_coin(db_session, "BTC-USD")
    portfolio = AIPortfolio(db_session, *candidates[:2], asset_types=asset_types)

    assert portfolio.rebalance() is EventStatus.SUCCEEDED

    assert sorted(portfolio.candidates) == candidates
    expected = None if asset_types == "crypto" else MIDCAP
    assert portfolio.agent.rebalance_calls[-1]["universe"] == expected


def test_changed_scope_counts_from_the_next_rebalance(
    client: TestClient, db_session: Session
) -> None:
    _add(db_session, "MID1", "MID2")
    _add_coin(db_session, "BTC-USD")
    portfolio = AIPortfolio(db_session, "MID1", asset_types="stocks")
    portfolio.rebalance()
    assert sorted(portfolio.candidates) == ["MID1", "MID2"]

    changed = client.put(
        f"/api/v1/paper-trading/sessions/{portfolio.id}/scope", json={"asset_types": "both"}
    )
    assert changed.status_code == 200, changed.text
    portfolio.rebalance()

    assert sorted(portfolio.candidates) == ["BTC-USD", "MID1", "MID2"]


def test_prompt_of_a_crypto_only_run_names_no_stock_universe() -> None:
    def rendered(universe: UniverseKey | None) -> str:
        return _build_rebalance_input("{candidates_json}", [], {}, [], "balanced", universe=universe)

    assert "## Stock universe" in rendered(MIDCAP)
    assert "## Stock universe" not in rendered(None)


def test_ai_sees_a_stock_of_universe_and_watchlist_once(db_session: Session) -> None:
    _add(db_session, "BOTH", "MID1")
    _add(db_session, "BOTH", "WATCH", asset_list=AssetList.WATCHLIST)
    portfolio = AIPortfolio(db_session, "BOTH", "WATCH", include_watchlist=True)

    portfolio.rebalance()

    assert sorted(portfolio.candidates) == ["BOTH", "MID1", "WATCH"]
    assert portfolio.held == {"BOTH", "WATCH"}


def test_stock_being_removed_from_the_universe_stays_available_through_the_watchlist(
    db_session: Session,
) -> None:
    _add(db_session, "BOTH", "MID1")
    _add(db_session, "BOTH", asset_list=AssetList.WATCHLIST)
    mark(db_session, "BOTH", asset_list="sp_midcap_400")
    with_watchlist = AIPortfolio(db_session, "BOTH", include_watchlist=True)
    without_watchlist = AIPortfolio(db_session, "BOTH", "MID1")

    with_watchlist.rebalance()
    without_watchlist.rebalance()

    assert with_watchlist.held == {"BOTH"}
    assert without_watchlist.candidates == ["MID1"]
    assert without_watchlist.held == {"MID1"}


def test_rules_rank_only_the_stocks_of_the_chosen_universe(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    for ticker in MIDCAP_STOCKS:
        add_watchlist_stock(rules, ticker, "sp_midcap_400")
    add_watchlist_stock(rules, "BOTH", "sp_midcap_400", "watchlist")

    midcap = rules.build(universe="sp_midcap_400", include_watchlist=True)
    large = rules.build()
    midcap_ranks = stocks_by_ticker(rules.rebalance(midcap))
    large_ranks = stocks_by_ticker(rules.rebalance(large))

    assert set(midcap_ranks) == {*MIDCAP_STOCKS, "BOTH"}
    assert not set(large_ranks) & set(midcap_ranks)
    assert set(rules.held(midcap)) <= set(midcap_ranks)
    assert set(rules.held(large)) <= set(large_ranks)


def test_scheduled_run_decides_each_portfolio_on_its_own_universe(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    for ticker in MIDCAP_STOCKS:
        add_watchlist_stock(rules, ticker, "sp_midcap_400")
    midcap, large = rules.build(universe="sp_midcap_400"), rules.build()

    rules.cron("ai-portfolio/rebalance-daily")

    assert {ticker[0] for ticker in rules.held(midcap)} == {"M"}
    assert {ticker[0] for ticker in rules.held(large)} == {"S"}


# --- Discovery ----------------------------------------------------------------------


def test_discovered_stock_joins_only_the_universe_of_the_portfolio(db_session: Session) -> None:
    _add(db_session, "MID1")
    set_universe_target(db_session, UniverseKey.SP500, 130, updated_by=None)
    portfolio = AIPortfolio(db_session, "MID1", "NEW")

    portfolio.rebalance()

    assert lists_in(db_session, "NEW") == {"sp_midcap_400"}
    assert portfolio.held == {"MID1", "NEW"}


def test_discovered_stock_of_another_universe_joins_without_a_second_record(
    db_session: Session,
) -> None:
    _add(db_session, "MID1")
    _add(db_session, "AAPL", asset_list=AssetList.SP500)
    portfolio = AIPortfolio(db_session, "MID1", "AAPL")

    portfolio.rebalance()

    assert lists_in(db_session, "AAPL") == {"sp500", "sp_midcap_400"}
    assert db_session.scalar(select(func.count()).select_from(Asset)) == 2
    assert portfolio.held == {"MID1", "AAPL"}


@pytest.mark.parametrize("universe", ["sp500", "sp_midcap_400"])
def test_discovered_crypto_joins_only_the_crypto_universe(
    db_session: Session, universe: str
) -> None:
    _add(db_session, "MID1", asset_list=AssetList(universe))
    portfolio = AIPortfolio(db_session, "MID1", "ETH-USD", universe=universe)

    portfolio.rebalance(_crypto_provider())

    assert lists_in(db_session, "ETH-USD") == {"crypto"}


def test_no_crypto_is_discovered_for_a_portfolio_of_stocks(db_session: Session) -> None:
    _add(db_session, "MID1")
    portfolio = AIPortfolio(db_session, "MID1", "ETH-USD", asset_types="stocks")

    assert portfolio.rebalance(_crypto_provider()) is EventStatus.SUCCEEDED

    assert lists_in(db_session, "ETH-USD") == set()
    assert portfolio.held == {"MID1"}


def _fund_provider() -> FakeMarketDataProvider:
    return FakeMarketDataProvider(
        info=AssetInfo(
            company_name="Some Fund",
            exchange="PCX",
            currency="USD",
            price=50.0,
            market_cap=5_000_000_000.0,
            quote_type="ETF",
            sector_key=None,
        )
    )


def test_fund_proposed_by_the_ai_is_neither_added_nor_bought(db_session: Session) -> None:
    _add(db_session, "MID1")
    portfolio = AIPortfolio(db_session, "MID1", "FUND")

    assert portfolio.rebalance(_fund_provider()) is EventStatus.SUCCEEDED

    assert lists_in(db_session, "FUND") == set()
    assert portfolio.held == {"MID1"}


def test_stock_without_market_data_is_still_bought(db_session: Session) -> None:
    _add(db_session, "MID1")
    portfolio = AIPortfolio(db_session, "MID1", "NEW")

    portfolio.rebalance(FakeMarketDataProvider(info_error=MarketDataUnavailableError("down")))

    assert lists_in(db_session, "NEW") == set()
    assert portfolio.held == {"MID1", "NEW"}


@pytest.mark.parametrize(
    "provider",
    [_provider(), FakeMarketDataProvider(info_error=MarketDataUnavailableError("down"))],
    ids=["stock", "unknown category"],
)
def test_stock_is_never_bought_for_a_crypto_only_portfolio(
    db_session: Session, provider: FakeMarketDataProvider
) -> None:
    _add_coin(db_session, "BTC-USD")
    portfolio = AIPortfolio(db_session, "BTC-USD", "NEW", asset_types="crypto")

    assert portfolio.rebalance(provider) is EventStatus.SUCCEEDED

    assert lists_in(db_session, "NEW") == set()
    assert portfolio.held == {"BTC-USD"}


def test_watchlist_stock_is_not_discovered_for_an_sp500_portfolio(db_session: Session) -> None:
    _add(db_session, "AAPL", asset_list=AssetList.SP500)
    _add(db_session, "WATCH", asset_list=AssetList.WATCHLIST)
    portfolio = AIPortfolio(db_session, "AAPL", "WATCH", universe="sp500")

    assert portfolio.rebalance() is EventStatus.SUCCEEDED

    assert lists_in(db_session, "WATCH") == {"watchlist"}
    assert portfolio.held == {"AAPL"}


@pytest.mark.parametrize("proposed", ["NEW", "AAPL"])
def test_nothing_is_discovered_while_the_universe_has_a_target(
    db_session: Session, proposed: str
) -> None:
    _add(db_session, "MID1")
    _add(db_session, "AAPL", asset_list=AssetList.SP500)
    set_universe_target(db_session, MIDCAP, 55, updated_by=None)
    portfolio = AIPortfolio(db_session, "MID1", proposed)

    assert portfolio.rebalance() is EventStatus.SUCCEEDED

    assert portfolio.held == {"MID1"}
    listed = assets_service.list_assets(db_session, lists=[AssetList.SP_MIDCAP_400])
    assert [asset.ticker for asset in listed] == ["MID1"]


# --- Features that work for stocks of every list -------------------------------------


def test_stop_loss_sells_a_midcap_holding(db_session: Session) -> None:
    _add(db_session, "MID1", "MID2")
    portfolio = AIPortfolio(
        db_session, "MID1", "MID2", stop_loss_enabled=True, stop_loss_pct=0.15
    )
    portfolio.rebalance()
    entry = _ledger_by_ticker(db_session, portfolio.id)["MID1"]
    portfolio.broker.set_overrides({"MID1": _below_trigger(entry, 0.15), "MID2": entry.avg_cost})

    service.scan_stop_losses(db_session, broker=portfolio.broker)

    assert portfolio.held == {"MID2"}


def test_midcap_holding_has_a_price_and_its_sector_and_can_be_closed(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    for ticker in MIDCAP_STOCKS:
        add_watchlist_stock(rules, ticker, "sp_midcap_400").sector = Sector.ENERGY.value
    session_id = rules.build(universe="sp_midcap_400")
    rules.rebalance(session_id)

    sectors = rules.client.get(
        f"/api/v1/paper-trading/sessions/{session_id}/sector-performance"
    ).json()["by_sector"]
    closed = rules.client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/close")

    assert [sector["key"] for sector in sectors] == ["energy"]
    assert sectors[0]["market_value"] > 0
    assert closed.status_code in (200, 202), closed.text
    assert rules.held(session_id) == {}


