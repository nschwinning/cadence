"""Stocks of a second universe in bots, orchestrators, backtests and the dashboard."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.asset_list_fixtures import mark
from tests.backtest_fixtures import add_stock
from tests.fakes import FakeOrchestratorAgent
from tests.portfolio_backtest_fixtures import add_stocks, create_portfolio_run
from tests.test_backtests_api import URL as BACKTESTS_URL
from tests.test_backtests_api import _payload, _Runner
from tests.test_bot_orchestrator_runs import _deploy, _execute, _orchestrator
from tests.test_dashboard_overview import _TODAY, _overview
from tests.test_portfolio_backtest_report import _report

from cadence.api.app import app
from cadence.assets.category import UniverseKey
from cadence.assets.models import Asset
from cadence.backtests import portfolio_service, worker
from cadence.backtests.background import get_backtest_runner
from cadence.backtests.bars import StubHistoricalBars
from cadence.backtests.constants import PortfolioSeries
from cadence.backtests.models import BacktestRun
from cadence.bot_orchestrator.agent import OrchestratorDecision
from cadence.config import settings
from cadence.price_history import service as price_history_service
from cadence.strategy_bots.models import BotSession

BOTS_URL = "/api/v1/bots/sessions"
MIDCAP = UniverseKey.SP_MIDCAP_400


@pytest.fixture
def lists(db_session: Session) -> None:
    """Two stocks per universe, one in both, one only on the watchlist."""
    add_stock(db_session, "AAPL", "sp500")
    add_stock(db_session, "MSFT", "sp500")
    add_stock(db_session, "MID1", "sp_midcap_400")
    add_stock(db_session, "MID2", "sp_midcap_400")
    add_stock(db_session, "BOTH", "sp500", "sp_midcap_400")
    add_stock(db_session, "WATCH", "watchlist")
    add_stock(db_session, "WEAK", "sp_midcap_400", eligible=False)


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch, db_session: Session) -> Iterator[None]:
    monkeypatch.setattr(settings, "BACKTESTS_ENABLED", True)
    app.dependency_overrides[get_backtest_runner] = _Runner
    yield
    app.dependency_overrides.pop(get_backtest_runner, None)


# --- Bots ---------------------------------------------------------------------------


def _bot(**changes: Any) -> dict[str, Any]:
    return {
        "strategy_key": "ma_crossover",
        "initial_capital": 10_000,
        "benchmark": "SP500",
        "strategy_params": {"fast_period": 5, "slow_period": 12},
        **changes,
    }


def _tickers(client: TestClient, bot_id: str) -> list[str]:
    symbols = client.get(f"{BOTS_URL}/{bot_id}").json()["symbols"]
    return sorted(symbol["ticker"] for symbol in symbols)


@pytest.mark.parametrize(
    ("choice", "tickers"),
    [
        ({"tickers": ["AAPL", "MID1"]}, ["AAPL", "MID1"]),
        ({"whole_universe": "sp_midcap_400"}, ["BOTH", "MID1", "MID2"]),
        ({"whole_universe": "sp500"}, ["AAPL", "BOTH", "MSFT"]),
        ({"whole_universe": True}, ["AAPL", "BOTH", "MSFT"]),
    ],
)
def test_bot_trades_single_stocks_or_all_stocks_of_one_universe(
    client: TestClient, lists: None, choice: dict[str, Any], tickers: list[str]
) -> None:
    response = client.post(BOTS_URL, json=_bot(**choice))

    assert response.status_code == 201, response.text
    assert _tickers(client, response.json()["id"]) == tickers


def test_bot_keeps_a_stock_removed_from_the_universe_and_a_new_one_leaves_it_out(
    client: TestClient, db_session: Session, lists: None
) -> None:
    before = client.post(BOTS_URL, json=_bot(whole_universe="sp_midcap_400")).json()["id"]
    mark(db_session, "MID1", asset_list="sp_midcap_400")
    after = client.post(BOTS_URL, json=_bot(whole_universe="sp_midcap_400")).json()["id"]

    assert _tickers(client, before) == ["BOTH", "MID1", "MID2"]
    assert _tickers(client, after) == ["BOTH", "MID2"]


@pytest.mark.parametrize(
    "choice", [{"whole_universe": "sp_midcap_400"}, {"tickers": ["WATCH"]}]
)
def test_bot_without_an_available_stock_is_refused(
    client: TestClient, db_session: Session, choice: dict[str, Any]
) -> None:
    add_stock(db_session, "AAPL", "sp500")
    add_stock(db_session, "WATCH", "watchlist")

    response = client.post(BOTS_URL, json=_bot(**choice))

    assert response.status_code == 422, response.text
    assert db_session.scalar(select(func.count()).select_from(BotSession)) == 0


def test_bot_backtest_stores_the_eligible_stocks_of_one_universe(
    client: TestClient, lists: None, runner: None
) -> None:
    def stocks(**changes: Any) -> list[str]:
        response = client.post(BACKTESTS_URL, json=_payload(**changes))
        assert response.status_code == 202, response.text
        return [stock["ticker"] for stock in response.json()["settings"]["stocks"]]

    assert stocks(tickers=None, universe="sp_midcap_400") == ["BOTH", "MID1", "MID2"]
    assert stocks(tickers=None) == ["AAPL", "BOTH", "MSFT"]
    assert stocks(tickers=["AAPL", "MID1"]) == ["AAPL", "MID1"]


def test_bot_backtest_on_an_empty_universe_is_refused(
    client: TestClient, db_session: Session, runner: None
) -> None:
    add_stock(db_session, "AAPL", "sp500")

    response = client.post(
        BACKTESTS_URL, json=_payload(tickers=None, universe="sp_midcap_400")
    )

    assert response.status_code == 422
    assert db_session.scalar(select(func.count()).select_from(BacktestRun)) == 0


# --- Orchestrator -------------------------------------------------------------------


def test_orchestrator_sees_and_deploys_only_sp500_stocks(
    db_session: Session, lists: None
) -> None:
    decision = OrchestratorDecision(
        market_summary="calm",
        stops=[],
        deploys=[
            _deploy("ma_crossover_algo6", ["MID1"], 2_000),
            _deploy("ma_crossover_algo6", ["WATCH"], 2_000),
            _deploy("ma_crossover_algo6", ["AAPL"], 2_000),
        ],
    )

    run = _execute(db_session, _orchestrator(db_session), FakeOrchestratorAgent(decision=decision))

    assert run.briefing is not None
    briefed = {stock["ticker"] for stock in run.briefing["candidates"]}
    assert briefed == {"AAPL", "MSFT", "BOTH"}
    bots = db_session.scalars(select(BotSession)).all()
    assert [[symbol.ticker for symbol in bot.symbols] for bot in bots] == [["AAPL"]]
    assert run.rejected is not None
    assert len(run.rejected) == 2
    assert all("not eligible" in rejected["reason"] for rejected in run.rejected)


# --- Portfolio backtests -------------------------------------------------------------


def _add_midcap(session: Session, count: int) -> list[str]:
    tickers = [f"M{number:02}" for number in range(count)]
    for ticker in tickers:
        add_stock(session, ticker, "sp_midcap_400")
    return tickers


def test_portfolio_backtest_uses_and_reports_its_universe(
    client: TestClient, db_session: Session, runner: None
) -> None:
    add_stocks(db_session)
    midcap = _add_midcap(db_session, 30)

    body = client.post(
        f"{BACKTESTS_URL}/portfolio", json={"universe": "sp_midcap_400"}
    ).json()

    assert [stock["ticker"] for stock in body["settings"]["stocks"]] == midcap
    assert body["settings"]["universe"] == "sp_midcap_400"
    [listed] = client.get(BACKTESTS_URL).json()["items"]
    assert listed["universe"] == "sp_midcap_400"


def test_portfolio_backtest_needs_thirty_eligible_stocks_of_its_universe(
    client: TestClient, db_session: Session, runner: None
) -> None:
    add_stocks(db_session)
    _add_midcap(db_session, 12)

    response = client.post(f"{BACKTESTS_URL}/portfolio", json={"universe": "sp_midcap_400"})

    assert response.status_code == 422
    assert "12 stocks of the S&P MidCap 400 universe" in response.text
    assert "30" in response.text
    assert db_session.scalar(select(func.count()).select_from(BacktestRun)) == 0


def test_midcap_backtest_is_compared_with_mdy_instead_of_spy(
    client: TestClient, db_session: Session, runner: None
) -> None:
    _add_midcap(db_session, 30)
    run = create_portfolio_run(db_session, universe=MIDCAP)

    worker.execute_run(db_session, run.id, StubHistoricalBars())

    run = db_session.get_one(BacktestRun, run.id, populate_existing=True)
    assert (run.status, run.error) == ("succeeded", None)
    series = set(portfolio_service.results(db_session, run.id))
    assert PortfolioSeries.MDY in series
    assert PortfolioSeries.SPY not in series
    report = _report(client, run)["report.md"]
    assert "- Universe: S&P MidCap 400" in report
    assert "The rules return more than MDY over the whole period" in report
    assert "SPY" not in report


def test_run_stored_before_the_universes_reports_the_sp500(
    client: TestClient, db_session: Session, runner: None
) -> None:
    add_stocks(db_session)
    run = create_portfolio_run(db_session)
    run.settings = {key: value for key, value in run.settings.items() if key != "universe"}
    db_session.flush()

    worker.execute_run(db_session, run.id, StubHistoricalBars())

    detail = client.get(f"{BACKTESTS_URL}/portfolio/{run.id}").json()
    assert detail["settings"]["universe"] == "sp500"
    stored = db_session.get_one(BacktestRun, run.id, populate_existing=True)
    report = _report(client, stored)["report.md"]
    assert "- Universe: S&P 500" in report
    assert "The rules return more than SPY over the whole period" in report


# --- Dashboard ----------------------------------------------------------------------


def test_dashboard_has_one_balance_per_universe_with_an_asset(db_session: Session) -> None:
    add_stock(db_session, "AAPL", "sp500")
    add_stock(db_session, "WATCH", "watchlist")
    db_session.add(
        Asset(
            ticker="BTC-USD",
            category="crypto",
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db_session.flush()
    only_large = _overview(db_session).universe_balances

    add_stock(db_session, "MID1", "sp_midcap_400")
    add_stock(db_session, "BOTH", "sp500", "sp_midcap_400", eligible=False)
    db_session.flush()
    both = _overview(db_session).universe_balances

    assert [(balance.universe, balance.total) for balance in only_large] == [
        ("sp500", 1),
        ("crypto", 1),
    ]
    assert [
        (balance.name, balance.total, balance.eligible, balance.ineligible) for balance in both
    ] == [("S&P 500", 2, 1, 1), ("S&P MidCap 400", 2, 1, 1), ("Crypto", 1, 1, 0)]


def test_performers_cover_every_universe_with_each_stock_once(
    db_session: Session, lists: None
) -> None:
    growth = {"AAPL": 10.0, "MID1": 20.0, "BOTH": 30.0}
    for asset in db_session.scalars(select(Asset).where(Asset.ticker.in_(growth))):
        price_history_service.store_closes(
            db_session,
            asset.id,
            [(_TODAY - timedelta(days=20), 100.0), (_TODAY, 100.0 + growth[asset.ticker])],
        )

    performers = _overview(db_session).universe_performers

    assert [performer.ticker for performer in performers.best] == ["BOTH", "MID1", "AAPL"]
