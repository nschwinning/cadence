"""The backtest endpoints and the report download."""

from __future__ import annotations

import csv
import json
import uuid
from collections.abc import Iterator
from io import BytesIO, StringIO
from typing import Any
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.backtest_fixtures import (
    OTHER_PRESET,
    PRESET,
    add_result,
    add_stock,
    create_run,
)
from tests.conftest import FakeClients
from tests.test_auth import auth_on  # noqa: F401  (fixture)
from tests.test_user_ownership import _admin, _alice, _bob, users  # noqa: F401  (fixture)

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.api.app import app
from cadence.backtests import worker
from cadence.backtests.background import get_backtest_runner
from cadence.backtests.bars import StubHistoricalBars
from cadence.backtests.constants import RESULT_LIMITS, BacktestSegment, BacktestStatus
from cadence.backtests.models import BacktestResult, BacktestRun, BacktestTrade
from cadence.config import settings
from cadence.credentials.service import KeySet

URL = "/api/v1/backtests"
SUCCEEDED = BacktestStatus.SUCCEEDED


class _Runner:
    def __init__(self) -> None:
        self.submitted: list[uuid.UUID] = []
        self.cancelled: list[uuid.UUID] = []

    def submit(self, run_id: uuid.UUID) -> None:
        self.submitted.append(run_id)

    def cancel(self, run_id: uuid.UUID) -> None:
        self.cancelled.append(run_id)


@pytest.fixture(autouse=True)
def runner(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Runner]:
    monkeypatch.setattr(settings, "BACKTESTS_ENABLED", True)
    fake = _Runner()
    app.dependency_overrides[get_backtest_runner] = lambda: fake
    add_stock(db_session, "AAPL")
    add_stock(db_session, "MSFT")
    yield fake


def _payload(**changes: Any) -> dict[str, Any]:
    return {
        "preset_keys": [PRESET],
        "bar_sizes": ["1Day"],
        "tickers": ["AAPL"],
        "start": "2025-01-01",
        "end": "2025-12-31",
        **changes,
    }


def _completed_run(session: Session) -> BacktestRun:
    """A run the worker has processed with the stub's bars."""
    run = create_run(session, preset_keys=[PRESET, OTHER_PRESET], tickers=["AAPL", "MSFT"])
    worker.execute_run(session, run.id, StubHistoricalBars())
    return session.get_one(BacktestRun, run.id, populate_existing=True)


# Switch --------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", ""),
        ("GET", ""),
        ("GET", "/options"),
        ("GET", "/{run}"),
        ("GET", "/{run}/results/{result}"),
        ("GET", "/{run}/results/{result}/trades"),
        ("GET", "/{run}/report"),
        ("POST", "/{run}/cancel"),
        ("DELETE", "/{run}"),
    ],
)
def test_every_endpoint_answers_404_while_switched_off(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    runner: _Runner,
    method: str,
    path: str,
) -> None:
    run = create_run(db_session, status=SUCCEEDED)
    result = add_result(db_session, run)
    monkeypatch.setattr(settings, "BACKTESTS_ENABLED", False)
    response = client.request(
        method,
        URL + path.format(run=run.id, result=result.id),
        json=_payload() if (method, path) == ("POST", "") else None,
    )
    assert response.status_code == 404
    assert runner.submitted == []


# Starting ------------------------------------------------------------------------------
def test_a_started_run_is_queued_with_its_combinations(
    client: TestClient, runner: _Runner
) -> None:
    response = client.post(
        URL,
        json=_payload(preset_keys=[PRESET, OTHER_PRESET], bar_sizes=["5Min", "1Day"]),
    )
    assert response.status_code == 202
    body = response.json()
    assert (body["status"], body["combinations_done"], body["combinations_total"]) == (
        "queued",
        0,
        4,
    )
    assert runner.submitted == [uuid.UUID(body["id"])]


def test_omitted_costs_and_split_use_the_defaults(client: TestClient) -> None:
    body = client.post(URL, json=_payload()).json()["settings"]
    assert body["costs"] == {"fee_bps": 0.0, "slippage_bps": 3.0}
    assert (body["initial_capital"], body["test_share"], body["feed"]) == (10_000.0, 0.3, "iex")


def test_null_tickers_choose_the_whole_universe(client: TestClient) -> None:
    body = client.post(URL, json=_payload(tickers=None)).json()
    assert [stock["ticker"] for stock in body["settings"]["stocks"]] == ["AAPL", "MSFT"]


@pytest.mark.parametrize(
    "changes",
    [
        {"preset_keys": ["nope"]},
        {"preset_keys": []},
        {"bar_sizes": ["1Min"]},
        {"tickers": ["NOPE"]},
        {"tickers": []},
        {"end": "2999-01-01"},
        {"start": "2015-01-01"},
        {"start": "2025-12-01"},
        {"initial_capital": 0},
        {"slippage_bps": -1},
        {"test_share": 1},
    ],
)
def test_invalid_settings_are_rejected(
    client: TestClient, db_session: Session, runner: _Runner, changes: dict[str, Any]
) -> None:
    assert client.post(URL, json=_payload(**changes)).status_code == 422
    assert db_session.scalar(select(func.count()).select_from(BacktestRun)) == 0
    assert runner.submitted == []


def test_a_run_above_the_work_limit_names_size_and_limit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "BACKTEST_MAX_BAR_EVALUATIONS", 100)
    response = client.post(URL, json=_payload())
    assert response.status_code == 422
    assert "needs 250 bar evaluations; the limit is 100" in response.json()["detail"]


def test_a_user_without_alpaca_keys_is_told_which_are_missing(
    client: TestClient,
    fake_clients: FakeClients,
    db_session: Session,
    runner: _Runner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ALPACA_STUB", False)
    fake_clients.keys[LEGACY_OWNER_ID] = KeySet(owner=LEGACY_OWNER_ID)
    response = client.post(URL, json=_payload())
    assert response.status_code == 409
    assert (response.json()["code"], response.json()["missing"]) == ("missing_keys", ["alpaca"])
    assert db_session.scalar(select(func.count()).select_from(BacktestRun)) == 0
    assert runner.submitted == []


def test_options_offer_the_last_full_year_and_the_limits(client: TestClient) -> None:
    body = client.get(f"{URL}/options").json()
    assert body["start"].endswith("-01-01")
    assert body["end"] == f"{body['start'][:4]}-12-31"
    assert body["max_bar_evaluations"] == settings.BACKTEST_MAX_BAR_EVALUATIONS
    assert body["bars_per_day"] == {"5Min": 78, "1Hour": 7, "1Day": 1}


# Reading -------------------------------------------------------------------------------
def test_the_list_shows_the_best_combination_with_its_test_result(
    client: TestClient, db_session: Session
) -> None:
    run = create_run(db_session, preset_keys=[PRESET, OTHER_PRESET], status=SUCCEEDED)
    add_result(db_session, run, preset=PRESET, total_return=0.05)
    add_result(db_session, run, preset=OTHER_PRESET, total_return=0.2)
    test = BacktestSegment.TEST
    add_result(db_session, run, preset=PRESET, segment=test, total_return=0.3)
    add_result(db_session, run, preset=OTHER_PRESET, segment=test, total_return=-0.1)

    body = client.get(URL).json()
    assert body["total"] == 1
    best = body["items"][0]["best"]
    assert best["preset_key"] == OTHER_PRESET
    assert (best["selection"]["total_return"], best["test"]["total_return"]) == (0.2, -0.1)


def test_a_queued_run_has_no_best_combination(client: TestClient, db_session: Session) -> None:
    create_run(db_session)
    assert client.get(URL).json()["items"][0]["best"] is None


def test_the_list_is_paged(client: TestClient, db_session: Session) -> None:
    for _ in range(3):
        create_run(db_session)
    body = client.get(URL, params={"limit": 2, "offset": 2}).json()
    assert (len(body["items"]), body["total"]) == (1, 3)


def test_a_run_shows_its_combinations_comparison_and_limits(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    body = client.get(f"{URL}/{run.id}").json()
    assert body["status"] == "succeeded"
    assert {row["preset_key"] for row in body["combinations"]} == {PRESET, OTHER_PRESET}
    assert body["limits"] == list(RESULT_LIMITS)
    assert [row["segment"] for row in body["segments"]] == ["selection", "test"]

    selection = next(row for row in body["comparisons"] if row["segment"] == "selection")
    first = body["combinations"][0]
    assert first["selection_excess"] == pytest.approx(
        first["selection"]["total_return"] - selection["equal_weight"]["total_return"]
    )
    assert "daily_values" not in selection["equal_weight"]


def test_a_result_shows_both_periods_whichever_of_them_is_opened(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    combination = client.get(f"{URL}/{run.id}").json()["combinations"][0]
    selection, test = (
        client.get(f"{URL}/{run.id}/results/{combination[segment]['id']}").json()
        for segment in ("selection", "test")
    )
    assert selection == test
    assert [row["segment"] for row in selection["segments"]] == ["selection", "test"]
    for row in selection["segments"]:
        days = [day for day, _ in row["daily_values"]]
        assert (days[0], days[-1]) == (row["first_day"], row["last_day"])
        assert [day for day, _ in row["equal_weight_values"]] == days
        assert [day for day, _ in row["market_values"]] == days
        assert row["excess"] == pytest.approx(
            row["figures"]["total_return"] - row["comparison"]["equal_weight"]["total_return"]
        )


def test_trades_are_paged_and_filtered_by_stock(client: TestClient, db_session: Session) -> None:
    run = create_run(db_session, status=SUCCEEDED)
    result = add_result(db_session, run, tickers=["AAPL", "AAPL", "MSFT"])
    url = f"{URL}/{run.id}/results/{result.id}/trades"
    assert client.get(url).json()["total"] == 3
    page = client.get(url, params={"ticker": "AAPL", "limit": 1, "offset": 1}).json()
    assert page["total"] == 2
    assert [trade["ticker"] for trade in page["items"]] == ["AAPL"]
    assert page["items"][0]["exit_reason"] == "take_profit"


@pytest.mark.parametrize("path", ["", "/trades"])
def test_a_result_of_another_run_is_not_found(
    client: TestClient, db_session: Session, path: str
) -> None:
    run, other = (create_run(db_session, status=SUCCEEDED) for _ in range(2))
    result = add_result(db_session, other)
    assert client.get(f"{URL}/{run.id}/results/{result.id}{path}").status_code == 404


# Cancelling and deleting ---------------------------------------------------------------
def test_cancelling_ends_the_run_and_its_process(
    client: TestClient, db_session: Session, runner: _Runner
) -> None:
    run = create_run(db_session, status=BacktestStatus.RUNNING)
    response = client.post(f"{URL}/{run.id}/cancel")
    assert (response.status_code, response.json()["status"]) == (200, "cancelled")
    assert runner.cancelled == [run.id]


def test_an_ended_run_cannot_be_cancelled(
    client: TestClient, db_session: Session, runner: _Runner
) -> None:
    run = create_run(db_session, status=SUCCEEDED)
    assert client.post(f"{URL}/{run.id}/cancel").status_code == 409
    assert runner.cancelled == []


def test_an_ended_run_can_be_deleted(client: TestClient, db_session: Session) -> None:
    run = create_run(db_session, status=BacktestStatus.FAILED)
    add_result(db_session, run, tickers=["AAPL"])
    assert client.delete(f"{URL}/{run.id}").status_code == 204
    assert client.get(f"{URL}/{run.id}").status_code == 404


def test_a_live_run_cannot_be_deleted(client: TestClient, db_session: Session) -> None:
    run = create_run(db_session, status=BacktestStatus.RUNNING)
    assert client.delete(f"{URL}/{run.id}").status_code == 409
    assert client.get(f"{URL}/{run.id}").status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", ""), ("GET", "/report"), ("POST", "/cancel"), ("DELETE", "")],
)
def test_an_unknown_run_is_not_found(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, f"{URL}/{uuid.uuid4()}{path}").status_code == 404


# Ownership -----------------------------------------------------------------------------
READS = ["", "/results/{result}", "/results/{result}/trades", "/report"]


@pytest.mark.parametrize("path", READS)
def test_only_the_owner_and_an_admin_can_read_a_run(
    client: TestClient,
    db_session: Session,
    users: dict[str, uuid.UUID],  # noqa: F811
    path: str,
) -> None:
    run = create_run(db_session, owner=users["alice"], status=SUCCEEDED)
    result = add_result(db_session, run)
    run.buy_and_hold = [
        {"bar_size": "1Day", "segment": "selection", "equal_weight": None, "market": None}
    ]
    db_session.flush()
    url = f"{URL}/{run.id}{path.format(result=result.id)}"
    statuses = [client.get(url, headers=headers).status_code
                for headers in (_alice(), _admin(), _bob())]
    assert statuses == [200, 200, 404]


@pytest.mark.parametrize(("method", "path"), [("POST", "/cancel"), ("DELETE", "")])
def test_nobody_else_can_change_a_run(
    client: TestClient,
    db_session: Session,
    users: dict[str, uuid.UUID],  # noqa: F811
    method: str,
    path: str,
) -> None:
    run = create_run(db_session, owner=users["alice"])
    url = f"{URL}/{run.id}{path}"
    assert client.request(method, url, headers=_bob()).status_code == 404
    assert client.request(method, url, headers=_admin()).status_code == 403
    db_session.refresh(run)
    assert run.status == "queued"


def test_a_list_holds_the_callers_runs_and_all_of_them_for_an_admin_who_asks(
    client: TestClient,
    db_session: Session,
    users: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    create_run(db_session, owner=users["alice"])
    everyone = {"scope": "all"}
    assert client.get(URL, headers=_alice()).json()["total"] == 1
    assert client.get(URL, headers=_bob()).json()["total"] == 0
    assert client.get(URL, headers=_admin()).json()["total"] == 0
    assert client.get(URL, headers=_admin(), params=everyone).json()["total"] == 1
    assert client.get(URL, headers=_bob(), params=everyone).status_code == 403


# Report --------------------------------------------------------------------------------
def _files(content: bytes) -> dict[str, str]:
    with ZipFile(BytesIO(content)) as archive:
        return {name: archive.read(name).decode() for name in archive.namelist()}


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(StringIO(text)))


def test_the_report_holds_every_stored_figure(client: TestClient, db_session: Session) -> None:
    run = _completed_run(db_session)
    response = client.get(f"{URL}/{run.id}/report")
    assert response.headers["content-type"] == "application/zip"
    assert f"-{str(run.id)[:8]}.zip" in response.headers["content-disposition"]
    files = _files(response.content)
    assert set(files) == {
        "report.md",
        "settings.json",
        "results.csv",
        "trades.csv",
        "daily_values.csv",
        "data_coverage.csv",
    }

    trades = _rows(files["trades.csv"])
    stored = db_session.scalar(
        select(func.count())
        .select_from(BacktestTrade)
        .join(BacktestResult)
        .where(BacktestResult.run_id == run.id)
    )
    assert len(trades) == stored
    assert stored
    assert trades[0]["entry_at_utc"].endswith("+00:00")

    results = _rows(files["results.csv"])
    assert len(results) == 4
    assert all(row["equal_weight_return_fraction"] for row in results)
    # 250 trading days for each of the two presets and the two buy-and-hold lines.
    daily_values = _rows(files["daily_values.csv"])
    assert len(daily_values) == 4 * 250
    assert {row["series"] for row in daily_values} == {"bot", "equal_weight", "spy"}
    assert [row["ticker"] for row in _rows(files["data_coverage.csv"])] == ["AAPL", "MSFT"]
    assert json.loads(files["settings.json"]) == run.settings


def test_the_readable_summary_states_settings_ranking_and_limits(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    summary = _files(client.get(f"{URL}/{run.id}/report").content)["report.md"]
    ranked = client.get(f"{URL}/{run.id}").json()["combinations"]
    assert "Period: 2025-01-01 to 2025-12-31" in summary
    assert "slippage 3 bps" in summary
    assert summary.index(f"| 1 | {ranked[0]['preset_name']} |") < summary.index(
        f"| 2 | {ranked[1]['preset_name']} |"
    )
    for limit in RESULT_LIMITS:
        assert limit in summary


def test_the_report_names_no_user_and_no_key(
    client: TestClient,
    db_session: Session,
    users: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    run = create_run(db_session, owner=users["alice"])
    worker.execute_run(db_session, run.id, StubHistoricalBars())
    content = client.get(f"{URL}/{run.id}/report", headers=_alice()).content
    text = "\n".join(_files(content).values()).lower()
    for private in ("alice", str(users["alice"]), "key-id-1", "secret"):
        assert private not in text


@pytest.mark.parametrize("status", [s for s in BacktestStatus if s is not SUCCEEDED])
def test_an_unfinished_run_has_no_report(
    client: TestClient, db_session: Session, status: BacktestStatus
) -> None:
    run = create_run(db_session, status=status)
    assert client.get(f"{URL}/{run.id}/report").status_code == 409
