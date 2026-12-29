"""The scheduled universe job: when it updates, what changes, what portfolios sell, what is sent."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.rules_portfolio_fixtures import (
    add_watchlist_stock,
    rules,  # noqa: F401  (fixture)
    stocks_by_ticker,
)
from tests.test_ai_portfolio_service import _seed_session, _seed_universe
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401
from tests.test_watchlist_job import (
    _accept_without_filling,
    _add_user,
    _ai_rebalance,
    _end_leases,
    _raising,
)
from tests.universe_job_fixtures import (
    JOB_URL,
    MONDAY,
    SUNDAY,
    TUESDAY,
    UniverseJob,
    job,  # noqa: F401  (fixture)
)
from tests.watchlist_fixtures import Listing

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.ai_portfolio import service as ai_service
from cadence.ai_portfolio.constants import EventStatus
from cadence.assets.models import Asset
from cadence.broker.base import ConnectionError
from cadence.broker.models import OrderStatus
from cadence.broker.stub import StubBroker
from cadence.credentials.service import KeySet
from cadence.orders import journal
from cadence.orders.models import OrderOwnerKind
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.models import SessionRun
from cadence.portfolios.models import Portfolio
from cadence.universe.index import IndexUnavailableError
from cadence.universe.models import UniverseUpdate

UPDATED = {"added": [], "removed": [], "moved": []}
APRIL = datetime(2026, 4, 1, 15, 15, tzinfo=UTC)


def _count_assets(job: UniverseJob) -> int:  # noqa: F811
    return job.rules.db.scalar(select(func.count()).select_from(Asset)) or 0


# --- When it updates ----------------------------------------------------------------


@pytest.mark.parametrize("headers", [{}, {"X-Cron-Token": "wrong"}])
def test_job_without_the_cron_token_changes_nothing(
    job: UniverseJob, headers: dict[str, str]  # noqa: F811
) -> None:
    job.set_target()
    job.mark("S11")

    assert job.rules.client.post(JOB_URL, headers=headers).status_code == 403

    assert job.asset("S11") is not None
    assert job.rules.db.scalars(select(UniverseUpdate)).all() == []


def test_without_a_target_no_list_is_loaded(job: UniverseJob) -> None:  # noqa: F811
    job.index.drop("S11")

    assert job.run()["update"] is None

    assert job.index.loads == 0
    assert job.asset("S11") is not None


def test_month_that_starts_on_a_weekend_is_updated_on_monday(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.close_market()
    assert job.run(now=SUNDAY)["update"] is None

    job.open_market()
    assert job.update(now=MONDAY) == UPDATED


def test_second_run_in_the_same_month_does_not_update_again(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.update(now=MONDAY)

    assert job.run(now=TUESDAY)["update"] is None
    assert job.run(now=MONDAY + timedelta(days=29))["update"] is None

    assert job.update(now=APRIL) == UPDATED


def test_failed_update_is_tried_again_on_the_next_trading_day(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.index.error = IndexUnavailableError("The SPY fund list could not be loaded.")

    response = job.post(now=MONDAY)

    assert response.status_code == 502
    assert response.json()["detail"] == (
        "Universe update failed: The SPY fund list could not be loaded."
    )
    job.index.error = None
    assert job.run(now=MONDAY + timedelta(hours=1))["update"] is None
    assert job.update(now=TUESDAY) == UPDATED


def test_target_set_in_the_middle_of_a_month_is_used_the_same_day(
    job: UniverseJob,  # noqa: F811
) -> None:
    middle = MONDAY + timedelta(days=16)
    assert job.run(now=middle)["update"] is None

    job.set_target()

    assert job.update(now=middle + timedelta(hours=1)) == UPDATED


def test_stuck_update_counts_as_failed_and_is_repeated_the_next_day(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.rules.db.add(UniverseUpdate(started_at=MONDAY, status="running", target_stocks=55))
    job.rules.db.flush()

    assert job.run(now=MONDAY + timedelta(minutes=30))["update"] is None
    assert job.run(now=MONDAY + timedelta(hours=2))["update"] is None
    assert job.update(now=TUESDAY) == UPDATED

    first, _ = job.rules.db.scalars(select(UniverseUpdate).order_by(UniverseUpdate.id)).all()
    assert (first.status, first.error) == (
        "failed",
        "The update was interrupted before it finished.",
    )


# --- What an update changes ---------------------------------------------------------


def test_missing_stock_is_added_as_an_eligible_universe_stock(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.forget("ENE3")

    result = job.run()["update"]

    assert result["added"] == [
        {
            "ticker": "ENE3",
            "name": "ENE3 Inc.",
            "reason": "Energy has fewer stocks than its share of 5.",
        }
    ]
    asset = job.asset("ENE3")
    assert asset is not None
    assert (asset.membership, asset.is_eligible, asset.is_pinned) == ("universe", True, False)


def test_share_class_with_a_dot_is_added_with_a_dash(job: UniverseJob) -> None:  # noqa: F811
    job.set_target()
    job.forget("ENE3")
    job.index.replace("ENE3", "BRK.B")
    job.listings["BRK-B"] = Listing()

    assert job.update()["added"] == ["BRK-B"]
    assert job.update(now=APRIL) == UPDATED


def test_stock_that_is_not_eligible_is_replaced_by_the_next_largest(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.forget("ENE3")
    job.listings["ENE3"] = Listing(years=2.0)

    assert job.update()["added"] == ["ENE6"]

    assert job.asset("ENE3") is None


def test_stock_the_brokerage_does_not_trade_is_replaced(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.forget("ENE3")
    get_asset = job.rules.broker.get_asset
    job.monkeypatch.setattr(
        job.rules.broker,
        "get_asset",
        lambda ticker, *rest: None if ticker == "ENE3" else get_asset(ticker, *rest),
    )

    assert job.update()["added"] == ["ENE6"]


@pytest.mark.parametrize("has_listing", [True, False])
def test_place_of_a_stock_without_data_stays_open(
    job: UniverseJob, has_listing: bool  # noqa: F811
) -> None:
    job.set_target()
    job.forget("ENE3", "UTI3")
    if has_listing:
        job.listings["ENE3"] = Listing(market_cap=None)
    else:
        del job.listings["ENE3"]

    assert job.update()["added"] == ["UTI3"]
    assert job.asset("ENE3") is None

    job.listings["ENE3"] = Listing()
    assert job.update(now=APRIL)["added"] == ["ENE3"]


def test_failure_removes_and_moves_nothing_and_keeps_what_was_added(
    job: UniverseJob,  # noqa: F811
) -> None:
    session_id = job.portfolio()
    job.set_target()
    job.index.drop("S00")
    add_watchlist_stock(job.rules, "TEC40")
    job.forget("ENE3", "UTI3")
    get_asset = job.rules.broker.get_asset

    def fail_for_the_second(ticker: str, *rest: object) -> object:
        if ticker == "UTI3":
            raise ConnectionError("The brokerage cannot be reached.")
        return get_asset(ticker, *rest)

    job.monkeypatch.setattr(job.rules.broker, "get_asset", fail_for_the_second)

    assert job.post().status_code == 502

    record = job.rules.db.scalars(select(UniverseUpdate)).one()
    assert (record.status, record.error) == ("failed", "The brokerage cannot be reached.")
    assert "ENE3" in [stock["ticker"] for stock in record.added]
    assert (record.removed, record.moved, record.index_symbols) == ([], [], [])
    assert job.asset("ENE3") is not None
    assert job.asset("UTI3") is None
    assert "S00" in job.rules.held(session_id)
    removed, moved = job.asset("S00"), job.asset("TEC40")
    assert removed is not None and removed.removal_requested_at is None
    assert moved is not None and moved.membership == "watchlist"


def test_no_market_data_for_any_candidate_fails_the_update(
    job: UniverseJob,  # noqa: F811
) -> None:
    session_id = job.portfolio()
    job.set_target()
    job.index.drop("S00")
    job.listings.clear()

    response = job.post()

    assert response.status_code == 502
    assert response.json()["detail"] == (
        "Universe update failed: "
        "The market data provider answered for none of the stocks to add."
    )
    assert "S00" in job.rules.held(session_id)
    assert job.asset("S00") is not None


def test_missing_platform_keys_are_recorded_as_a_failed_update(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.clients.keys[None] = KeySet(owner=None)

    assert job.post().status_code == 502

    record = job.rules.db.scalars(select(UniverseUpdate)).one()
    assert record.status == "failed"
    assert "Alpaca" in (record.error or "")


def test_watchlist_stock_in_the_index_moves_and_is_not_sold(
    job: UniverseJob,  # noqa: F811
) -> None:
    add_watchlist_stock(job.rules, "TEC40")
    session_id = job.portfolio(include_watchlist=True)
    held = job.rules.held(session_id)
    assert "TEC40" in held
    job.set_target()

    assert job.update()["moved"] == ["TEC40"]

    moved = job.asset("TEC40")
    assert moved is not None
    assert (moved.membership, moved.removal_requested_at) == ("universe", None)
    assert job.rules.held(session_id)["TEC40"] == held["TEC40"]
    assert job.sales(session_id) == []


def test_stock_being_removed_from_the_watchlist_does_not_move(
    job: UniverseJob,  # noqa: F811
) -> None:
    add_watchlist_stock(job.rules, "TEC40")
    job.mark("TEC40")
    job.set_target()

    assert job.update()["moved"] == []

    asset = job.asset("TEC40")
    assert asset is not None and asset.membership == "watchlist"


def test_moved_stock_is_evaluated_again(job: UniverseJob) -> None:  # noqa: F811
    add_watchlist_stock(job.rules, "TEC40", failed="market_cap")
    job.set_target()

    job.update()

    asset = job.asset("TEC40")
    assert asset is not None and asset.is_eligible


def test_young_universe_stock_becomes_eligible_once_it_is_old_enough(
    job: UniverseJob,  # noqa: F811
) -> None:
    asset = job.asset("ENE1")
    assert asset is not None
    asset.is_eligible = False
    job.rules.db.flush()
    job.set_target()

    job.update()

    assert asset.is_eligible


def test_pinned_stock_outside_the_index_stays(job: UniverseJob) -> None:  # noqa: F811
    asset = job.asset("ENE1")
    assert asset is not None
    asset.is_pinned = True
    job.rules.db.flush()
    job.index.drop("ENE1")
    job.set_target()

    assert job.update()["removed"] == []
    assert job.asset("ENE1") is not None


def test_crypto_is_neither_counted_nor_changed(job: UniverseJob) -> None:  # noqa: F811
    coin = job.asset("ENE5")
    assert coin is not None
    coin.ticker, coin.category = "BTC-USD", "crypto"
    job.rules.db.flush()
    job.set_target()

    assert job.update() == {"added": ["ENE5"], "removed": [], "moved": []}

    assert job.asset("BTC-USD") is not None
    assert job.rules.client.get("/api/v1/universe/update").json()["current_stocks"] == 55


def test_incomplete_list_changes_nothing(job: UniverseJob) -> None:  # noqa: F811
    job.set_target()
    for symbol in list(job.index.members)[300:]:
        job.index.drop(symbol)
    before = _count_assets(job)

    assert job.post().status_code == 502

    assert _count_assets(job) == before


def test_successful_update_stores_the_symbols_of_the_index(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.update()

    record = job.rules.db.scalars(select(UniverseUpdate)).one()
    assert len(record.index_symbols) == 503
    assert "S00" in record.index_symbols


# --- Sales --------------------------------------------------------------------------


def test_monthly_portfolio_sells_a_removed_stock_in_the_same_run(
    job: UniverseJob,  # noqa: F811
) -> None:
    session_id = job.portfolio(rebalance_cadence="monthly")
    held = job.rules.held(session_id)["S00"]
    job.set_target()
    job.index.drop("S00")

    result = job.run()

    assert [stock["ticker"] for stock in result["update"]["removed"]] == ["S00"]
    assert (result["orders_sent"], result["deleted"]) == (1, ["S00"])
    assert "S00" not in job.rules.held(session_id)
    [sale] = job.sales(session_id)
    assert (sale.ticker, sale.quantity) == ("S00", pytest.approx(held))
    assert (sale.signal_type, sale.ai_portfolio_event_id) == ("universe_removal", None)
    [run] = job.rules.db.scalars(
        select(SessionRun).where(SessionRun.run_trigger == "universe_removal")
    )
    assert run.session_id == uuid.UUID(session_id)


def test_removed_stock_nobody_holds_is_deleted_in_the_same_run(
    job: UniverseJob,  # noqa: F811
) -> None:
    job.set_target()
    job.index.drop("ENE1")

    assert job.run()["deleted"] == ["ENE1"]

    assert job.asset("ENE1") is None


def test_nothing_is_sold_while_the_market_is_closed(job: UniverseJob) -> None:  # noqa: F811
    session_id = job.portfolio()
    job.mark("S00")
    job.close_market()

    assert job.run()["orders_sent"] == 0

    assert "S00" in job.rules.held(session_id)
    assert job.asset("S00") is not None


def test_portfolio_being_rebalanced_sells_at_a_later_run(
    job: UniverseJob,  # noqa: F811
) -> None:
    session_id = job.portfolio()
    job.mark("S00")
    event = ai_service.create_rebalance_event(job.rules.db, uuid.UUID(session_id))

    assert job.run() == {"update": None, "orders_sent": 0, "deleted": [], "skipped_owners": []}
    assert "S00" in job.rules.held(session_id)

    event.status = EventStatus.FAILED.value
    job.rules.db.flush()
    assert job.run()["orders_sent"] == 1
    assert "S00" not in job.rules.held(session_id)


def test_unfilled_sale_is_sent_once_and_the_stock_deleted_after_the_fill(
    job: UniverseJob,  # noqa: F811
) -> None:
    session_id = job.portfolio()
    job.mark("S00")
    orders = _accept_without_filling(job.rules.broker, job.monkeypatch)

    assert job.run()["orders_sent"] == 1
    assert job.run()["orders_sent"] == 0
    [order] = orders
    assert job.asset("S00") is not None

    order.status = OrderStatus.FILLED
    order.filled_quantity = order.quantity
    order.filled_price = 90.0
    _end_leases(job.rules.db)

    assert job.run()["deleted"] == ["S00"]
    assert len(orders) == 1
    assert "S00" not in job.rules.held(session_id)


def test_stock_with_an_unfinished_order_is_kept(job: UniverseJob) -> None:  # noqa: F811
    session_id = job.rules.build()
    job.mark("ENE1")
    journal.record_intent(
        owner_kind=OrderOwnerKind.AI_SESSION,
        owner_id=uuid.UUID(session_id),
        ticker="ENE1",
        broker_symbol="ENE1",
        asset_class="equity",
        side="buy",
        quantity=1.0,
        purpose="rebalance",
        context=None,
        lease=timedelta(minutes=10),
    )

    assert job.run()["deleted"] == []

    assert job.asset("ENE1") is not None


def test_owner_without_keys_is_reported_and_keeps_the_stock(
    job: UniverseJob,  # noqa: F811
) -> None:
    session_id = job.portfolio()
    job.mark("S00")
    job.clients.keys[LEGACY_OWNER_ID] = KeySet(owner=LEGACY_OWNER_ID)

    result = job.run()

    assert [owner["owner_id"] for owner in result["skipped_owners"]] == [str(LEGACY_OWNER_ID)]
    assert result["deleted"] == []
    assert "S00" in job.rules.held(session_id)


def test_one_failing_portfolio_does_not_stop_the_other(job: UniverseJob) -> None:  # noqa: F811
    failing, working = job.portfolio(), job.portfolio()
    other = _add_user(job.rules.db, "other")
    portfolio = job.rules.db.get(Portfolio, job.rules.row(failing).portfolio_id)
    assert portfolio is not None
    portfolio.owner_user_id = other
    broken_broker = StubBroker()
    job.monkeypatch.setattr(
        broken_broker, "is_market_open", _raising(ConnectionError("unreachable"))
    )
    job.clients.brokers[other] = broken_broker
    job.mark("S00")

    assert job.run()["orders_sent"] == 1

    assert "S00" in job.rules.held(failing)
    assert "S00" not in job.rules.held(working)
    assert job.asset("S00") is not None


def test_turning_the_target_off_does_not_stop_a_removal(job: UniverseJob) -> None:  # noqa: F811
    session_id = job.portfolio()
    job.mark("S00")
    job.set_target(None)

    assert job.run()["deleted"] == ["S00"]

    assert "S00" not in job.rules.held(session_id)


def test_stock_removed_from_the_watchlist_is_left_to_the_watchlist_job(
    job: UniverseJob,  # noqa: F811
) -> None:
    add_watchlist_stock(job.rules, "OLD")
    job.mark("OLD")

    assert job.run()["deleted"] == []

    assert job.asset("OLD") is not None


# --- Stocks being removed are not bought --------------------------------------------


def test_rules_do_not_rank_a_stock_being_removed(job: UniverseJob) -> None:  # noqa: F811
    job.mark("S00")
    session_id = job.rules.build()

    run = job.rules.rebalance(session_id)

    assert "S00" not in stocks_by_ticker(run)
    assert "S00" not in job.rules.held(session_id)
    assert "S01" in job.rules.held(session_id)


def test_rebalance_before_the_sale_does_not_buy_more(job: UniverseJob) -> None:  # noqa: F811
    session_id = job.portfolio()
    job.mark("S00")

    job.rules.rebalance(session_id)

    assert "S00" not in job.rules.held(session_id)


def test_ai_neither_gets_nor_buys_a_stock_being_removed(db_session: Session) -> None:
    broker = StubBroker()
    provider = _seed_universe(db_session, "AAPL", "MSFT", "NVDA")
    session_id, _ = _seed_session(db_session, broker, provider)
    asset = db_session.scalars(select(Asset).where(Asset.ticker == "NVDA")).one()
    asset.removal_requested_at = MONDAY
    db_session.flush()

    agent = _ai_rebalance(db_session, session_id, broker, "AAPL", "NVDA")

    candidates = {stock["ticker"] for stock in agent.rebalance_calls[0]["candidates"]}
    assert "NVDA" not in candidates
    held = {row.ticker for row in paper_service.list_open_positions(db_session, session_id)}
    assert "NVDA" not in held
    assert "AAPL" in held


# --- Notifications ------------------------------------------------------------------


def test_admin_gets_one_message_with_all_changed_stocks(job: UniverseJob) -> None:  # noqa: F811
    job.set_target()
    job.forget("ENE3", "UTI3")
    job.index.drop("ENE1")
    job.index.put("ENE1B", "Energy", 0.0001, "company-ENE1B")
    add_watchlist_stock(job.rules, "ENE22")

    job.run()

    assert job.admin_messages.sent == [
        (
            "Added: ENE3, UTI3\nRemoved: ENE1\nMoved from the watchlist: ENE22",
            "Cadence: universe updated",
        )
    ]
    assert job.owner_messages.sent == []


def test_update_without_a_change_sends_nothing(job: UniverseJob) -> None:  # noqa: F811
    job.set_target()

    assert job.update() == UPDATED

    assert job.admin_messages.sent == []


def test_owner_gets_one_message_about_two_sold_stocks(job: UniverseJob) -> None:  # noqa: F811
    session_id = job.portfolio()
    name = job.rules.row(session_id).portfolio_name
    job.mark("S00", "S01")

    assert job.run()["orders_sent"] == 2

    [(message, title)] = job.owner_messages.sent
    assert title == f"Cadence: {name} universe removal"
    first, *sales = message.splitlines()
    assert first == f"{name}: selling stocks removed from the universe"
    for ticker, line in zip(("S00", "S01"), sales, strict=True):
        assert f" {ticker} @ $" in line
        assert "realized P&L:" in line


def test_work_continues_without_pushover_keys(job: UniverseJob) -> None:  # noqa: F811
    session_id = job.portfolio()
    job.clients.notifiers.clear()
    job.set_target()
    job.index.drop("S00")

    assert job.run()["deleted"] == ["S00"]

    assert "S00" not in job.rules.held(session_id)


# --- Preview ------------------------------------------------------------------------

PREVIEW_URL = "/api/v1/universe/update/preview"


def _index_of_today(job: UniverseJob) -> None:  # noqa: F811
    job.index.as_of = datetime.now(UTC).date()


def test_preview_lists_the_changes_and_changes_nothing(job: UniverseJob) -> None:  # noqa: F811
    job.portfolio()
    job.portfolio()
    _index_of_today(job)
    job.index.drop("S00")
    job.forget("ENE3")
    add_watchlist_stock(job.rules, "UTI30")
    before = _count_assets(job)

    response = job.rules.client.get(PREVIEW_URL, params={"target": 55})

    assert response.status_code == 200, response.text
    preview = response.json()
    assert {stock["ticker"]: stock["reason"] for stock in preview["added"]} == {
        "IND6": "Industrials has fewer stocks than its share of 5.",
        "ENE3": "Energy has fewer stocks than its share of 5.",
    }
    removed = {stock["ticker"]: stock for stock in preview["removed"]}
    assert removed.keys() == {"S00", "UTI5"}
    asset = job.asset("S00")
    assert asset is not None
    assert removed["S00"] == {
        "ticker": "S00",
        "name": "S00",
        "reason": "It is not in the S&P 500.",
        "asset_id": asset.id,
        "portfolios": 2,
    }
    assert removed["UTI5"]["portfolios"] == 0
    assert [stock["ticker"] for stock in preview["moved"]] == ["UTI30"]
    assert (preview["target_stocks"], preview["current_stocks"], preview["planned_stocks"]) == (
        55,
        54,
        55,
    )
    sectors = {sector.pop("sector"): sector for sector in preview["sectors"]}
    assert len(sectors) == 11
    assert sectors["Energy"] == {"share": 5, "current": 4, "planned": 5}
    assert sectors["Utilities"] == {"share": 5, "current": 5, "planned": 5}

    assert _count_assets(job) == before
    assert asset.removal_requested_at is None
    assert job.rules.db.scalars(select(UniverseUpdate)).all() == []


def test_preview_says_when_a_list_is_unavailable(job: UniverseJob) -> None:  # noqa: F811
    job.index.error = IndexUnavailableError("The Wikipedia list could not be loaded.")

    response = job.rules.client.get(PREVIEW_URL, params={"target": 55})

    assert response.status_code == 503
    assert response.json()["detail"] == "The Wikipedia list could not be loaded."


def test_preview_is_only_for_admins(job: UniverseJob, auth_on: None) -> None:  # noqa: F811
    _index_of_today(job)

    def status(role: str) -> int:
        headers = _bearer(_token(role))
        return job.rules.client.get(
            PREVIEW_URL, params={"target": 55}, headers=headers
        ).status_code

    assert (status("trader"), status("admin")) == (403, 200)


@pytest.mark.parametrize("target", [54, 401])
def test_preview_outside_the_range_is_refused(
    job: UniverseJob, target: int  # noqa: F811
) -> None:
    assert job.rules.client.get(PREVIEW_URL, params={"target": target}).status_code == 422
    assert job.index.loads == 0
