"""The target size of the watchlist, its API, and when an update is due."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.backtest_fixtures import add_stock
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401

from cadence.assets.models import Asset
from cadence.platform_settings.service import get_watchlist_target, set_watchlist_target
from cadence.watchlist import service
from cadence.watchlist.constants import UpdateStatus
from cadence.watchlist.models import WatchlistUpdate

UPDATE_URL = "/api/v1/watchlist/update"
TARGET_URL = "/api/v1/watchlist/target"
UPDATES_URL = "/api/v1/watchlist/updates"

#: 11:30 in New York on a Monday and the Tuesday and Monday after it.
MONDAY = datetime(2026, 3, 2, 16, 30, tzinfo=UTC)
TUESDAY = MONDAY + timedelta(days=1)
NEXT_MONDAY = MONDAY + timedelta(days=6, hours=23)  # daylight saving time has started


@pytest.mark.parametrize(
    ("percent", "universe_size", "expected"),
    [(10, 135, 14), (10, 134, 13), (1, 20, 1), (50, 0, 1), (50, 135, 68)],
)
def test_target_size_is_the_rounded_share_of_the_universe(
    percent: int, universe_size: int, expected: int
) -> None:
    assert service.target_size(percent, universe_size) == expected


def test_state_without_a_target(client: TestClient, db_session: Session) -> None:
    add_stock(db_session, "AAPL")
    add_stock(db_session, "NEW", membership="watchlist")

    assert client.get(UPDATE_URL).json() == {
        "target_percent": None,
        "target_size": None,
        "current_size": 1,
        "universe_size": 1,
        "last_update": None,
    }


def test_target_follows_the_universe(client: TestClient, db_session: Session) -> None:
    for number in range(4):
        add_stock(db_session, f"U{number}")

    assert client.put(TARGET_URL, json={"percent": 50}).json()["target_size"] == 2

    for number in range(4, 10):
        add_stock(db_session, f"U{number}")
    state = client.get(UPDATE_URL).json()
    assert (state["target_percent"], state["target_size"]) == (50, 5)


@pytest.mark.parametrize("percent", [0, 60, 2.5, "ten"])
def test_target_outside_the_range_is_422_and_keeps_the_previous_one(
    client: TestClient, percent: object
) -> None:
    client.put(TARGET_URL, json={"percent": 10})

    assert client.put(TARGET_URL, json={"percent": percent}).status_code == 422
    assert client.get(UPDATE_URL).json()["target_percent"] == 10


def test_target_can_be_turned_off(client: TestClient) -> None:
    client.put(TARGET_URL, json={"percent": 10})

    assert client.put(TARGET_URL, json={"percent": None}).json()["target_percent"] is None
    assert client.get(UPDATE_URL).json()["target_size"] is None


def test_only_admins_set_the_target_and_everyone_reads_it(
    client: TestClient, db_session: Session, auth_on: None  # noqa: F811
) -> None:
    admin, trader, viewer = (_bearer(_token(role)) for role in ("admin", "trader", "viewer"))
    assert client.put(TARGET_URL, json={"percent": 10}, headers=admin).status_code == 200

    assert client.put(TARGET_URL, json={"percent": 20}, headers=trader).status_code == 403

    assert client.get(UPDATE_URL, headers=viewer).json()["target_percent"] == 10
    target = get_watchlist_target(db_session)
    assert target is not None and target.set_by is not None


def test_stocks_being_removed_are_marked_and_not_counted(
    client: TestClient, db_session: Session
) -> None:
    add_stock(db_session, "KEEP", membership="watchlist")
    add_stock(db_session, "LEAVE", membership="watchlist")
    leaving = db_session.scalars(select(Asset).where(Asset.ticker == "LEAVE")).one()
    leaving.removal_requested_at = MONDAY
    db_session.flush()

    assert client.get(UPDATE_URL).json()["current_size"] == 1
    items = client.get("/api/v1/assets", params={"membership": "watchlist"}).json()["items"]
    marks = {item["ticker"]: item["removal_requested_at"] for item in items}
    assert marks["KEEP"] is None
    assert marks["LEAVE"] is not None


def _record(session: Session, status: UpdateStatus, started_at: datetime) -> WatchlistUpdate:
    row = WatchlistUpdate(status=status.value, started_at=started_at, target_size=5)
    session.add(row)
    session.flush()
    return row


def test_no_update_is_due_without_a_target(db_session: Session) -> None:
    assert not service.is_update_due(db_session, now=MONDAY)


@pytest.mark.parametrize(
    ("status", "started_at", "now", "is_due"),
    [
        (UpdateStatus.SUCCEEDED, MONDAY, MONDAY + timedelta(hours=1), False),
        (UpdateStatus.SUCCEEDED, MONDAY, TUESDAY, False),
        (UpdateStatus.SUCCEEDED, MONDAY, MONDAY + timedelta(days=4), False),
        (UpdateStatus.SUCCEEDED, MONDAY, NEXT_MONDAY, True),
        (UpdateStatus.FAILED, MONDAY, MONDAY + timedelta(hours=1), False),
        (UpdateStatus.FAILED, MONDAY, TUESDAY, True),
        # Sunday 23:30 in New York is already Monday in UTC but still last week.
        (UpdateStatus.SUCCEEDED, datetime(2026, 3, 2, 4, 30, tzinfo=UTC), MONDAY, True),
    ],
)
def test_one_success_per_week_and_one_attempt_per_day(
    db_session: Session,
    status: UpdateStatus,
    started_at: datetime,
    now: datetime,
    is_due: bool,
) -> None:
    set_watchlist_target(db_session, 10, updated_by=None)
    _record(db_session, status, started_at)

    assert service.is_update_due(db_session, now=now) is is_due


def test_first_target_in_the_middle_of_a_week_is_due_at_once(db_session: Session) -> None:
    set_watchlist_target(db_session, 10, updated_by=None)

    assert service.is_update_due(db_session, now=MONDAY + timedelta(days=2))


def test_running_update_blocks_a_second_one_until_it_counts_as_failed(
    db_session: Session,
) -> None:
    set_watchlist_target(db_session, 10, updated_by=None)
    row = _record(db_session, UpdateStatus.RUNNING, MONDAY)

    assert not service.is_update_due(db_session, now=MONDAY + timedelta(minutes=59))
    assert row.status == UpdateStatus.RUNNING.value

    assert service.is_update_due(db_session, now=TUESDAY)
    db_session.refresh(row)
    assert row.status == UpdateStatus.FAILED.value
    assert row.error is not None


def test_updates_are_paged_newest_first(
    client: TestClient, db_session: Session, auth_on: None  # noqa: F811
) -> None:
    middle, newest, oldest = (
        _record(db_session, UpdateStatus.SUCCEEDED, started_at).id
        for started_at in (TUESDAY, NEXT_MONDAY, MONDAY)
    )
    viewer = _bearer(_token("viewer"))

    first = client.get(UPDATES_URL, params={"limit": 2}, headers=viewer).json()
    second = client.get(UPDATES_URL, params={"limit": 2, "offset": 2}, headers=viewer).json()

    assert [item["id"] for item in first["items"]] == [newest, middle]
    assert [item["id"] for item in second["items"]] == [oldest]
    assert first["total"] == second["total"] == 3


def test_single_update_has_its_stocks_and_reasons(
    client: TestClient, db_session: Session, auth_on: None  # noqa: F811
) -> None:
    row = _record(db_session, UpdateStatus.SUCCEEDED, MONDAY)
    row.removed = [{"ticker": "OLD", "name": "Old Corp", "reason": "Growth has stalled."}]
    db_session.flush()
    viewer = _bearer(_token("viewer"))

    update = client.get(f"{UPDATES_URL}/{row.id}", headers=viewer).json()

    assert (update["status"], update["target_size"], update["added"]) == ("succeeded", 5, [])
    assert update["removed"] == [
        {"ticker": "OLD", "name": "Old Corp", "reason": "Growth has stalled."}
    ]


def test_unknown_update_is_404(client: TestClient) -> None:
    assert client.get(f"{UPDATES_URL}/99999999").status_code == 404


def test_interrupted_update_is_listed_as_failed(client: TestClient, db_session: Session) -> None:
    row = _record(db_session, UpdateStatus.RUNNING, MONDAY)

    listed = client.get(UPDATES_URL).json()["items"][0]
    assert (listed["id"], listed["status"]) == (row.id, "failed")
    assert listed["error"] is not None


def test_single_interrupted_update_is_read_as_failed(
    client: TestClient, db_session: Session
) -> None:
    row = _record(db_session, UpdateStatus.RUNNING, MONDAY)

    assert client.get(f"{UPDATES_URL}/{row.id}").json()["status"] == "failed"
