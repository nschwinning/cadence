"""The scheduled universe job with two universes: order, changes, sales, removals and preview."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tests.asset_list_fixtures import entry_in, lists_in
from tests.backtest_fixtures import add_stock
from tests.fakes import FakeRecommenderAgent
from tests.rules_portfolio_fixtures import (
    add_watchlist_stock,
    rising,
    rules,  # noqa: F401  (fixture)
)
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401
from tests.test_watchlist_job import _accept_without_filling, _end_leases
from tests.universe_fixtures import MIDCAP_SECTORS, FakeIndex
from tests.universe_job_fixtures import (
    MONDAY,
    TUESDAY,
    UniverseJob,
    job,  # noqa: F401  (fixture)
)
from tests.watchlist_fixtures import Listing

from cadence.ai_portfolio import service as ai_service
from cadence.ai_portfolio.constants import EventStatus
from cadence.api.app import app
from cadence.api.routers.recommendations import get_recommender_agent
from cadence.assets.category import UniverseKey
from cadence.assets.models import Asset, AssetDailySnapshot
from cadence.broker.models import OrderStatus
from cadence.orders import journal
from cadence.orders.models import OrderOwnerKind
from cadence.paper_trading.models import PaperTrade
from cadence.universe.models import UniverseUpdate

MIDCAP = UniverseKey.SP_MIDCAP_400
PREVIEW_URL = "/api/v1/universe/update/preview"
UNCHANGED: dict[str, list[str]] = {"added": [], "removed": [], "moved": []}


@dataclass
class MidCapJob:
    """``job`` with the five largest stocks of every MidCap sector in the MidCap universe."""

    job: UniverseJob
    index: FakeIndex

    def add(self, ticker: str, *lists: str, sector: str | None = None) -> Asset:
        """A stock that ranks first; with a ``sector`` it is also in the MidCap index."""
        if sector is not None:
            self.index.put(ticker, sector, 0.0001, f"company-{ticker}")
        self.job.listings[ticker] = Listing()
        return add_watchlist_stock(self.job.rules, ticker, *lists)

    def portfolio(self, *held: str, universe: str = "sp_midcap_400", **options: Any) -> str:
        """A portfolio that has bought the given stocks."""
        session_id = self.job.rules.build(universe=universe, **options)
        self.job.rules.rebalance(session_id)
        assert set(held) <= set(self.job.rules.held(session_id))
        self.job.owner_messages.sent.clear()
        return session_id

    def holds(self, session_id: str, ticker: str) -> bool:
        return ticker in self.job.rules.held(session_id)

    def causes(self, session_id: str) -> list[tuple[str, str | None]]:
        return [(sale.ticker, sale.signal_type) for sale in self.job.sales(session_id)]

    def watchlist_job(self) -> dict[str, Any]:
        return self.job.rules.cron("watchlist/update-due")

    def lists(self, ticker: str) -> set[str]:
        return lists_in(self.job.rules.db, ticker)

    def updates(self) -> list[tuple[str, str]]:
        rows = self.job.rules.db.scalars(select(UniverseUpdate).order_by(UniverseUpdate.id))
        return [(row.universe, row.status) for row in rows]


@pytest.fixture
def midcap(job: UniverseJob) -> Iterator[MidCapJob]:  # noqa: F811
    index = FakeIndex(sectors=MIDCAP_SECTORS)
    job.index.midcap = index
    for prefix, _ in MIDCAP_SECTORS.values():
        for number in range(1, 6):
            ticker = f"{prefix}{number}"
            add_stock(job.rules.db, ticker, "sp_midcap_400")
            job.rules.bars.closes[ticker] = rising(0.5)
    job.listings.update({symbol: Listing() for symbol in index.members})
    app.dependency_overrides[get_recommender_agent] = lambda: FakeRecommenderAgent()
    yield MidCapJob(job, index)
    app.dependency_overrides.pop(get_recommender_agent, None)


# --- When each universe is updated --------------------------------------------------


def test_both_due_universes_are_updated_in_two_runs_with_the_sp500_first(
    midcap: MidCapJob,
) -> None:
    midcap.job.set_target()
    midcap.job.set_target(universe=MIDCAP)

    updates = [midcap.job.run(now=MONDAY + timedelta(hours=hour))["update"] for hour in range(3)]

    assert [update and update["universe"] for update in updates] == [
        "sp500",
        "sp_midcap_400",
        None,
    ]


def test_failed_sp500_update_does_not_hold_back_the_midcap_update(midcap: MidCapJob) -> None:
    midcap.job.set_target()
    midcap.job.set_target(universe=MIDCAP)
    for number in range(1, 40):
        midcap.job.index.drop(f"HEA{number + 5}")

    assert midcap.job.post(now=MONDAY).status_code == 502
    assert midcap.job.post(now=MONDAY + timedelta(hours=1)).status_code == 200
    assert midcap.updates() == [("sp500", "failed"), ("sp_midcap_400", "succeeded")]

    assert midcap.job.post(now=TUESDAY).status_code == 502
    assert midcap.updates()[2:] == [("sp500", "failed")]


def test_only_a_universe_with_a_target_is_updated(midcap: MidCapJob) -> None:
    midcap.job.set_target(universe=MIDCAP)

    midcap.job.run(now=MONDAY)
    midcap.job.run(now=MONDAY + timedelta(hours=1))

    assert midcap.updates() == [("sp_midcap_400", "succeeded")]
    assert midcap.job.index.loads == 0


def test_stuck_sp500_update_does_not_hold_back_the_midcap_update(midcap: MidCapJob) -> None:
    midcap.job.set_target()
    midcap.job.set_target(universe=MIDCAP)
    midcap.job.rules.db.add(
        UniverseUpdate(universe="sp500", status="running", started_at=MONDAY, target_stocks=55)
    )
    midcap.job.rules.db.flush()

    midcap.job.run(now=MONDAY + timedelta(minutes=30))

    assert midcap.updates() == [("sp500", "running"), ("sp_midcap_400", "succeeded")]


# --- What a MidCap update changes ---------------------------------------------------


def test_midcap_update_changes_only_the_midcap_universe(midcap: MidCapJob) -> None:
    midcap.job.set_target(universe=MIDCAP)
    midcap.job.forget("MENE3")
    midcap.job.index.drop("S00")

    result = midcap.job.run()["update"]

    assert result["added"] == [
        {
            "ticker": "MENE3",
            "name": "MENE3 Inc.",
            "reason": "Energy has fewer stocks than its share of 5.",
        }
    ]
    assert (result["removed"], result["moved"]) == ([], [])
    assert midcap.lists("MENE3") == {"sp_midcap_400"}
    assert midcap.lists("S00") == {"sp500"}


def test_list_of_the_wrong_index_fails_without_a_change(midcap: MidCapJob) -> None:
    midcap.job.set_target(universe=MIDCAP)
    midcap.job.forget("MENE3")
    midcap.job.index.midcap = None

    response = midcap.job.post()

    assert response.status_code == 502
    assert "Wikipedia" in response.json()["detail"]
    assert midcap.job.asset("MENE3") is None


def test_eligible_watchlist_stock_joins_the_midcap_universe_and_stays_on_the_watchlist(
    midcap: MidCapJob,
) -> None:
    midcap.job.forget("MENE3")
    midcap.job.set_target(universe=MIDCAP)
    stock_id = midcap.add("MENE3").id

    assert midcap.job.update() == {**UNCHANGED, "added": ["MENE3"]}

    assert midcap.lists("MENE3") == {"sp_midcap_400", "watchlist"}
    asset = midcap.job.asset("MENE3")
    assert asset is not None and asset.id == stock_id


def test_ineligible_watchlist_stock_does_not_join_and_stays_on_the_watchlist(
    midcap: MidCapJob,
) -> None:
    midcap.job.forget("MENE3")
    midcap.job.set_target(universe=MIDCAP)
    midcap.add("MENE3")
    midcap.job.listings["MENE3"] = Listing(years=2.0)

    assert midcap.job.update()["added"] == ["MENE6"]

    assert midcap.lists("MENE3") == {"watchlist"}


def test_index_member_on_the_watchlist_is_not_moved_by_the_midcap_update(
    midcap: MidCapJob,
) -> None:
    midcap.job.set_target(universe=MIDCAP)
    midcap.add("MTEC40")

    assert midcap.job.update() == UNCHANGED

    assert midcap.lists("MTEC40") == {"watchlist"}
    assert entry_in(midcap.job.rules.db, "MTEC40", "watchlist").removal_requested_at is None


def test_small_sector_stays_open_when_one_of_its_companies_is_not_eligible(
    midcap: MidCapJob,
) -> None:
    midcap.job.set_target(universe=MIDCAP)
    midcap.job.forget("MCOM5")
    midcap.job.listings["MCOM5"] = Listing(years=1.0)

    assert midcap.job.update() == UNCHANGED


def test_admin_message_names_the_midcap_universe(midcap: MidCapJob) -> None:
    midcap.job.set_target(universe=MIDCAP)
    midcap.job.forget("MENE3")
    midcap.job.index.midcap = midcap.index
    midcap.index.drop("MUTI1")

    midcap.job.run()

    [(message, title)] = midcap.job.admin_messages.sent
    assert title == "Cadence: S&P MidCap 400 universe updated"
    assert message.splitlines() == ["Added: MENE3, MUTI6", "Removed: MUTI1"]


# --- Which portfolios sell ----------------------------------------------------------


def test_stock_leaving_the_midcap_universe_is_sold_only_where_no_own_list_keeps_it(
    midcap: MidCapJob,
) -> None:
    midcap.add("SHARED", "sp_midcap_400", "watchlist", sector="Energy")
    other_universe = midcap.portfolio("SHARED", universe="sp500", include_watchlist=True)
    with_watchlist = midcap.portfolio("SHARED", include_watchlist=True)
    without_watchlist = midcap.portfolio("SHARED")
    midcap.job.mark("SHARED", asset_list="sp_midcap_400")

    assert midcap.job.run()["orders_sent"] == 1

    assert midcap.holds(other_universe, "SHARED")
    assert midcap.holds(with_watchlist, "SHARED")
    assert midcap.causes(without_watchlist) == [("SHARED", "universe_removal")]


def test_owner_message_names_the_midcap_universe(midcap: MidCapJob) -> None:
    midcap.add("LEAVE", "sp_midcap_400")
    session_id = midcap.portfolio("LEAVE")
    name = midcap.job.rules.row(session_id).portfolio_name
    midcap.job.mark("LEAVE", asset_list="sp_midcap_400")

    midcap.job.run()

    [(message, title)] = midcap.job.owner_messages.sent
    assert title == f"Cadence: {name} S&P MidCap 400 universe removal"
    assert message.startswith(
        f"{name}: selling stocks removed from the S&P MidCap 400 universe\n"
    )


# --- The end of a removal -----------------------------------------------------------


def test_stock_that_another_list_keeps_stays_with_its_data(midcap: MidCapJob) -> None:
    db = midcap.job.rules.db
    asset = midcap.add("SHARED", "sp_midcap_400", "watchlist")
    db.add(
        AssetDailySnapshot(
            asset_id=asset.id, snapshot_date=MONDAY.date(), currency="USD", price_history=[]
        )
    )
    db.flush()
    midcap.job.mark("SHARED", asset_list="sp_midcap_400")

    assert midcap.job.run()["deleted"] == ["SHARED"]

    assert midcap.lists("SHARED") == {"watchlist"}
    snapshots = db.scalars(
        select(AssetDailySnapshot).where(AssetDailySnapshot.asset_id == asset.id)
    )
    assert len(snapshots.all()) == 1


def test_stock_leaving_its_last_list_is_deleted_and_its_trades_stay(midcap: MidCapJob) -> None:
    midcap.add("LAST", "sp_midcap_400")
    session_id = midcap.portfolio("LAST")
    midcap.job.mark("LAST", asset_list="sp_midcap_400")

    assert midcap.job.run()["deleted"] == ["LAST"]

    assert midcap.job.asset("LAST") is None
    trades = midcap.job.rules.db.scalars(
        select(PaperTrade.side).where(
            PaperTrade.session_id == uuid.UUID(session_id), PaperTrade.ticker == "LAST"
        )
    )
    assert sorted(trades) == ["buy", "sell"]


def test_membership_ends_only_after_the_open_sale_is_filled(midcap: MidCapJob) -> None:
    midcap.add("SHARED", "sp_midcap_400", "watchlist")
    midcap.portfolio("SHARED")
    midcap.job.mark("SHARED", asset_list="sp_midcap_400")
    [order] = _run_without_filling(midcap)
    assert midcap.lists("SHARED") == {"sp_midcap_400", "watchlist"}

    order.status = OrderStatus.FILLED
    order.filled_quantity = order.quantity
    order.filled_price = 90.0
    _end_leases(midcap.job.rules.db)

    assert midcap.job.run()["deleted"] == ["SHARED"]
    assert midcap.lists("SHARED") == {"watchlist"}


def _run_without_filling(midcap: MidCapJob) -> list[Any]:
    orders = _accept_without_filling(midcap.job.rules.broker, midcap.job.monkeypatch)
    midcap.job.run()
    return orders


@pytest.mark.parametrize(("include_watchlist", "ends"), [(False, False), (True, True)])
def test_open_order_holds_the_removal_back_unless_the_portfolio_keeps_the_stock(
    midcap: MidCapJob, include_watchlist: bool, ends: bool
) -> None:
    session_id = midcap.job.rules.build(
        universe="sp_midcap_400", include_watchlist=include_watchlist
    )
    midcap.add("SHARED", "sp_midcap_400", "watchlist")
    midcap.job.mark("SHARED", asset_list="sp_midcap_400")
    journal.record_intent(
        owner_kind=OrderOwnerKind.AI_SESSION,
        owner_id=uuid.UUID(session_id),
        ticker="SHARED",
        broker_symbol="SHARED",
        asset_class="equity",
        side="buy",
        quantity=1.0,
        purpose="rebalance",
        context=None,
        lease=timedelta(minutes=10),
    )

    assert midcap.job.run()["deleted"] == (["SHARED"] if ends else [])


def test_membership_does_not_end_while_a_portfolio_is_rebalancing(midcap: MidCapJob) -> None:
    session_id = midcap.job.rules.build(universe="sp_midcap_400")
    midcap.job.mark("MENE5", asset_list="sp_midcap_400")
    event = ai_service.create_rebalance_event(midcap.job.rules.db, uuid.UUID(session_id))

    assert midcap.job.run()["deleted"] == []

    event.status = EventStatus.FAILED.value
    midcap.job.rules.db.flush()
    assert midcap.job.run()["deleted"] == ["MENE5"]


# --- A watchlist stock joins the S&P 500 --------------------------------------------


def _join_sp500(midcap: MidCapJob, ticker: str) -> None:
    midcap.job.index.put(ticker, "Energy", 0.0001, f"company-{ticker}")
    midcap.job.set_target()
    assert midcap.job.update()["moved"] == [ticker]


def test_moved_stock_is_sold_only_by_the_midcap_portfolio_with_the_watchlist(
    midcap: MidCapJob,
) -> None:
    midcap.add("JOINS")
    large = midcap.portfolio("JOINS", universe="sp500", include_watchlist=True)
    mid = midcap.portfolio("JOINS", include_watchlist=True)

    _join_sp500(midcap, "JOINS")

    assert midcap.lists("JOINS") == {"sp500", "watchlist"}
    marked = entry_in(midcap.job.rules.db, "JOINS", "watchlist")
    assert marked.removal_requested_at is not None
    assert midcap.holds(mid, "JOINS")

    midcap.watchlist_job()

    assert midcap.causes(mid) == [("JOINS", "watchlist_removal")]
    assert midcap.causes(large) == []
    assert midcap.holds(large, "JOINS")
    assert midcap.lists("JOINS") == {"sp500"}


@pytest.mark.parametrize("has_midcap_portfolio", [True, False])
def test_moved_stock_leaves_the_watchlist_at_once_when_nobody_must_sell_it(
    midcap: MidCapJob, has_midcap_portfolio: bool
) -> None:
    midcap.add("JOINS")
    if has_midcap_portfolio:
        midcap.portfolio()

    _join_sp500(midcap, "JOINS")

    assert midcap.lists("JOINS") == {"sp500"}


def test_moved_stock_that_is_in_the_midcap_universe_is_kept_there(midcap: MidCapJob) -> None:
    midcap.add("JOINS", "sp_midcap_400", "watchlist")
    session_id = midcap.portfolio("JOINS", include_watchlist=True)

    _join_sp500(midcap, "JOINS")

    assert midcap.lists("JOINS") == {"sp500", "sp_midcap_400"}
    assert midcap.causes(session_id) == []


# --- Preview ------------------------------------------------------------------------


def _preview(midcap: MidCapJob, *, universe: str, target: int = 55) -> dict[str, Any]:
    today = datetime.now(UTC).date()
    midcap.job.index.as_of = midcap.index.as_of = today
    response = midcap.job.rules.client.get(
        PREVIEW_URL, params={"target": target, "universe": universe}
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_preview_of_a_midcap_update_counts_the_portfolios_that_then_sell(
    midcap: MidCapJob,
) -> None:
    midcap.add("SHARED", "sp_midcap_400", "watchlist")
    midcap.portfolio("SHARED", universe="sp500", include_watchlist=True)
    midcap.portfolio("SHARED", include_watchlist=True)
    midcap.portfolio("SHARED")
    midcap.portfolio("SHARED", rebalance_cadence="monthly")
    midcap.job.set_target(universe=MIDCAP)

    [removed] = _preview(midcap, universe="sp_midcap_400")["removed"]
    result = midcap.job.run()

    assert (removed["ticker"], removed["portfolios"]) == ("SHARED", 2)
    assert removed["reason"] == "It is not in the S&P MidCap 400."
    assert [stock["ticker"] for stock in result["update"]["removed"]] == ["SHARED"]
    assert result["orders_sent"] == 2


def test_preview_of_a_moving_stock_counts_the_midcap_portfolio_that_then_sells(
    midcap: MidCapJob,
) -> None:
    midcap.add("JOINS")
    midcap.portfolio("JOINS", universe="sp500", include_watchlist=True)
    midcap.portfolio("JOINS", include_watchlist=True)
    midcap.job.index.put("JOINS", "Energy", 0.0001, "company-JOINS")

    [moved] = _preview(midcap, universe="sp500")["moved"]
    _join_sp500(midcap, "JOINS")

    assert (moved["ticker"], moved["portfolios"]) == ("JOINS", 1)
    assert midcap.watchlist_job()["orders_sent"] == 1


def test_midcap_preview_follows_its_own_index_and_limits(midcap: MidCapJob) -> None:
    preview = _preview(midcap, universe="sp_midcap_400", target=100)

    shares = {sector["sector"]: sector["share"] for sector in preview["sectors"]}
    assert (shares["Industrials"], shares["Communication Services"]) == (20, 5)
    assert preview["current_stocks"] == 55
    assert {stock["ticker"][0] for stock in preview["added"]} == {"M"}

    too_many = midcap.job.rules.client.get(
        PREVIEW_URL, params={"target": 350, "universe": "sp_midcap_400"}
    )
    assert too_many.status_code == 422
    assert "S&P MidCap 400" in too_many.json()["detail"]


def test_midcap_preview_and_target_are_only_for_admins(
    midcap: MidCapJob, auth_on: None  # noqa: F811
) -> None:
    client = midcap.job.rules.client
    trader = _bearer(_token("trader"))
    params: dict[str, str | int] = {"target": 55, "universe": "sp_midcap_400"}
    target = {"universe": "sp_midcap_400", "stocks": 55}

    assert client.get(PREVIEW_URL, params=params, headers=trader).status_code == 403
    assert client.put("/api/v1/universe/target", json=target, headers=trader).status_code == 403


# --- Records ------------------------------------------------------------------------


def test_records_and_state_name_their_universe(midcap: MidCapJob) -> None:
    midcap.job.set_target()
    midcap.job.set_target(universe=MIDCAP)
    midcap.job.run(now=MONDAY)
    midcap.job.run(now=MONDAY + timedelta(hours=1))
    client = midcap.job.rules.client

    records = client.get("/api/v1/universe/updates").json()["items"]
    state = client.get("/api/v1/universe/update", params={"universe": "sp_midcap_400"}).json()

    assert [record["universe"] for record in records] == ["sp_midcap_400", "sp500"]
    single = client.get(f"/api/v1/universe/updates/{records[0]['id']}").json()
    assert single["universe"] == "sp_midcap_400"
    assert (state["universe"], state["baseline_index"]) == ("sp_midcap_400", "S&P MidCap 400")
    assert state["last_update"]["id"] == records[0]["id"]


def test_watchlist_stock_of_the_midcap_universe_leaves_only_the_watchlist(
    midcap: MidCapJob,
) -> None:
    midcap.add("BOTH", "sp_midcap_400", "watchlist")
    midcap.add("WATCH", "watchlist")
    with_watchlist = midcap.portfolio("BOTH", "WATCH", include_watchlist=True)
    midcap.job.mark("BOTH", "WATCH", asset_list="watchlist")

    midcap.watchlist_job()

    assert midcap.lists("BOTH") == {"sp_midcap_400"}
    assert midcap.lists("WATCH") == set()
    assert midcap.holds(with_watchlist, "BOTH")
    assert not midcap.holds(with_watchlist, "WATCH")
