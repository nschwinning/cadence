"""The report ZIP of a portfolio backtest."""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from tests.portfolio_backtest_fixtures import TICKERS, create_portfolio_run
from tests.test_auth import auth_on  # noqa: F401  (fixture)
from tests.test_backtests_api import URL, _files, _rows
from tests.test_portfolio_backtests_api import (  # noqa: F401  (fixture)
    _completed_run,
    _remove_schedules,
    runner,
)
from tests.test_user_ownership import _alice, users  # noqa: F401  (fixture)

from cadence.assets.category import UniverseKey
from cadence.backtests import portfolio_service
from cadence.backtests.constants import (
    PORTFOLIO_RESULT_LIMITS,
    BacktestStatus,
    PortfolioSeries,
    series_of,
)
from cadence.backtests.models import BacktestRun

DEFAULT_NOTE = "Only a run with default settings counts"
SCHEDULE_HEADING = "## Monthly, weekly and daily rebalancing\n"


def _report(client: TestClient, run: BacktestRun) -> dict[str, str]:
    response = client.get(f"{URL}/{run.id}/report")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    return _files(response.content)


def test_the_report_holds_every_stored_order_and_ranking(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    files = _report(client, run)
    results = portfolio_service.results(db_session, run.id)
    assert set(files) == {
        "report.md",
        "settings.json",
        "figures.csv",
        "daily_values.csv",
        "rankings.csv",
        "orders.csv",
        "data_coverage.csv",
    }

    def text(value: object) -> str:
        return "" if value is None else str(value)

    assert [tuple(row.values()) for row in _rows(files["orders.csv"])] == [
        (
            series,
            order["day"],
            order["ticker"],
            order["side"],
            text(order["quantity"]),
            text(order["price"]),
            text(order["cost"]),
            order["reason"],
        )
        for series, result in results.items()
        for order in result.orders
    ]
    assert [
        (row["series"], row["decision_day"], row["ticker"], row["rank"], row["action"])
        for row in _rows(files["rankings.csv"])
    ] == [
        (series, ranking["day"], row["ticker"], text(row["rank"]), text(row["action"]))
        for series, result in results.items()
        for ranking in result.rankings
        for row in ranking["stocks"]
    ]
    assert len(_rows(files["daily_values.csv"])) == sum(
        len(result.daily_values) for result in results.values()
    )
    assert [row["series"] for row in _rows(files["figures.csv"])] == series_of(UniverseKey.SP500)
    assert [row["ticker"] for row in _rows(files["data_coverage.csv"])] == TICKERS
    assert json.loads(files["settings.json"]) == run.settings


def test_the_summary_states_settings_checks_figures_and_limits(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    summary = _report(client, run)["report.md"]
    checks = client.get(f"{URL}/portfolio/{run.id}").json()["result"]["checks"]
    assert "Period: 2024-01-02 to 2025-01-02" in summary
    assert "slippage 3 bps" in summary
    for check in checks:
        verdict = "passed" if check["passed"] else "not passed"
        assert f"{check['number']}. **{verdict}**: {check['description']}" in summary
    main = portfolio_service.results(db_session, run.id)[PortfolioSeries.MAIN].figures
    assert f"| Main | {main['total_return']:.2%} |" in summary
    assert "| Series | 2024 | 2025* |" in summary
    assert DEFAULT_NOTE in summary
    for limit in PORTFOLIO_RESULT_LIMITS:
        assert limit in summary


def test_the_summary_compares_the_schedules_and_says_when_another_one_counts(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    summary = _report(client, run)["report.md"]
    section = summary.split(SCHEDULE_HEADING)[1].split("\n## ")[0]
    rows = [line.split(" | ") for line in section.splitlines() if "indicators |" in line]
    assert [(row[0].removeprefix("| "), row[1]) for row in rows] == [
        (version, schedule)
        for version in ("With indicators", "Without indicators")
        for schedule in ("Monthly", "Weekly", "Daily")
    ]
    results = portfolio_service.results(db_session, run.id)
    weekly = results[PortfolioSeries.MAIN_WEEKLY].figures
    expensive = results[PortfolioSeries.MAIN_WEEKLY_10BPS].figures
    assert rows[1][2] == f"{weekly['total_return']:.2%}"
    assert rows[1][8] == str(weekly["orders"])
    assert rows[1][10] == f"{expensive['total_return']:.2%} |"
    assert "makes a lucky result more likely" in section
    assert "in both halves of the period and at 10 bps slippage" in section


def test_the_other_tables_of_the_summary_stay_monthly(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    summary = _report(client, run)["report.md"]
    before, comparison = summary.split(SCHEDULE_HEADING)
    _remove_schedules(db_session, run)
    older = _report(client, run)["report.md"]
    assert older == before + "## " + comparison.split("\n## ", 1)[1]


def test_a_run_with_default_settings_carries_no_note(
    client: TestClient, db_session: Session
) -> None:
    run = _completed_run(db_session)
    run.settings = {**run.settings, "is_default": True}
    db_session.flush()
    assert DEFAULT_NOTE not in _report(client, run)["report.md"]


def test_the_report_names_no_user_and_no_key(
    client: TestClient,
    db_session: Session,
    users: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    run = _completed_run(db_session, owner=users["alice"])
    content = client.get(f"{URL}/{run.id}/report", headers=_alice()).content
    text = "\n".join(_files(content).values()).lower()
    for private in ("alice", str(users["alice"]), "key-id-1", "secret"):
        assert private not in text


@pytest.mark.parametrize("status", [s for s in BacktestStatus if s != BacktestStatus.SUCCEEDED])
def test_an_unfinished_run_has_no_report(
    client: TestClient, db_session: Session, status: BacktestStatus
) -> None:
    run = create_portfolio_run(db_session, status=status)
    assert client.get(f"{URL}/{run.id}/report").status_code == 409
