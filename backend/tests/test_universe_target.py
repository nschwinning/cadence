"""The target size of the universe, its API, the stored updates, and when one is due."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.asset_list_fixtures import mark
from tests.backtest_fixtures import add_stock
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401

from cadence.assets.category import UniverseKey
from cadence.assets.models import Asset, AssetListEntry
from cadence.platform_settings.service import get_universe_target, set_universe_target
from cadence.universe import service
from cadence.universe.models import UniverseUpdate
from cadence.watchlist.constants import UpdateStatus

UPDATE_URL = "/api/v1/universe/update"
TARGET_URL = "/api/v1/universe/target"
UPDATES_URL = "/api/v1/universe/updates"

#: 11:15 in New York on Monday, 2 March 2026; 1 March was a Sunday.
MONDAY = datetime(2026, 3, 2, 16, 15, tzinfo=UTC)
TUESDAY = MONDAY + timedelta(days=1)
#: 11:15 in New York on Wednesday, 1 April 2026.
NEXT_MONTH = datetime(2026, 4, 1, 15, 15, tzinfo=UTC)


def test_state_without_a_target_names_the_index(client: TestClient, db_session: Session) -> None:
    add_stock(db_session, "AAPL")
    add_stock(db_session, "NEW", "watchlist")

    assert client.get(UPDATE_URL).json() == {
        "universe": "sp500",
        "baseline_index": "S&P 500",
        "target_stocks": None,
        "current_stocks": 1,
        "last_update": None,
    }


def test_crypto_and_stocks_being_removed_are_not_counted(
    client: TestClient, db_session: Session
) -> None:
    for ticker in ("AAPL", "LEAVE", "BTC-USD"):
        add_stock(db_session, ticker)
    mark(db_session, "LEAVE")
    coin = db_session.scalars(select(Asset).where(Asset.ticker == "BTC-USD")).one()
    coin.category, coin.lists = "crypto", [AssetListEntry(list="crypto")]
    db_session.flush()

    assert client.get(UPDATE_URL).json()["current_stocks"] == 1


@pytest.mark.parametrize("stocks", [55, 400])
def test_smallest_and_largest_target(client: TestClient, stocks: int) -> None:
    response = client.put(TARGET_URL, json={"stocks": stocks})

    assert response.status_code == 200
    assert response.json()["target_stocks"] == stocks
    assert response.json()["baseline_index"] == "S&P 500"


@pytest.mark.parametrize("stocks", [50, 54, 401, 500, 130.5, "many"])
def test_target_outside_the_range_is_422_and_keeps_the_previous_one(
    client: TestClient, stocks: object
) -> None:
    client.put(TARGET_URL, json={"stocks": 130})

    assert client.put(TARGET_URL, json={"stocks": stocks}).status_code == 422
    assert client.get(UPDATE_URL).json()["target_stocks"] == 130


def test_target_can_be_turned_off(client: TestClient, db_session: Session) -> None:
    client.put(TARGET_URL, json={"stocks": 130})

    assert client.put(TARGET_URL, json={"stocks": None}).json()["target_stocks"] is None
    assert get_universe_target(db_session, UniverseKey.SP500) is None


def test_only_admins_set_the_target_and_everyone_reads_it(
    client: TestClient, db_session: Session, auth_on: None  # noqa: F811
) -> None:
    admin, trader, viewer = (_bearer(_token(role)) for role in ("admin", "trader", "viewer"))
    assert client.put(TARGET_URL, json={"stocks": 130}, headers=admin).status_code == 200

    assert client.put(TARGET_URL, json={"stocks": 200}, headers=trader).status_code == 403

    state = client.get(UPDATE_URL, headers=viewer).json()
    assert (state["target_stocks"], state["baseline_index"]) == (130, "S&P 500")
    target = get_universe_target(db_session, UniverseKey.SP500)
    assert target is not None and target.set_by is not None


def _record(session: Session, status: UpdateStatus, started_at: datetime) -> UniverseUpdate:
    row = UniverseUpdate(status=status.value, started_at=started_at, target_stocks=130)
    session.add(row)
    session.flush()
    return row


def test_no_update_is_due_without_a_target(db_session: Session) -> None:
    assert not service.is_update_due(db_session, UniverseKey.SP500, now=MONDAY)


@pytest.mark.parametrize(
    ("status", "started_at", "now", "is_due"),
    [
        (UpdateStatus.SUCCEEDED, MONDAY, MONDAY + timedelta(hours=1), False),
        (UpdateStatus.SUCCEEDED, MONDAY, TUESDAY, False),
        (UpdateStatus.SUCCEEDED, MONDAY, datetime(2026, 3, 31, 19, 15, tzinfo=UTC), False),
        (UpdateStatus.SUCCEEDED, MONDAY, NEXT_MONTH, True),
        (UpdateStatus.FAILED, MONDAY, MONDAY + timedelta(hours=1), False),
        (UpdateStatus.FAILED, MONDAY, TUESDAY, True),
        # 31 March, 23:30 in New York is already April in UTC but still last month.
        (UpdateStatus.SUCCEEDED, datetime(2026, 4, 1, 3, 30, tzinfo=UTC), NEXT_MONTH, True),
    ],
)
def test_one_success_per_month_and_one_attempt_per_day(
    db_session: Session,
    status: UpdateStatus,
    started_at: datetime,
    now: datetime,
    is_due: bool,
) -> None:
    set_universe_target(db_session, UniverseKey.SP500, 130, updated_by=None)
    _record(db_session, status, started_at)

    assert service.is_update_due(db_session, UniverseKey.SP500, now=now) is is_due


def test_first_target_in_the_middle_of_a_month_is_due_at_once(db_session: Session) -> None:
    set_universe_target(db_session, UniverseKey.SP500, 130, updated_by=None)

    assert service.is_update_due(db_session, UniverseKey.SP500, now=MONDAY + timedelta(days=15))


def test_running_update_blocks_a_second_one_until_it_counts_as_failed(
    db_session: Session,
) -> None:
    set_universe_target(db_session, UniverseKey.SP500, 130, updated_by=None)
    row = _record(db_session, UpdateStatus.RUNNING, MONDAY)

    assert not service.is_update_due(db_session, UniverseKey.SP500, now=MONDAY + timedelta(minutes=59))
    assert row.status == UpdateStatus.RUNNING.value

    assert service.is_update_due(db_session, UniverseKey.SP500, now=TUESDAY)
    db_session.refresh(row)
    assert row.status == UpdateStatus.FAILED.value
    assert row.error is not None


def test_updates_are_paged_newest_first(
    client: TestClient, db_session: Session, auth_on: None  # noqa: F811
) -> None:
    middle, newest, oldest = (
        _record(db_session, UpdateStatus.SUCCEEDED, started_at).id
        for started_at in (TUESDAY, NEXT_MONTH, MONDAY)
    )
    viewer = _bearer(_token("viewer"))

    first = client.get(UPDATES_URL, params={"limit": 2}, headers=viewer).json()
    second = client.get(UPDATES_URL, params={"limit": 2, "offset": 2}, headers=viewer).json()

    assert [item["id"] for item in first["items"]] == [newest, middle]
    assert [item["id"] for item in second["items"]] == [oldest]
    assert first["total"] == second["total"] == 3
    assert client.get(UPDATE_URL, headers=viewer).json()["last_update"]["id"] == newest


def test_single_update_has_its_stocks_and_reasons(
    client: TestClient, db_session: Session, auth_on: None  # noqa: F811
) -> None:
    row = _record(db_session, UpdateStatus.SUCCEEDED, MONDAY)
    row.removed = [{"ticker": "OLD", "name": "Old Corp", "reason": "Not in the S&P 500."}]
    row.moved = [{"ticker": "PLTR", "name": "Palantir", "reason": "In the S&P 500."}]
    db_session.flush()

    update = client.get(f"{UPDATES_URL}/{row.id}", headers=_bearer(_token("viewer"))).json()

    assert (update["status"], update["target_stocks"], update["added"]) == ("succeeded", 130, [])
    assert update["removed"] == [
        {"ticker": "OLD", "name": "Old Corp", "reason": "Not in the S&P 500."}
    ]
    assert [stock["ticker"] for stock in update["moved"]] == ["PLTR"]


def test_unknown_update_is_404(client: TestClient) -> None:
    assert client.get(f"{UPDATES_URL}/99999999").status_code == 404


def test_interrupted_update_is_read_as_failed(client: TestClient, db_session: Session) -> None:
    row = _record(db_session, UpdateStatus.RUNNING, MONDAY)

    assert client.get(f"{UPDATES_URL}/{row.id}").json()["status"] == "failed"
    assert client.get(UPDATES_URL).json()["items"][0]["error"] is not None
