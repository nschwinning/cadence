"""The S&P SmallCap 600 universe: updates, assets, portfolios, bots, backtests and dashboard."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.asset_list_fixtures import entry_in, lists_in
from tests.backtest_fixtures import add_stock
from tests.fakes import FakeOrchestratorAgent
from tests.fund_file_fixtures import (
    FundWeb,
    fund_web,  # noqa: F401  (fixture)
)
from tests.portfolio_backtest_fixtures import create_portfolio_run
from tests.rules_portfolio_fixtures import (
    add_watchlist_stock,
    rules,  # noqa: F401  (fixture)
)
from tests.test_assets_api import _eligible_provider, _use_provider
from tests.test_bot_orchestrator_runs import _execute, _orchestrator
from tests.test_dashboard_overview import _overview
from tests.test_midcap_bots_and_backtests import (
    BACKTESTS_URL,
    BOTS_URL,
    _bot,
    _tickers,
    runner,  # noqa: F401  (fixture)
)
from tests.test_portfolio_backtest_report import _report
from tests.test_portfolio_universes import AIPortfolio, _add, _add_coin
from tests.universe_fixtures import MIDCAP_SECTORS, SMALLCAP_SECTORS, FakeIndex
from tests.universe_job_fixtures import (
    MONDAY,
    UniverseJob,
    job,  # noqa: F401  (fixture)
)
from tests.watchlist_fixtures import Listing

from cadence.api.app import app
from cadence.api.routers.universe import get_index_source
from cadence.assets.category import AssetList, UniverseKey
from cadence.assets.models import Asset, AssetListEntry
from cadence.backtests import portfolio_service, worker
from cadence.backtests.bars import StubHistoricalBars
from cadence.backtests.constants import PortfolioSeries
from cadence.backtests.models import BacktestRun
from cadence.platform_settings.service import set_universe_target
from cadence.universe.models import UniverseUpdate

SMALLCAP = UniverseKey.SP_SMALLCAP_600
CHOICE = {"universe": "sp_smallcap_600"}
PREVIEW_URL = "/api/v1/universe/update/preview"


def _smallcap_tickers(session: Session) -> list[str]:
    return list(
        session.scalars(
            select(Asset.ticker)
            .join(AssetListEntry)
            .where(AssetListEntry.list == "sp_smallcap_600")
            .order_by(Asset.ticker)
        )
    )


# --- The monthly update -------------------------------------------------------------


@pytest.fixture
def from_files(job: UniverseJob, fund_web: FundWeb) -> UniverseJob:  # noqa: F811
    """``job`` with an empty SmallCap universe that is updated from the fund files."""
    del app.dependency_overrides[get_index_source]
    fund_web.dates = dict.fromkeys(fund_web.dates, MONDAY.date())
    job.listings.update({symbol: Listing() for symbol in fund_web.weights})
    job.set_target(universe=SMALLCAP)
    return job


def test_update_fills_the_universe_from_the_fund_files(
    from_files: UniverseJob, fund_web: FundWeb  # noqa: F811
) -> None:
    [from_provider] = fund_web.forget_sectors(1)
    from_files.listings[from_provider] = Listing(sector_key="financial-services")
    largest = {f"{prefix}A{letter}" for prefix, _ in SMALLCAP_SECTORS.values() for letter in "ABCDE"}
    fund_web.weights |= dict.fromkeys(largest, 0.9)

    added = from_files.update()["added"]

    assert set(added) == largest
    assert set(_smallcap_tickers(from_files.rules.db)) == largest
    assert from_provider in largest


def test_watchlist_stock_of_the_index_joins_and_stays_on_the_watchlist(
    from_files: UniverseJob, fund_web: FundWeb  # noqa: F811
) -> None:
    db = from_files.rules.db
    add_watchlist_stock(from_files.rules, "SENEBA")
    add_watchlist_stock(from_files.rules, "SENEBB")
    fund_web.weights["SENEBA"] = 5.0
    fund_web.weights["SENEBB"] = 0.0001

    changes = from_files.update()

    assert changes["moved"] == []
    assert lists_in(db, "SENEBA") == {"sp_smallcap_600", "watchlist"}
    assert lists_in(db, "SENEBB") == {"watchlist"}


def test_unreadable_sectors_fail_the_update_and_the_preview_without_a_change(
    from_files: UniverseJob, fund_web: FundWeb  # noqa: F811
) -> None:
    for ticker in fund_web.forget_sectors(26):
        del from_files.listings[ticker]

    update = from_files.post()
    fund_web.dates = dict.fromkeys(fund_web.dates, datetime.now(UTC).date())
    preview = from_files.rules.client.get(PREVIEW_URL, params={**CHOICE, "target": 55})

    assert (update.status_code, preview.status_code) == (502, 503)
    assert "sectors of 26 stocks" in update.json()["detail"]
    assert "sectors of 26 stocks" in preview.json()["detail"]
    assert _smallcap_tickers(from_files.rules.db) == []
    [record] = from_files.rules.db.scalars(select(UniverseUpdate))
    assert (record.universe, record.status) == ("sp_smallcap_600", "failed")


def test_preview_shows_the_sectors_of_the_index_and_keeps_to_its_range(
    from_files: UniverseJob, fund_web: FundWeb  # noqa: F811
) -> None:
    fund_web.dates = dict.fromkeys(fund_web.dates, datetime.now(UTC).date())
    client = from_files.rules.client

    preview = client.get(PREVIEW_URL, params={**CHOICE, "target": 150}).json()

    shares = {sector["sector"]: sector["share"] for sector in preview["sectors"]}
    assert sum(shares.values()) == 150
    # Utilities (14 of 604) and Communication Services (19) are raised to 5 stocks each;
    # Financials get 116 of the other 571 parts of the remaining 140 places.
    assert (shares["Financials"], shares["Utilities"]) == (28, 5)
    too_many = client.get(PREVIEW_URL, params={**CHOICE, "target": 350})
    assert too_many.status_code == 422
    assert "S&P SmallCap 600" in too_many.json()["detail"]


def test_three_due_universes_are_updated_in_three_runs(job: UniverseJob) -> None:  # noqa: F811
    for universe, sectors in (
        (UniverseKey.SP_MIDCAP_400, MIDCAP_SECTORS),
        (SMALLCAP, SMALLCAP_SECTORS),
    ):
        job.index.others[universe] = FakeIndex(sectors=sectors)
        job.listings.update({symbol: Listing() for symbol in job.index.others[universe].members})
    for universe in (SMALLCAP, UniverseKey.SP_MIDCAP_400, UniverseKey.SP500):
        job.set_target(universe=universe)

    updates = [job.run(now=MONDAY + timedelta(hours=hour))["update"] for hour in range(4)]

    assert [update and update["universe"] for update in updates] == [
        "sp500",
        "sp_midcap_400",
        "sp_smallcap_600",
        None,
    ]


def test_stock_without_a_known_sector_is_kept_but_fills_no_place(
    job: UniverseJob,  # noqa: F811
) -> None:
    index = job.index.others[SMALLCAP] = FakeIndex(sectors=SMALLCAP_SECTORS)
    job.listings.update({symbol: Listing() for symbol in index.members})
    job.set_target(universe=SMALLCAP)
    job.update()
    for ticker in ("SFIN1", "SUTI6"):
        index.put(ticker, None, 0.9, f"company-{ticker}")

    changes = job.update(now=datetime(2026, 4, 1, 16, 15, tzinfo=UTC))

    assert changes == {"added": ["SFIN6"], "removed": [], "moved": []}
    assert "SFIN1" in _smallcap_tickers(job.rules.db)


# --- Assets -------------------------------------------------------------------------


def test_stock_is_added_pinned_and_taken_off(client: TestClient, db_session: Session) -> None:
    set_universe_target(db_session, SMALLCAP, 100, updated_by=None)
    _use_provider(_eligible_provider())

    created = client.post("/api/v1/assets", json={"ticker": "SMALL", **CHOICE})

    assert created.status_code == 201
    url = f"/api/v1/assets/{created.json()['id']}"
    assert lists_in(db_session, "SMALL") == {"sp_smallcap_600"}
    assert entry_in(db_session, "SMALL", "sp_smallcap_600").is_pinned
    listed = client.get("/api/v1/assets", params={"list": "sp_smallcap_600"}).json()["items"]
    assert [item["ticker"] for item in listed] == ["SMALL"]
    unpinned = client.put(f"{url}/pin", json={**CHOICE, "is_pinned": False})
    assert unpinned.json()["lists"][0]["is_pinned"] is False
    assert client.delete(url, params={"list": "sp_smallcap_600"}).status_code == 204
    assert lists_in(db_session, "SMALL") == set()


# --- Portfolios, bots and orchestrators ---------------------------------------------


def test_ai_portfolio_sees_and_buys_only_its_universe_and_crypto(db_session: Session) -> None:
    _add(db_session, "SMALL", asset_list=AssetList.SP_SMALLCAP_600)
    _add(db_session, "MID")
    _add(db_session, "LARGE", asset_list=AssetList.SP500)
    _add_coin(db_session, "BTC-USD")
    portfolio = AIPortfolio(
        db_session, "SMALL", universe="sp_smallcap_600", benchmark="SP_SMALLCAP_600"
    )

    portfolio.rebalance()

    assert sorted(portfolio.candidates) == ["BTC-USD", "SMALL"]
    assert portfolio.held == {"SMALL"}


def test_rules_portfolio_buys_only_its_universe_and_sells_what_leaves_it(
    job: UniverseJob,  # noqa: F811
) -> None:
    for number in range(12):
        add_watchlist_stock(job.rules, f"T{number:02}", "sp_smallcap_600")
    session_id = job.rules.build(**CHOICE, benchmark="SP_SMALLCAP_600")
    job.rules.rebalance(session_id)
    held = job.rules.held(session_id)
    assert held and {ticker[0] for ticker in held} == {"T"}
    assert job.rules.row(session_id).benchmark == "SP_SMALLCAP_600"

    leaving = min(held)
    job.mark(leaving, asset_list="sp_smallcap_600")
    job.run()

    assert [(sale.ticker, sale.signal_type) for sale in job.sales(session_id)] == [
        (leaving, "universe_removal")
    ]
    assert job.asset(leaving) is None


def test_bot_trades_all_stocks_of_the_universe(client: TestClient, db_session: Session) -> None:
    add_stock(db_session, "AAPL")
    add_stock(db_session, "SMALL", "sp_smallcap_600")

    response = client.post(BOTS_URL, json=_bot(whole_universe="sp_smallcap_600"))

    assert response.status_code == 201, response.text
    assert _tickers(client, response.json()["id"]) == ["SMALL"]


def test_orchestrator_stays_on_the_sp500(db_session: Session) -> None:
    add_stock(db_session, "AAPL")
    add_stock(db_session, "SMALL", "sp_smallcap_600")

    run = _execute(db_session, _orchestrator(db_session), FakeOrchestratorAgent())

    assert run.briefing is not None
    assert [stock["ticker"] for stock in run.briefing["candidates"]] == ["AAPL"]


# --- Backtests ----------------------------------------------------------------------


def test_backtest_is_compared_with_ijr(
    client: TestClient, db_session: Session, runner: None  # noqa: F811
) -> None:
    for number in range(30):
        add_stock(db_session, f"T{number:02}", "sp_smallcap_600")
    assert client.post(f"{BACKTESTS_URL}/portfolio", json=CHOICE).status_code == 202
    run = create_portfolio_run(db_session, universe=SMALLCAP)

    worker.execute_run(db_session, run.id, StubHistoricalBars())

    run = db_session.get_one(BacktestRun, run.id, populate_existing=True)
    assert (run.status, run.error) == ("succeeded", None)
    series = set(portfolio_service.results(db_session, run.id))
    assert PortfolioSeries.IJR in series
    assert not series & {PortfolioSeries.SPY, PortfolioSeries.MDY}
    report = _report(client, run)["report.md"]
    assert "- Universe: S&P SmallCap 600" in report
    assert "The rules return more than IJR over the whole period" in report
    assert "SPY" not in report and "SPSM" not in report


# --- Dashboard ----------------------------------------------------------------------


def test_dashboard_lists_four_filled_universes_in_order(
    client: TestClient, db_session: Session
) -> None:
    add_stock(db_session, "AAPL")
    add_stock(db_session, "MID", "sp_midcap_400")
    add_stock(db_session, "SMALL", "sp_smallcap_600")
    add_stock(db_session, "WEAK", "sp_smallcap_600", eligible=False)
    _add_coin(db_session, "BTC-USD")

    balances = _overview(db_session).universe_balances

    assert [(row.name, row.total, row.eligible, row.ineligible) for row in balances] == [
        ("S&P 500", 1, 1, 0),
        ("S&P MidCap 400", 1, 1, 0),
        ("S&P SmallCap 600", 2, 1, 1),
        ("Crypto", 1, 1, 0),
    ]

    def total(params: dict[str, Any]) -> int:
        response = client.get("/api/v1/dashboard/metrics", params=params)
        return int(response.json()["assets"]["total"])

    assert (total(CHOICE), total({})) == (2, 5)
