"""The scheduled watchlist job: when it updates, what portfolios sell, what is deleted and sent."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from tests.fakes import (
    FakeAIPortfolioAgent,
    FakeClients,
    FakeFundamentalsProvider,
    FakeRecommenderAgent,
    ManualExecutor,
    RecordingNotifier,
)
from tests.rules_portfolio_fixtures import (
    CRON,
    RulesPortfolios,
    add_watchlist_stock,
    rules,  # noqa: F401  (fixture)
    stocks_by_ticker,
)
from tests.test_ai_portfolio_api import _wire
from tests.test_ai_portfolio_service import _seed_session, _seed_universe
from tests.watchlist_fixtures import ListedStocks, Listing

from cadence.accounts.models import LEGACY_OWNER_ID, User
from cadence.ai_portfolio import service as ai_service
from cadence.ai_portfolio.agent import AIRebalanceResult, AITargetAllocation
from cadence.ai_portfolio.constants import EventStatus
from cadence.api.app import app
from cadence.api.routers import watchlist as watchlist_router
from cadence.api.routers.recommendations import (
    get_fundamentals_provider,
    get_market_data_provider,
    get_recommender_agent,
)
from cadence.assets.models import Asset
from cadence.broker.base import ConnectionError
from cadence.broker.models import Order, OrderStatus
from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.credentials.service import KeySet
from cadence.orders import journal
from cadence.orders.models import BrokerOrder, OrderOwnerKind
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.models import PaperTrade, SessionRun
from cadence.platform_settings.service import set_watchlist_target
from cadence.portfolios.models import Portfolio
from cadence.recommendations.errors import RecommendationAgentError
from cadence.recommendations.watchlist_review import StockWithReason, WatchlistReview
from cadence.watchlist.constants import UpdateStatus
from cadence.watchlist.models import WatchlistUpdate

JOB_URL = "/api/v1/watchlist/update-due"

#: 11:30 in New York on a Monday.
MONDAY = datetime(2026, 3, 2, 16, 30, tzinfo=UTC)
TUESDAY = MONDAY + timedelta(days=1)

ILLIQUID = Listing(daily_volume=1_000.0)


@dataclass
class WatchlistJob:
    """Runs the job over the rules-based portfolios of ``rules``."""

    rules: RulesPortfolios
    clients: FakeClients
    agent: FakeRecommenderAgent
    listings: dict[str, Listing]
    monkeypatch: pytest.MonkeyPatch
    admin_id: uuid.UUID
    owner_messages: RecordingNotifier = field(default_factory=RecordingNotifier)
    admin_messages: RecordingNotifier = field(default_factory=RecordingNotifier)

    def post(self, *, now: datetime = MONDAY) -> Any:
        class Clock(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
                return now.astimezone(tz)

        with self.monkeypatch.context() as patch:
            patch.setattr(watchlist_router, "datetime", Clock)
            return self.rules.client.post(JOB_URL, headers=CRON)

    def run(self, *, now: datetime = MONDAY) -> dict[str, Any]:
        response = self.post(now=now)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    def set_target(self, percent: int = 10) -> None:
        """Ten percent of the twelve universe stocks is one stock."""
        set_watchlist_target(self.rules.db, percent, updated_by=self.admin_id)

    def answer(self, *, removals: Sequence[str] = (), candidates: Sequence[str] = ()) -> None:
        def named(tickers: Sequence[str]) -> list[StockWithReason]:
            return [StockWithReason(ticker=ticker, reason=f"about {ticker}") for ticker in tickers]

        self.agent.review = WatchlistReview(removals=named(removals), candidates=named(candidates))

    def add_stock(self, ticker: str, *, is_marked: bool = False) -> None:
        asset = add_watchlist_stock(self.rules, ticker)
        self.listings[ticker] = Listing()
        if is_marked:
            asset.removal_requested_at = MONDAY
            self.rules.db.flush()

    def mark(self, *tickers: str) -> None:
        self.rules.db.execute(
            update(Asset).where(Asset.ticker.in_(tickers)).values(removal_requested_at=MONDAY)
        )
        self.rules.db.expire_all()

    def portfolio_holding(self, *tickers: str, **options: Any) -> str:
        """A portfolio that has bought the given watchlist stocks."""
        for ticker in tickers:
            if not self.is_tracked(ticker):
                self.add_stock(ticker)
        session_id = self.rules.build(include_watchlist=True, **options)
        self.rules.rebalance(session_id)
        assert set(tickers) <= set(self.rules.held(session_id))
        self.owner_messages.sent.clear()
        return session_id

    def is_tracked(self, ticker: str) -> bool:
        return self.rules.db.scalar(select(Asset.id).where(Asset.ticker == ticker)) is not None

    def give_to(self, session_id: str, owner_id: uuid.UUID) -> None:
        row = self.rules.row(session_id)
        portfolio = self.rules.db.get(Portfolio, row.portfolio_id)
        assert portfolio is not None
        portfolio.owner_user_id = owner_id
        self.rules.db.flush()

    def sales(self, session_id: str) -> list[PaperTrade]:
        return list(
            self.rules.db.scalars(
                select(PaperTrade)
                .where(PaperTrade.session_id == uuid.UUID(session_id), PaperTrade.side == "sell")
                .order_by(PaperTrade.ticker)
            )
        )


def _add_user(session: Session, name: str) -> uuid.UUID:
    user = User(keycloak_sub=f"sub-{name}", username=name)
    session.add(user)
    session.flush()
    return user.id


@pytest.fixture
def job(
    rules: RulesPortfolios,  # noqa: F811
    fake_clients: FakeClients,
    monkeypatch: pytest.MonkeyPatch,
) -> WatchlistJob:
    fake_clients.default_broker = lambda: rules.broker
    agent = FakeRecommenderAgent()
    listings: dict[str, Listing] = {}
    app.dependency_overrides[get_recommender_agent] = lambda: agent
    app.dependency_overrides[get_fundamentals_provider] = lambda: FakeFundamentalsProvider()
    _wire(rules.db, ManualExecutor(run_immediately=True), broker=rules.broker, agent=rules.agent)
    app.dependency_overrides[get_market_data_provider] = lambda: ListedStocks(listings=listings)
    result = WatchlistJob(
        rules, fake_clients, agent, listings, monkeypatch, _add_user(rules.db, "admin")
    )
    fake_clients.notifiers[LEGACY_OWNER_ID] = result.owner_messages
    fake_clients.notifiers[result.admin_id] = result.admin_messages
    return result


# --- When it updates ----------------------------------------------------------------


@pytest.mark.parametrize("headers", [{}, {"X-Cron-Token": "wrong"}])
def test_job_without_the_cron_token_changes_nothing(
    job: WatchlistJob, headers: dict[str, str]
) -> None:
    job.set_target()
    job.add_stock("OLD", is_marked=True)

    assert job.rules.client.post(JOB_URL, headers=headers).status_code == 403

    assert job.is_tracked("OLD")
    assert job.rules.db.scalars(select(WatchlistUpdate)).all() == []


def test_without_a_target_the_ai_is_not_asked(job: WatchlistJob) -> None:
    job.add_stock("KEEP")

    assert job.run()["update"] is None

    assert job.agent.review_requests == []
    assert job.is_tracked("KEEP")


def test_after_a_holiday_on_monday_the_update_runs_on_tuesday(job: WatchlistJob) -> None:
    job.set_target()
    job.monkeypatch.setattr(job.rules.broker, "is_market_open", lambda: False)
    assert job.run(now=MONDAY)["update"] is None

    job.monkeypatch.setattr(job.rules.broker, "is_market_open", lambda: True)
    assert job.run(now=TUESDAY)["update"]["status"] == "succeeded"


def test_second_run_in_the_same_week_does_not_update_again(job: WatchlistJob) -> None:
    job.set_target()
    assert job.run(now=MONDAY)["update"]["status"] == "succeeded"

    assert job.run(now=TUESDAY)["update"] is None

    assert len(job.agent.review_requests) == 1


def test_failed_update_is_reported_and_sells_nothing(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    job.set_target()
    job.listings["OLD"] = ILLIQUID
    job.monkeypatch.setattr(
        job.agent, "review_watchlist", _raising(RecommendationAgentError("the AI timed out"))
    )

    response = job.post()

    assert response.status_code == 502
    assert response.json()["detail"] == "Watchlist update failed: the AI timed out"
    assert "OLD" in job.rules.held(session_id)
    assert job.is_tracked("OLD")
    assert job.post(now=MONDAY + timedelta(hours=1)).status_code == 200  # not repeated today
    assert job.post(now=TUESDAY).status_code == 502


def test_missing_platform_keys_are_recorded_as_a_failed_update(job: WatchlistJob) -> None:
    job.set_target()
    job.clients.keys[None] = KeySet(owner=None)

    assert job.post().status_code == 502

    record = job.rules.db.scalars(select(WatchlistUpdate)).one()
    assert record.status == UpdateStatus.FAILED.value
    assert "Alpaca" in (record.error or "")


def _raising(error: Exception) -> Any:
    def call(*args: object, **options: object) -> None:
        raise error

    return call


# --- Sales --------------------------------------------------------------------------


def test_monthly_portfolio_sells_a_removed_stock_in_the_same_run(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD", rebalance_cadence="monthly")
    held = job.rules.held(session_id)["OLD"]
    job.set_target()
    job.listings["OLD"] = ILLIQUID

    result = job.run()

    assert [stock["ticker"] for stock in result["update"]["removed"]] == ["OLD"]
    assert result["orders_sent"] == 1
    assert "OLD" not in job.rules.held(session_id)
    [sale] = job.sales(session_id)
    assert (sale.ticker, sale.quantity) == ("OLD", pytest.approx(held))


def test_sale_names_the_watchlist_removal_and_no_ai_run(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    job.mark("OLD")

    job.run()

    [sale] = job.sales(session_id)
    assert (sale.signal_type, sale.ai_portfolio_event_id) == ("watchlist_removal", None)
    [run] = job.rules.db.scalars(
        select(SessionRun).where(SessionRun.run_trigger == "watchlist_removal")
    )
    assert run.session_id == uuid.UUID(session_id)
    assert run.ai_portfolio_event_id is None


def test_minimum_holding_period_does_not_hold_back_the_sale(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD", churn_min_holding_days=5)
    job.mark("OLD")

    job.run()

    assert "OLD" not in job.rules.held(session_id)


def test_nothing_is_sold_while_the_market_is_closed(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    job.mark("OLD")
    job.monkeypatch.setattr(job.rules.broker, "is_market_open", lambda: False)

    assert job.run()["orders_sent"] == 0

    assert "OLD" in job.rules.held(session_id)
    assert job.is_tracked("OLD")


def test_portfolio_being_rebalanced_sells_at_a_later_run(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    job.mark("OLD")
    event = ai_service.create_rebalance_event(job.rules.db, uuid.UUID(session_id))

    assert job.run() == {"update": None, "orders_sent": 0, "deleted": [], "skipped_owners": []}
    assert "OLD" in job.rules.held(session_id)

    event.status = EventStatus.FAILED.value
    job.rules.db.flush()
    assert job.run()["orders_sent"] == 1
    assert "OLD" not in job.rules.held(session_id)


def test_unfilled_sale_is_not_sent_twice(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    held = job.rules.held(session_id)["OLD"]
    job.mark("OLD")
    orders = _accept_without_filling(job.rules.broker, job.monkeypatch)

    assert job.run()["orders_sent"] == 1
    assert job.run()["orders_sent"] == 0

    assert len(orders) == 1
    assert job.rules.held(session_id)["OLD"] == held
    assert job.is_tracked("OLD")
    [message] = job.owner_messages.sent
    assert "sent, awaiting fill" in message[0]


def test_sale_filled_after_its_run_is_booked_and_not_repeated(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    job.mark("OLD")
    orders = _accept_without_filling(job.rules.broker, job.monkeypatch)
    job.run()
    [order] = orders
    order.status = OrderStatus.FILLED
    order.filled_quantity = order.quantity
    order.filled_price = 90.0
    _end_leases(job.rules.db)

    result = job.run()

    assert len(orders) == 1
    assert "OLD" not in job.rules.held(session_id)
    [sale] = job.sales(session_id)
    assert sale.signal_type.startswith("watchlist_removal")
    assert result["deleted"] == ["OLD"]


def _accept_without_filling(broker: StubBroker, monkeypatch: pytest.MonkeyPatch) -> list[Order]:
    monkeypatch.setattr(settings, "REBALANCE_SELL_FILL_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(settings, "REBALANCE_SELL_FILL_POLL_SECONDS", 0.0)
    orders: list[Order] = []

    def accept(order: Order) -> Order:
        order.order_id = broker._next_order_id()
        order.status = OrderStatus.SUBMITTED
        broker._orders[order.order_id] = order
        orders.append(order)
        return order

    monkeypatch.setattr(broker, "submit_order", accept)
    return orders


def _end_leases(session: Session) -> None:
    session.execute(
        update(BrokerOrder)
        .where(BrokerOrder.booked_at.is_(None))
        .values(lease_until=datetime.now(UTC) - timedelta(minutes=1))
    )
    session.expire_all()


def test_owner_without_keys_is_reported_and_keeps_the_stock(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    job.mark("OLD")
    job.clients.keys[LEGACY_OWNER_ID] = KeySet(owner=LEGACY_OWNER_ID)

    result = job.run()

    assert [owner["owner_id"] for owner in result["skipped_owners"]] == [str(LEGACY_OWNER_ID)]
    assert result["deleted"] == []
    assert "OLD" in job.rules.held(session_id)


@pytest.mark.parametrize("failing", [0, 1])
def test_one_failing_portfolio_does_not_stop_the_other(job: WatchlistJob, failing: int) -> None:
    session_ids = [job.portfolio_holding("OLD"), job.portfolio_holding("OLD")]
    other = _add_user(job.rules.db, "other")
    job.give_to(session_ids[failing], other)
    broken_broker = StubBroker()
    job.monkeypatch.setattr(
        broken_broker, "is_market_open", _raising(ConnectionError("unreachable"))
    )
    job.clients.brokers[other] = broken_broker
    job.mark("OLD")

    assert job.run()["orders_sent"] == 1

    assert "OLD" in job.rules.held(session_ids[failing])
    assert "OLD" not in job.rules.held(session_ids[1 - failing])
    assert job.is_tracked("OLD")


# --- Stocks being removed are not bought --------------------------------------------


def test_rules_do_not_rank_a_stock_being_removed(job: WatchlistJob) -> None:
    job.add_stock("OLD", is_marked=True)
    session_id = job.rules.build(include_watchlist=True)

    run = job.rules.rebalance(session_id)

    assert "OLD" not in stocks_by_ticker(run)
    assert "OLD" not in job.rules.held(session_id)


def _ai_rebalance(
    session: Session, session_id: uuid.UUID, broker: StubBroker, *tickers: str
) -> FakeAIPortfolioAgent:
    """Rebalance to equal weights of the given stocks."""
    agent = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="steady",
            target_allocations=[
                AITargetAllocation(
                    ticker=ticker,
                    company_name=ticker,
                    allocation_pct=1 / len(tickers),
                    investment_thesis="growth",
                    confidence=0.9,
                )
                for ticker in tickers
            ],
            portfolio_health="healthy",
        )
    )
    event = ai_service.create_rebalance_event(session, session_id)
    ai_service.run_rebalance_event(session, event.id, agent, broker, _seed_universe(session))
    assert ai_service.get_event(session, event.id).status == EventStatus.SUCCEEDED.value
    return agent


def _move_to_watchlist(session: Session, ticker: str) -> None:
    session.execute(
        update(Asset)
        .where(Asset.ticker == ticker)
        .values(membership="watchlist", removal_requested_at=MONDAY)
    )
    session.expire_all()


def test_ai_is_not_offered_a_stock_being_removed(db_session: Session) -> None:
    broker = StubBroker()
    provider = _seed_universe(db_session, "AAPL", "MSFT", "NVDA", "OLD")
    session_id, _ = _seed_session(db_session, broker, provider, include_watchlist=True)
    _move_to_watchlist(db_session, "OLD")

    agent = _ai_rebalance(db_session, session_id, broker, "AAPL", "MSFT")

    candidates = {stock["ticker"] for stock in agent.rebalance_calls[0]["candidates"]}
    assert "OLD" not in candidates
    assert "AAPL" in candidates


def test_ai_target_for_a_held_stock_being_removed_is_ignored(db_session: Session) -> None:
    broker = StubBroker()
    provider = _seed_universe(db_session, "AAPL", "MSFT", "NVDA")
    session_id, _ = _seed_session(db_session, broker, provider, include_watchlist=True)
    _move_to_watchlist(db_session, "NVDA")

    _ai_rebalance(db_session, session_id, broker, "AAPL", "NVDA")

    held = {
        position.ticker: position.quantity
        for position in paper_service.list_open_positions(db_session, session_id)
    }
    assert "NVDA" not in held
    assert "AAPL" in held


# --- Deletion -----------------------------------------------------------------------


def test_removed_stock_nobody_holds_is_deleted_in_the_same_run(job: WatchlistJob) -> None:
    job.add_stock("OLD")
    job.set_target()
    job.listings["OLD"] = ILLIQUID

    assert job.run()["deleted"] == ["OLD"]

    assert not job.is_tracked("OLD")


def test_turning_the_target_off_does_not_stop_a_removal(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    job.mark("OLD")
    set_watchlist_target(job.rules.db, None, updated_by=job.admin_id)

    assert job.run()["deleted"] == ["OLD"]

    assert "OLD" not in job.rules.held(session_id)


def test_stock_is_kept_while_any_portfolio_is_rebalancing(job: WatchlistJob) -> None:
    session_id = job.rules.build(include_watchlist=True)
    job.add_stock("OLD", is_marked=True)
    event = ai_service.create_rebalance_event(job.rules.db, uuid.UUID(session_id))

    assert job.run()["deleted"] == []

    event.status = EventStatus.FAILED.value
    job.rules.db.flush()
    assert job.run()["deleted"] == ["OLD"]


def test_stock_with_an_unfinished_order_is_kept(job: WatchlistJob) -> None:
    session_id = job.rules.build(include_watchlist=True)
    job.add_stock("OLD", is_marked=True)
    journal.record_intent(
        owner_kind=OrderOwnerKind.AI_SESSION,
        owner_id=uuid.UUID(session_id),
        ticker="OLD",
        broker_symbol="OLD",
        asset_class="equity",
        side="buy",
        quantity=1.0,
        purpose="rebalance",
        context=None,
        lease=timedelta(minutes=10),
    )

    assert job.run()["deleted"] == []

    assert job.is_tracked("OLD")


def test_past_trades_of_a_deleted_stock_stay_unchanged(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    query = select(
        PaperTrade.id, PaperTrade.quantity, PaperTrade.price, PaperTrade.signal_type
    ).where(PaperTrade.ticker == "OLD", PaperTrade.side == "buy")
    before = job.rules.db.execute(query).all()
    job.mark("OLD")

    assert job.run()["deleted"] == ["OLD"]

    assert job.rules.db.execute(query).all() == before
    assert len(before) == 1
    assert [sale.ticker for sale in job.sales(session_id)] == ["OLD"]


# --- Notifications ------------------------------------------------------------------


def test_admin_gets_one_message_with_all_changed_stocks(job: WatchlistJob) -> None:
    for number in range(8):  # twenty universe stocks
        _seed_universe(job.rules.db, f"U{number}")
    job.add_stock("OLD")
    job.set_target(10)
    job.listings |= {"OLD": ILLIQUID, "NEW": Listing(), "NEXT": Listing()}
    job.answer(candidates=["NEW", "NEXT"])

    job.run()

    assert job.admin_messages.sent == [
        ("Added: NEW, NEXT\nRemoved: OLD", "Cadence: watchlist updated")
    ]
    assert job.owner_messages.sent == []


def test_update_without_a_change_sends_nothing(job: WatchlistJob) -> None:
    job.add_stock("KEEP")
    job.set_target()

    assert job.run()["update"]["status"] == "succeeded"

    assert job.admin_messages.sent == []


def test_owner_gets_one_message_about_two_sold_stocks(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD1", "OLD2")
    name = job.rules.row(session_id).portfolio_name
    job.mark("OLD1", "OLD2")

    assert job.run()["orders_sent"] == 2

    [(message, title)] = job.owner_messages.sent
    assert title == f"Cadence: {name} watchlist removal"
    first, *sales = message.splitlines()
    assert first == f"{name}: selling stocks removed from the watchlist"
    assert len(sales) == 2
    for ticker, line in zip(("OLD1", "OLD2"), sales, strict=True):
        assert f" {ticker} @ $" in line
        assert "realized P&L:" in line
    assert job.admin_messages.sent == []


def test_work_continues_without_pushover_keys(job: WatchlistJob) -> None:
    session_id = job.portfolio_holding("OLD")
    job.clients.notifiers.clear()  # both get the notifier used without keys
    job.set_target()
    job.listings["OLD"] = ILLIQUID

    assert job.run()["deleted"] == ["OLD"]

    assert "OLD" not in job.rules.held(session_id)
