"""AI recommendation runs for a universe, and what the universes and the watchlist exclude."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.asset_list_fixtures import lists_in, mark
from tests.backtest_fixtures import add_stock
from tests.fakes import FakeRecommenderAgent, ManualExecutor
from tests.test_ai_portfolio_service import _crypto_provider
from tests.test_recommendations_api import _fundamentals, _provider, _wire
from tests.test_strategy_bots_service import _add_asset

from cadence.api.app import app
from cadence.api.routers.recommendations import get_market_data_provider
from cadence.assets.models import Asset
from cadence.broker.stub import StubBroker
from cadence.recommendations import service as recommendations_service
from cadence.recommendations.agent import RecommendationCandidate
from cadence.recommendations.models import RecommendationRun

RUNS_URL = "/api/v1/recommendations"
STOCKS = {"count": 1, "categories": ["stock"]}
CRYPTO = {"universe": "crypto", "categories": ["crypto"]}


class Runs:
    """Starts a run whose AI proposes the given tickers, and carries it out."""

    def __init__(self, client: TestClient, session: Session) -> None:
        self.client = client
        self.session = session
        self.agent = FakeRecommenderAgent()
        self.provider = _provider()

    def start(self, *tickers: str, **options: Any) -> dict[str, Any]:
        self.agent = FakeRecommenderAgent(
            candidates=[RecommendationCandidate(ticker=ticker, rationale="x") for ticker in tickers]
        )
        executor = ManualExecutor()
        _wire(self.client, self.session, self.agent, executor)
        app.dependency_overrides[get_market_data_provider] = lambda: self.provider
        created = self.client.post(RUNS_URL, json={**STOCKS, **options})
        assert created.status_code == 202, created.text
        executor.run_pending()
        run: dict[str, Any] = self.client.get(f"{RUNS_URL}/{created.json()['id']}").json()
        assert run["status"] == "completed", run
        return run

    def outcomes(self, run: dict[str, Any]) -> dict[str, str]:
        return {result["ticker"]: result["outcome"] for result in run["results"]}


@pytest.fixture
def runs(client: TestClient, db_session: Session) -> Runs:
    return Runs(client, db_session)


def test_run_for_the_midcap_universe_adds_to_that_universe_only(runs: Runs) -> None:
    run = runs.start("ZZTOP", universe="sp_midcap_400")

    assert run["universe"] == "sp_midcap_400"
    assert "S&P MidCap 400 universe" in run["prompt"]
    assert "S&P MidCap 400 index" in run["prompt"]
    assert runs.outcomes(run) == {"ZZTOP": "added"}
    assert lists_in(runs.session, "ZZTOP") == {"sp_midcap_400"}


def test_run_without_a_named_universe_is_for_the_sp500(runs: Runs) -> None:
    run = runs.start("ZZTOP")

    assert run["universe"] == "sp500"
    assert "S&P 500 universe" in run["prompt"]
    assert lists_in(runs.session, "ZZTOP") == {"sp500"}


@pytest.mark.parametrize(
    ("options", "excluded"),
    [
        ({}, ["BOTH", "LARGE", "WATCH"]),
        ({"universe": "sp_midcap_400"}, ["BOTH", "MID"]),
        ({"target": "watchlist"}, ["BOTH", "LARGE", "WATCH"]),
        (CRYPTO, ["BTC-USD"]),
    ],
    ids=["S&P 500", "S&P MidCap 400", "watchlist", "Crypto"],
)
def test_ai_is_told_which_tickers_to_leave_out(
    runs: Runs, options: dict[str, Any], excluded: list[str]
) -> None:
    add_stock(runs.session, "LARGE")
    add_stock(runs.session, "MID", "sp_midcap_400")
    add_stock(runs.session, "BOTH", "sp500", "sp_midcap_400")
    add_stock(runs.session, "WATCH", "watchlist")
    _add_asset(runs.session, "BTC-USD", category="crypto")

    runs.start(**options)

    assert [sorted(tickers) for tickers in runs.agent.exclude_calls] == [excluded]


def test_stock_of_the_other_universe_joins_without_a_second_record(runs: Runs) -> None:
    add_stock(runs.session, "LARGE")

    run = runs.start("LARGE", universe="sp_midcap_400")

    assert runs.outcomes(run) == {"LARGE": "added"}
    assert lists_in(runs.session, "LARGE") == {"sp500", "sp_midcap_400"}
    assert len(runs.session.scalars(select(Asset)).all()) == 1


def test_watchlist_run_adds_a_midcap_stock_and_leaves_it_in_its_universe(runs: Runs) -> None:
    add_stock(runs.session, "EMERG", "sp_midcap_400")

    run = runs.start("EMERG", target="watchlist")

    assert runs.outcomes(run) == {"EMERG": "added"}
    assert lists_in(runs.session, "EMERG") == {"sp_midcap_400", "watchlist"}


@pytest.mark.parametrize("options", [{}, {"universe": "sp_midcap_400"}, {"target": "watchlist"}])
def test_stock_already_in_the_list_is_skipped(runs: Runs, options: dict[str, str]) -> None:
    add_stock(runs.session, "EMERG", "sp500", "sp_midcap_400", "watchlist")

    run = runs.start("EMERG", **options)

    assert runs.outcomes(run) == {"EMERG": "skipped-duplicate"}


def test_stock_being_removed_from_the_universe_is_not_added_again(runs: Runs) -> None:
    add_stock(runs.session, "LEAVE", "sp_midcap_400")
    mark(runs.session, "LEAVE", asset_list="sp_midcap_400")

    run = runs.start("LEAVE", universe="sp_midcap_400")

    assert runs.outcomes(run) == {"LEAVE": "skipped-duplicate"}


def test_target_blocks_stock_runs_of_its_own_universe_only(runs: Runs) -> None:
    runs.client.put("/api/v1/universe/target", json={"stocks": 130})

    refused = runs.client.post(RUNS_URL, json={**STOCKS, "universe": "sp500"})
    run = runs.start("ZZTOP", universe="sp_midcap_400")

    assert refused.status_code == 409
    assert "monthly update" in refused.json()["detail"]
    assert runs.outcomes(run) == {"ZZTOP": "added"}


def test_target_of_the_midcap_universe_blocks_its_stock_runs(runs: Runs) -> None:
    target = {"universe": "sp_midcap_400", "stocks": 100}
    runs.client.put("/api/v1/universe/target", json=target)
    request = {**STOCKS, "universe": "sp_midcap_400"}

    refused = runs.client.post(RUNS_URL, json=request)

    assert refused.status_code == 409
    assert runs.client.get(RUNS_URL).json() == []
    runs.start("ZZTOP")
    runs.start(**CRYPTO)
    runs.client.put("/api/v1/universe/target", json={**target, "stocks": None})
    runs.start(universe="sp_midcap_400")


def test_run_from_before_reports_the_sp500(runs: Runs) -> None:
    run = RecommendationRun(
        status="completed", model="m", requested_count=1, requested_categories=["stock"]
    )
    runs.session.add(run)
    runs.session.flush()

    assert runs.client.get(f"{RUNS_URL}/{run.id}").json()["universe"] == "sp500"


def test_run_for_the_crypto_universe_suggests_and_adds_only_crypto(runs: Runs) -> None:
    for universe in ("sp500", "sp_midcap_400"):
        runs.client.put("/api/v1/universe/target", json={"universe": universe, "stocks": 100})
    runs.provider = _crypto_provider()

    run = runs.start("ETH-USD", **CRYPTO)

    assert (run["universe"], run["requested_categories"]) == ("crypto", ["crypto"])
    assert "Propose only crypto" in run["prompt"]
    assert "index" not in run["prompt"] and "sector" not in run["prompt"]
    assert runs.outcomes(run) == {"ETH-USD": "added"}
    assert lists_in(runs.session, "ETH-USD") == {"crypto"}


@pytest.mark.parametrize(
    "options",
    [
        {"universe": "sp500", "categories": ["crypto"]},
        {"universe": "sp_midcap_400", "categories": ["stock", "crypto"]},
        {"universe": "crypto", "categories": ["stock"]},
    ],
)
def test_run_whose_category_does_not_fit_the_universe_is_refused(
    runs: Runs, options: dict[str, Any]
) -> None:
    assert runs.client.post(RUNS_URL, json={"count": 1, **options}).status_code == 422
    assert runs.client.get(RUNS_URL).json() == []


def test_proposed_crypto_is_not_stored_by_a_run_for_stocks(runs: Runs) -> None:
    runs.provider = _crypto_provider()

    run = runs.start("ETH-USD")

    assert "added" not in runs.outcomes(run).values()
    assert runs.session.scalars(select(Asset)).all() == []


def test_run_queued_before_the_crypto_universe_existed_still_completes(runs: Runs) -> None:
    runs.start()
    run = RecommendationRun(
        status="queued", model="m", requested_count=1, requested_categories=["stock", "crypto"]
    )
    runs.session.add(run)
    runs.session.flush()

    recommendations_service.execute_run(
        runs.session, run.id, runs.agent, _provider(), StubBroker(), _fundamentals()
    )

    assert run.status == "completed"
    assert runs.agent.recommend_calls[-1][0] == ["stock"]
