"""Tests for reconciling journaled orders their owner never booked."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.test_broker_account import _ai_session
from tests.test_user_ownership import _SameTransaction

from cadence.accounts.models import LEGACY_OWNER_ID, User
from cadence.assets.models import Asset
from cadence.broker.base import BrokerError
from cadence.broker.models import AssetClass, Order, OrderSide, OrderStatus
from cadence.broker.stub import StubBroker
from cadence.orders import journal
from cadence.orders.gateway import OrderGateway
from cadence.orders.models import NOT_FOUND_STATUS, BrokerOrder, JournalState, OrderOwnerKind
from cadence.orders.reconcile import reconcile_orders, settle_booked
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.models import PaperTrade, SessionPosition
from cadence.strategy_bots import service as bot_service
from cadence.strategy_bots.engine import ExecutionEngine
from cadence.strategy_bots.models import BotPosition, BotSession, BotTrade

#: Past every owner's lease.
_LATER = datetime.now(UTC) + timedelta(hours=1)


def _bot(db: Session, ticker: str = "AAPL") -> BotSession:
    db.add(
        Asset(
            ticker=ticker,
            name=ticker,
            sector="technology",
            category="stock",
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db.flush()
    return bot_service.create_bot_session(
        db,
        preset_key="donchian_turtle_algo25",
        tickers=[ticker],
        initial_capital=10_000.0,
        benchmark="SP500",
    )


def _row(db: Session, client_order_id: str) -> BrokerOrder:
    db.expire_all()
    return db.execute(
        select(BrokerOrder).where(BrokerOrder.client_order_id == client_order_id)
    ).scalar_one()


class _WorkingBroker(StubBroker):
    """Orders are accepted but stay working until the test fills or cancels them."""

    def submit_order(self, order: Order) -> Order:
        order.order_id = self._next_order_id()
        order.status = OrderStatus.SUBMITTED
        self._orders[order.order_id] = order
        return order

    def settle(
        self, client_order_id: str, *, status: OrderStatus, qty: float, price: float | None
    ) -> None:
        order = self.get_order_by_client_id(client_order_id)
        assert order is not None
        order.status = status
        order.filled_quantity = qty
        order.filled_price = price
        order.filled_at = datetime.now(UTC)


# --- bot fills -----------------------------------------------------------------
def test_fill_lost_to_a_rollback_is_booked_once(db_session: Session) -> None:
    bot = _bot(db_session)
    asset_id = bot.symbols[0].asset_id
    broker = StubBroker()
    gateway = OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id)
    order = gateway.buy("AAPL", 5, purpose="entry", context={"asset_id": asset_id})
    # The tick that sent it failed before booking: nothing recorded on the bot.
    assert bot.positions == []

    result = reconcile_orders(db_session, broker, now=_LATER)

    assert (result.booked, result.closed, result.remaining) == (1, 0, 0)
    db_session.refresh(bot)
    [position] = bot.positions
    assert (position.ticker, position.quantity, position.asset_id) == ("AAPL", 5, asset_id)
    assert bot.cash == pytest.approx(10_000.0 - 5 * (order.filled_price or 0))
    [trade] = db_session.execute(select(BotTrade)).scalars()
    assert trade.reason == "entry_reconciled"
    assert _row(db_session, order.client_order_id or "").booked_at is not None

    again = reconcile_orders(db_session, broker, now=_LATER)
    assert again.booked == 0
    assert len(list(db_session.execute(select(BotTrade)).scalars())) == 1


def test_unbooked_sell_closes_the_position(db_session: Session) -> None:
    bot = _bot(db_session)
    broker = StubBroker()
    gateway = OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id)
    entry = gateway.buy("AAPL", 5, purpose="entry", context={"asset_id": bot.symbols[0].asset_id})
    reconcile_orders(db_session, broker, now=_LATER)
    db_session.refresh(bot)
    assert entry.filled_price is not None

    gateway.sell("AAPL", 5, purpose="session_stopped")
    reconcile_orders(db_session, broker, now=_LATER)

    db_session.refresh(bot)
    assert bot.positions == []
    assert bot.cash == pytest.approx(10_000.0)
    assert bot.realised_pnl == pytest.approx(0.0)


def test_late_fill_after_poll_timeout_is_booked(db_session: Session) -> None:
    bot = _bot(db_session)
    broker = _WorkingBroker()
    gateway = OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id)
    order = gateway.buy("AAPL", 3, purpose="entry", context={"asset_id": bot.symbols[0].asset_id})
    client_id = order.client_order_id or ""

    still_working = reconcile_orders(db_session, broker, now=_LATER)
    assert (still_working.booked, still_working.remaining) == (0, 1)

    broker.settle(client_id, status=OrderStatus.FILLED, qty=3, price=120.0)
    filled = reconcile_orders(db_session, broker, now=_LATER)

    assert filled.booked == 1
    db_session.refresh(bot)
    assert [(p.quantity, p.avg_price) for p in bot.positions] == [(3, 120.0)]


def test_partial_fill_then_cancel_books_the_filled_part(db_session: Session) -> None:
    bot = _bot(db_session)
    broker = _WorkingBroker()
    gateway = OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id)
    order = gateway.buy("AAPL", 5, purpose="entry", context={"asset_id": bot.symbols[0].asset_id})
    broker.settle(order.client_order_id or "", status=OrderStatus.CANCELLED, qty=2, price=100.0)

    reconcile_orders(db_session, broker, now=_LATER)

    db_session.refresh(bot)
    assert [p.quantity for p in bot.positions] == [2]


def test_rejected_without_fill_is_closed_without_booking(db_session: Session) -> None:
    bot = _bot(db_session)
    broker = _WorkingBroker()
    gateway = OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id)
    order = gateway.buy("AAPL", 5, purpose="entry", context={"asset_id": bot.symbols[0].asset_id})
    broker.settle(order.client_order_id or "", status=OrderStatus.REJECTED, qty=0, price=None)

    result = reconcile_orders(db_session, broker, now=_LATER)

    assert (result.booked, result.closed) == (0, 1)
    db_session.refresh(bot)
    assert bot.positions == []
    assert _row(db_session, order.client_order_id or "").state == JournalState.RESOLVED.value


def test_order_that_never_reached_the_broker_is_closed(db_session: Session) -> None:
    client_id = journal.record_intent(
        owner_kind=OrderOwnerKind.BOT,
        owner_id=uuid.uuid4(),
        ticker="AAPL",
        broker_symbol="AAPL",
        asset_class="equity",
        side="buy",
        quantity=1,
        purpose="entry",
        context=None,
        lease=timedelta(minutes=2),
    )

    result = reconcile_orders(db_session, StubBroker(), now=_LATER)

    assert result.closed == 1
    assert _row(db_session, client_id).state == JournalState.NOT_SUBMITTED.value


def test_in_lease_order_is_left_alone(db_session: Session) -> None:
    bot = _bot(db_session)
    broker = StubBroker()
    OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id).buy(
        "AAPL", 1, purpose="entry", context={"asset_id": bot.symbols[0].asset_id}
    )

    result = reconcile_orders(db_session, broker)  # now: still inside the 2-minute lease

    assert (result.booked, result.closed, result.remaining) == (0, 0, 0)
    db_session.refresh(bot)
    assert bot.positions == []


def test_one_failing_record_does_not_stop_the_others(db_session: Session) -> None:
    bot = _bot(db_session)

    class _FlakyLookup(StubBroker):
        def __init__(self) -> None:
            super().__init__()
            self.broken: str | None = None

        def get_order_by_client_id(self, client_order_id: str) -> Order | None:
            if client_order_id == self.broken:
                raise BrokerError("lookup failed")
            return super().get_order_by_client_id(client_order_id)

    broker = _FlakyLookup()
    gateway = OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id)
    context: dict[str, Any] = {"asset_id": bot.symbols[0].asset_id}
    first = gateway.buy("AAPL", 1, purpose="entry", context=context)
    gateway.buy("AAPL", 2, purpose="entry", context=context)
    broker.broken = first.client_order_id

    result = reconcile_orders(db_session, broker, now=_LATER)

    assert (result.booked, result.remaining) == (1, 1)


def test_owner_filter_limits_the_pass(db_session: Session) -> None:
    bot = _bot(db_session)
    broker = StubBroker()
    OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id).buy(
        "AAPL", 1, purpose="entry", context={"asset_id": bot.symbols[0].asset_id}
    )

    result = reconcile_orders(db_session, broker, owner_kind=OrderOwnerKind.AI_SESSION, now=_LATER)

    assert result.booked == 0


def test_caller_booking_after_reconciliation_is_refused(db_session: Session) -> None:
    bot = _bot(db_session)
    broker = StubBroker()
    order = OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id).buy(
        "AAPL", 1, purpose="entry", context={"asset_id": bot.symbols[0].asset_id}
    )
    reconcile_orders(db_session, broker, now=_LATER)

    with pytest.raises(journal.AlreadyBookedError):
        journal.mark_booked(
            db_session, order.client_order_id or "", booked_quantity=1, broker_status="filled"
        )


# --- AI-portfolio fills -------------------------------------------------------
def test_ai_session_fill_lost_to_a_failed_run_is_booked_once(db_session: Session) -> None:
    row = _ai_session(db_session, capital=10_000.0)
    broker = StubBroker()
    order = OrderGateway(broker, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=row.id).buy(
        "MSFT", 4, purpose="ai_rebalance_buy"
    )

    result = reconcile_orders(db_session, broker, now=_LATER)

    assert result.booked == 1
    [position] = db_session.execute(select(SessionPosition)).scalars()
    assert (position.ticker, position.quantity) == ("MSFT", 4)
    assert position.avg_cost == order.filled_price
    [trade] = db_session.execute(select(PaperTrade)).scalars()
    assert trade.signal_type == "ai_rebalance_buy_reconciled"
    assert reconcile_orders(db_session, broker, now=_LATER).booked == 0


# --- settle: booked before the broker finished ------------------------------------
def _ai_buy_booked_while_working(
    db: Session, broker: _WorkingBroker, quantity: float = 10
) -> tuple[Any, str]:
    row = _ai_session(db, capital=10_000.0)
    order = OrderGateway(broker, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=row.id).buy(
        "MSFT", quantity, purpose="ai_rebalance_buy"
    )
    client_id = order.client_order_id or ""
    paper_service.book_fill(
        db,
        session_id=row.id,
        ticker="MSFT",
        side=OrderSide.BUY,
        quantity=quantity,
        price=100.0,
        filled_price=None,
        signal_type="ai_rebalance_buy",
        asset_class=AssetClass.EQUITY,
        order_id=order.order_id,
        order_status=order.status,
        client_order_id=client_id,
    )
    return row, client_id


def test_ai_buy_booked_while_accepted_records_the_requested_quantity(
    db_session: Session,
) -> None:
    _, client_id = _ai_buy_booked_while_working(db_session, _WorkingBroker())

    row = _row(db_session, client_id)
    assert (row.booked_quantity, row.settled_at) == (10, None)
    assert not journal.has_drift(row)


def test_cancel_after_a_partial_fill_is_settled_with_drift(db_session: Session) -> None:
    broker = _WorkingBroker()
    _, client_id = _ai_buy_booked_while_working(db_session, broker)
    broker.settle(client_id, status=OrderStatus.CANCELLED, qty=6, price=100.0)

    reconcile_orders(db_session, broker, now=_LATER)

    row = _row(db_session, client_id)
    assert row.settled_at is not None
    assert (row.broker_status, row.filled_quantity, row.booked_quantity) == ("cancelled", 6, 10)
    assert journal.has_drift(row)
    # The ledger keeps what was booked: drift is recorded, never corrected.
    [position] = db_session.execute(select(SessionPosition)).scalars()
    assert position.quantity == 10
    assert len(list(db_session.execute(select(PaperTrade)).scalars())) == 1


def test_open_booked_order_stays_unsettled(db_session: Session) -> None:
    broker = _WorkingBroker()
    _, client_id = _ai_buy_booked_while_working(db_session, broker)

    assert settle_booked(db_session, broker) == 0

    assert _row(db_session, client_id).settled_at is None


def test_booked_order_unknown_to_the_broker_is_settled_as_not_found(
    db_session: Session,
) -> None:
    broker = _WorkingBroker()
    _, client_id = _ai_buy_booked_while_working(db_session, broker)

    assert settle_booked(db_session, StubBroker()) == 1

    row = _row(db_session, client_id)
    assert (row.broker_status, row.settled_at is not None) == (NOT_FOUND_STATUS, True)


def test_one_failing_settle_lookup_does_not_stop_the_others(db_session: Session) -> None:
    class _Flaky(_WorkingBroker):
        broken: str | None = None

        def get_order_by_client_id(self, client_order_id: str) -> Order | None:
            if client_order_id == self.broken:
                raise BrokerError("lookup failed")
            return super().get_order_by_client_id(client_order_id)

    broker = _Flaky()
    _, first = _ai_buy_booked_while_working(db_session, broker)
    other = OrderGateway(broker, owner_kind=OrderOwnerKind.ADMIN).buy(
        "XOM", 1, purpose="admin_restore"
    )
    second = other.client_order_id or ""
    broker.settle(first, status=OrderStatus.FILLED, qty=10, price=100.0)
    broker.settle(second, status=OrderStatus.FILLED, qty=1, price=50.0)
    broker.broken = first

    assert settle_booked(db_session, broker) == 1

    assert _row(db_session, first).settled_at is None
    assert _row(db_session, second).settled_at is not None


# --- admin --------------------------------------------------------------------
def test_unfinished_admin_order_is_closed_without_ledger_changes(db_session: Session) -> None:
    broker = StubBroker()

    class _Exploding(StubBroker):
        def buy(self, *args: object, **kwargs: Any) -> Order:  # type: ignore[override]
            order = broker.buy(*args, **kwargs)  # type: ignore[arg-type]
            raise BrokerError(f"timeout after submit {order.order_id}")

    with pytest.raises(BrokerError):
        OrderGateway(_Exploding(), owner_kind=OrderOwnerKind.ADMIN).buy(
            "XOM", 2, purpose="admin_restore"
        )

    result = reconcile_orders(db_session, broker, now=_LATER)

    assert result.booked == 1
    assert list(db_session.execute(select(PaperTrade)).scalars()) == []
    assert list(db_session.execute(select(BotTrade)).scalars()) == []


# --- daily snapshot ----------------------------------------------------------------
def test_daily_snapshot_books_a_late_session_fill_first(db_session: Session) -> None:
    bot = _bot(db_session)
    broker = _WorkingBroker()
    gateway = OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id)
    order = gateway.buy("AAPL", 3, purpose="entry", context={"asset_id": bot.symbols[0].asset_id})
    # The tick stopped waiting; the order filled after the session's last tick.
    broker.settle(order.client_order_id or "", status=OrderStatus.FILLED, qty=3, price=120.0)

    result = bot_service.run_bot_snapshots(db_session, broker=broker, now=_LATER)

    assert (result.snapshots, result.reconciled) == (1, 1)
    db_session.refresh(bot)
    assert [(p.quantity, p.avg_price) for p in bot.positions] == [(3, 120.0)]
    assert bot.cash == pytest.approx(10_000.0 - 360.0)
    [snapshot] = bot_service.list_bot_snapshots(db_session, bot)
    mark = broker.get_quote("AAPL").last or 0.0
    assert snapshot.total_value == pytest.approx(bot.cash + 3 * mark)
    assert _row(db_session, order.client_order_id or "").booked_at is not None


def test_daily_snapshot_runs_when_reconciliation_fails(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    bot = _bot(db_session)
    db_session.commit()

    def _boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("journal unavailable")

    monkeypatch.setattr(bot_service, "reconcile_orders", _boom)

    result = bot_service.run_bot_snapshots(db_session, broker=StubBroker(), now=_LATER)

    assert (result.snapshots, result.reconciled) == (1, 0)
    assert len(bot_service.list_bot_snapshots(db_session, bot)) == 1


# --- one pass per brokerage account -----------------------------------------------
def test_each_account_is_reconciled_with_its_own_broker(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bob exists only in the test's transaction, which the journal's own session can't see.
    monkeypatch.setattr(journal, "session_factory", lambda: _SameTransaction(db_session))
    bob = User(keycloak_sub=f"sub-bob-{uuid.uuid4()}", username="bob")
    db_session.add(bob)
    db_session.flush()
    alice_bot = _bot(db_session, "AAPL")
    bob_bot = _bot(db_session, "MSFT")
    bob_bot.owner_user_id = bob.id
    db_session.flush()
    alice_broker, bob_broker = StubBroker(), StubBroker()
    OrderGateway(
        alice_broker,
        owner_kind=OrderOwnerKind.BOT,
        owner_id=alice_bot.id,
        account_user_id=LEGACY_OWNER_ID,
    ).buy("AAPL", 1, purpose="entry", context={"asset_id": alice_bot.symbols[0].asset_id})
    bob_order = OrderGateway(
        bob_broker, owner_kind=OrderOwnerKind.BOT, owner_id=bob_bot.id, account_user_id=bob.id
    ).buy("MSFT", 2, purpose="entry", context={"asset_id": bob_bot.symbols[0].asset_id})

    # Alice's pass sees only her account's order; Bob's is not looked up at her broker
    # (where it would wrongly read as never submitted).
    alice = reconcile_orders(
        db_session, alice_broker, account_user_id=LEGACY_OWNER_ID, now=_LATER
    )
    assert (alice.booked, alice.closed) == (1, 0)
    assert _row(db_session, bob_order.client_order_id or "").booked_at is None

    bob_pass = reconcile_orders(db_session, bob_broker, account_user_id=bob.id, now=_LATER)
    assert bob_pass.booked == 1
    db_session.refresh(bob_bot)
    assert [p.quantity for p in bob_bot.positions] == [2]


# --- lookup errors and gateway log lines ----------------------------------------
def test_rate_limited_lookup_leaves_the_record_and_logs(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    bot = _bot(db_session)

    class _RateLimited(StubBroker):
        def get_order_by_client_id(self, client_order_id: str) -> Order | None:
            raise BrokerError("too many requests", status_code=429)

    broker = _RateLimited()
    order = OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id).buy(
        "AAPL", 1, purpose="entry", context={"asset_id": bot.symbols[0].asset_id}
    )
    client_id = order.client_order_id or ""

    with caplog.at_level("WARNING", logger="cadence.orders"):
        result = reconcile_orders(db_session, broker, now=_LATER)

    assert (result.booked, result.closed, result.remaining) == (0, 0, 1)
    row = _row(db_session, client_id)
    assert row.booked_at is None
    assert row.state != JournalState.NOT_SUBMITTED.value
    assert any(client_id in m and "status=429" in m for m in caplog.messages)


def test_server_error_during_settle_is_not_read_as_not_found(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    class _Broken(_WorkingBroker):
        def get_order_by_client_id(self, client_order_id: str) -> Order | None:
            raise BrokerError("internal error", status_code=500)

    _, client_id = _ai_buy_booked_while_working(db_session, _WorkingBroker())

    with caplog.at_level("WARNING", logger="cadence.orders"):
        assert settle_booked(db_session, _Broken()) == 0

    row = _row(db_session, client_id)
    assert (row.settled_at, row.broker_status == NOT_FOUND_STATUS) == (None, False)
    assert any(client_id in m and "status=500" in m for m in caplog.messages)


def test_gateway_logs_a_rejection_with_owner_fields(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    from cadence.broker.base import OrderError

    bot = _bot(db_session)

    class _Rejecting(StubBroker):
        def buy(self, *args: Any, **kwargs: Any) -> Order:
            raise OrderError("insufficient buying power", status_code=403)

    gateway = OrderGateway(_Rejecting(), owner_kind=OrderOwnerKind.BOT, owner_id=bot.id)
    with caplog.at_level("WARNING", logger="cadence.orders"), pytest.raises(OrderError):
        gateway.buy("AAPL", 3, purpose="entry", context={"asset_id": bot.symbols[0].asset_id})

    [line] = caplog.messages
    for part in ("entry", "buy", "3", "AAPL", "bot", str(bot.id), "rejected", "buying power"):
        assert part in line


def test_long_only_refusal_is_logged_once(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    bot = _bot(db_session)
    broker = StubBroker()
    position = BotPosition(
        asset_id=bot.symbols[0].asset_id,
        ticker="AAPL",
        alpaca_symbol="AAPL",
        quantity=5.0,
        avg_price=100.0,
        opened_at=datetime.now(UTC),
    )
    bot.positions.append(position)  # the account holds none of it
    db_session.flush()

    with caplog.at_level("WARNING", logger="cadence"):
        ExecutionEngine(db_session, broker).exit(
            bot, position, now=datetime.now(UTC), reason="exit"
        )

    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "refused" in warnings[0] and str(bot.id) in warnings[0] and "AAPL" in warnings[0]
