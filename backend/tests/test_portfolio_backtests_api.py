"""The endpoints of portfolio backtests and the list they share with bot backtests."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from tests.backtest_fixtures import add_result, add_stock, create_run
from tests.conftest import FakeClients
from tests.portfolio_backtest_fixtures import TICKERS, add_stocks, create_portfolio_run
from tests.test_auth import auth_on  # noqa: F401  (fixture)
from tests.test_backtests_api import URL, _Runner
from tests.test_user_ownership import _admin, _alice, _bob, users  # noqa: F401  (fixture)

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.api.app import app
from cadence.backtests import portfolio_service, service, worker
from cadence.backtests.background import get_backtest_runner
from cadence.backtests.bars import StubHistoricalBars
from cadence.backtests.constants import (
    PORTFOLIO_RESULT_LIMITS,
    BacktestStatus,
)
from cadence.backtests.models import BacktestRun, PortfolioBacktestResult
from cadence.config import settings
from cadence.credentials.service import KeySet

PORTFOLIO_URL = f"{URL}/portfolio"
SERIES_BEFORE_SCHEDULES = [
    "main",
    "broader",
    "shorter_lookback",
    "without_indicators",
    "equal_weight",
    "spy",
    "main_10bps",
    "equal_weight_10bps",
]
SUCCEEDED = BacktestStatus.SUCCEEDED


@pytest.fixture(autouse=True)
def runner(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Runner]:
    monkeypatch.setattr(settings, "BACKTESTS_ENABLED", True)
    fake = _Runner()
    app.dependency_overrides[get_backtest_runner] = lambda: fake
    add_stocks(db_session)
    yield fake


def _completed_run(session: Session, **changes: Any) -> BacktestRun:
    run = create_portfolio_run(session, **changes)
    worker.execute_run(session, run.id, StubHistoricalBars())
    return session.get_one(BacktestRun, run.id, populate_existing=True)


def _remove_schedules(session: Session, run: BacktestRun) -> None:
    """Leave the run as it was stored before weekly and daily were simulated."""
    session.execute(
        delete(PortfolioBacktestResult).where(
            PortfolioBacktestResult.run_id == run.id,
            PortfolioBacktestResult.series.not_in(SERIES_BEFORE_SCHEDULES),
        )
    )


def _run_count(session: Session) -> int:
    return session.execute(select(func.count()).select_from(BacktestRun)).scalar_one()


# Starting ------------------------------------------------------------------------------
def test_a_run_without_choices_is_queued_with_the_default_settings(
    client: TestClient, runner: _Runner
) -> None:
    response = client.post(PORTFOLIO_URL, json={})
    assert response.status_code == 202
    body = response.json()
    assert (body["kind"], body["status"], body["combinations_total"]) == ("portfolio", "queued", 17)
    chosen = body["settings"]
    assert (chosen["start"], chosen["feed"], chosen["initial_capital"]) == (
        "2017-02-01",
        "sip",
        10_000.0,
    )
    assert chosen["costs"] == {"fee_bps": 0.0, "slippage_bps": 3.0}
    assert chosen["is_default"] is True
    assert [stock["ticker"] for stock in chosen["stocks"]] == TICKERS
    assert body["result"] is None
    assert runner.submitted == [uuid.UUID(body["id"])]


def test_the_default_start_follows_the_chosen_feed(client: TestClient) -> None:
    chosen = client.post(PORTFOLIO_URL, json={"feed": "iex"}).json()["settings"]
    assert (chosen["start"], chosen["is_default"]) == ("2021-08-02", False)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"start": "2016-06-01"}, "2017-02-01"),
        ({"initial_capital": 1_000}, "5,000 USD"),
        ({"end": "2999-01-01"}, "before today"),
    ],
)
def test_a_broken_limit_is_named_and_creates_no_run(
    client: TestClient,
    db_session: Session,
    runner: _Runner,
    changes: dict[str, Any],
    reason: str,
) -> None:
    response = client.post(PORTFOLIO_URL, json=changes)
    assert response.status_code == 422
    assert reason in response.json()["detail"]
    assert (_run_count(db_session), runner.submitted) == (0, [])


@pytest.mark.parametrize("changes", [{"slippage_bps": -1}, {"feed": "otc"}, {"variants": []}])
def test_malformed_settings_are_rejected(client: TestClient, changes: dict[str, Any]) -> None:
    assert client.post(PORTFOLIO_URL, json=changes).status_code == 422


def test_a_user_without_alpaca_keys_is_told_which_are_missing(
    client: TestClient,
    fake_clients: FakeClients,
    db_session: Session,
    runner: _Runner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ALPACA_STUB", False)
    fake_clients.keys[LEGACY_OWNER_ID] = KeySet(owner=LEGACY_OWNER_ID)
    response = client.post(PORTFOLIO_URL, json={})
    assert response.status_code == 409
    assert (response.json()["code"], response.json()["missing"]) == ("missing_keys", ["alpaca"])
    assert (_run_count(db_session), runner.submitted) == (0, [])


def test_the_options_hold_the_defaults_of_the_portfolio_form(client: TestClient) -> None:
    options = client.get(f"{URL}/options").json()["portfolio"]
    assert options.pop("end") < service.market_today().isoformat()
    assert options == {
        "earliest_starts": {"sip": "2017-02-01", "iex": "2021-08-02"},
        "initial_capital": 10_000.0,
        "min_initial_capital": 5_000.0,
        "fee_bps": 0.0,
        "slippage_bps": 3.0,
        "feed": "sip",
    }


@pytest.mark.parametrize(("method", "path"), [("POST", ""), ("GET", "/{run}")])
def test_the_endpoints_answer_404_while_switched_off(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    runner: _Runner,
    method: str,
    path: str,
) -> None:
    run = create_portfolio_run(db_session)
    monkeypatch.setattr(settings, "BACKTESTS_ENABLED", False)
    url = PORTFOLIO_URL + path.format(run=run.id)
    assert client.request(method, url, json={}).status_code == 404
    assert runner.submitted == []


# Reading -------------------------------------------------------------------------------
def test_a_succeeded_run_shows_checks_effect_and_the_eight_monthly_series(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    body = client.get(f"{PORTFOLIO_URL}/{run.id}").json()
    result = body["result"]

    assert [row["series"] for row in result["series"]] == SERIES_BEFORE_SCHEDULES
    figures = {row["series"]: row["figures"] for row in result["series"]}
    assert [check["number"] for check in result["checks"]] == [1, 2, 3, 4, 5, 6]
    first = result["checks"][0]
    assert first["comparisons"] == [
        {
            "measure": "total_return",
            "series": "main",
            "value": figures["main"]["total_return"],
            "reference_series": "equal_weight",
            "reference_value": figures["equal_weight"]["total_return"],
        }
    ]
    assert first["passed"] is (
        figures["main"]["total_return"] > figures["equal_weight"]["total_return"]
    )
    assert result["indicator_effect"]["max_drawdown"] == pytest.approx(
        figures["main"]["max_drawdown"] - figures["without_indicators"]["max_drawdown"]
    )
    assert result["series"][0]["daily_values"][0][0] == "2024-01-02"
    assert body["limits"] == list(PORTFOLIO_RESULT_LIMITS)
    assert len(body["coverage"]) == len(TICKERS)


def test_a_succeeded_run_compares_both_versions_on_three_schedules(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    schedules = client.get(f"{PORTFOLIO_URL}/{run.id}").json()["result"]["schedules"]
    stored = {
        series.value: row.figures
        for series, row in portfolio_service.results(db_session, run.id).items()
    }
    assert [
        (row["version"], row["schedule"], row["figures"], row["higher_cost_return"])
        for row in schedules
    ] == [
        (version, schedule, stored[normal], stored[f"{normal}_10bps"]["total_return"])
        for version, schedule, normal in (
            ("with_indicators", "monthly", "main"),
            ("with_indicators", "weekly", "main_weekly"),
            ("with_indicators", "daily", "main_daily"),
            ("without_indicators", "monthly", "without_indicators"),
            ("without_indicators", "weekly", "without_indicators_weekly"),
            ("without_indicators", "daily", "without_indicators_daily"),
        )
    ]


def test_a_run_from_before_the_schedules_only_lacks_the_comparison(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    result = client.get(f"{PORTFOLIO_URL}/{run.id}").json()["result"]
    _remove_schedules(db_session, run)
    older = client.get(f"{PORTFOLIO_URL}/{run.id}").json()["result"]
    assert older == {**result, "schedules": []}


def test_a_cancelled_run_shows_no_result(client: TestClient, db_session: Session) -> None:
    run = _completed_run(db_session)
    run.status = BacktestStatus.CANCELLED
    db_session.flush()
    assert client.get(f"{PORTFOLIO_URL}/{run.id}").json()["result"] is None


def test_the_list_holds_both_kinds_with_their_type(
    client: TestClient, db_session: Session
) -> None:
    portfolio = create_portfolio_run(db_session)
    add_stock(db_session, "AAPL")
    bots = create_run(db_session, status=SUCCEEDED)
    add_result(db_session, bots, total_return=0.05)

    body = client.get(URL).json()
    assert body["total"] == 2
    items = {item["kind"]: item for item in body["items"]}
    assert items["bots"]["id"] == str(bots.id)
    assert items["bots"]["best"]["selection"]["total_return"] == 0.05
    assert items["portfolio"]["id"] == str(portfolio.id)
    assert items["portfolio"]["stock_count"] == len(TICKERS)
    assert "best" not in items["portfolio"]


def test_a_run_of_the_other_kind_is_not_found(client: TestClient, db_session: Session) -> None:
    add_stock(db_session, "AAPL")
    bots, portfolio = create_run(db_session), create_portfolio_run(db_session)
    assert client.get(f"{URL}/{portfolio.id}").status_code == 404
    assert client.get(f"{PORTFOLIO_URL}/{bots.id}").status_code == 404


# Cancelling and deleting ---------------------------------------------------------------
def test_a_running_portfolio_backtest_can_be_cancelled_and_deleted(
    client: TestClient, db_session: Session, runner: _Runner
) -> None:
    run = create_portfolio_run(db_session, status=BacktestStatus.RUNNING)
    response = client.post(f"{URL}/{run.id}/cancel")
    assert response.status_code == 200
    assert (response.json()["kind"], response.json()["status"]) == ("portfolio", "cancelled")
    assert runner.cancelled == [run.id]
    assert client.delete(f"{URL}/{run.id}").status_code == 204
    assert client.get(f"{PORTFOLIO_URL}/{run.id}").status_code == 404


# Ownership -----------------------------------------------------------------------------
def test_only_the_owner_and_an_admin_can_read_a_run(
    client: TestClient,
    db_session: Session,
    users: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    run = create_portfolio_run(db_session, owner=users["alice"])
    url = f"{PORTFOLIO_URL}/{run.id}"
    statuses = [
        client.get(url, headers=headers).status_code for headers in (_alice(), _admin(), _bob())
    ]
    assert statuses == [200, 200, 404]
