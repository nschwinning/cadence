"""Booking an order records the broker's final fill on its journal row (no false drift)."""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session
from tests.test_ai_filled_quantity_booking import _buy_ten, _PartialFillBroker
from tests.test_orders_reconcile import _bot, _row

from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.orders import journal
from cadence.orders.gateway import OrderGateway
from cadence.orders.models import BrokerOrder, JournalState, OrderOwnerKind
from cadence.strategy_bots.engine import ExecutionEngine


@pytest.fixture(autouse=True)
def _short_fill_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "REBALANCE_SELL_FILL_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(settings, "REBALANCE_SELL_FILL_POLL_SECONDS", 0.0)
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.0)


def _submitted_pending(db: Session, quantity: float = 1.221186) -> str:
    """A journaled order whose stored broker answer is the submission's: pending, 0."""
    order = OrderGateway(
        StubBroker(), owner_kind=OrderOwnerKind.AI_SESSION, owner_id=uuid.uuid4()
    ).buy("TMO", quantity, purpose="ai_close_close")
    client_id = order.client_order_id or ""
    db.execute(
        update(BrokerOrder)
        .where(BrokerOrder.client_order_id == client_id)
        .values(broker_status="pending", filled_quantity=0.0, filled_price=None)
    )
    return client_id


# --- journal.mark_booked -----------------------------------------------------------------
def test_booking_with_the_final_fill_records_it_and_shows_no_drift(db_session: Session) -> None:
    client_id = _submitted_pending(db_session)

    journal.mark_booked(
        db_session,
        client_id,
        booked_quantity=1.221186,
        broker_status="filled",
        filled_quantity=1.221186,
        filled_price=512.3,
    )

    row = _row(db_session, client_id)
    assert (row.broker_status, row.filled_quantity, row.filled_price) == (
        "filled",
        pytest.approx(1.221186),
        pytest.approx(512.3),
    )
    assert row.settled_at is not None
    assert not journal.has_drift(row)


def test_booking_without_the_fill_is_left_for_the_settle_pass(db_session: Session) -> None:
    client_id = _submitted_pending(db_session)

    journal.mark_booked(
        db_session, client_id, booked_quantity=1.221186, broker_status="filled"
    )

    row = _row(db_session, client_id)
    assert row.booked_at is not None
    assert row.state == JournalState.RESOLVED.value
    assert (row.settled_at, row.broker_status, row.filled_quantity) == (None, "pending", 0.0)
    assert not journal.has_drift(row)


def test_true_over_booking_is_still_drift(db_session: Session) -> None:
    client_id = _submitted_pending(db_session, quantity=10)

    journal.mark_booked(
        db_session,
        client_id,
        booked_quantity=10,
        broker_status="cancelled",
        filled_quantity=6,
        filled_price=100.0,
    )

    row = _row(db_session, client_id)
    assert row.settled_at is not None
    assert journal.has_drift(row)


# --- run paths ---------------------------------------------------------------------------
def test_ai_run_books_an_order_that_filled_while_it_waited(db_session: Session) -> None:
    _, result = _buy_ten(db_session, _PartialFillBroker(fill_ratio=1.0))

    row = _row(db_session, result.client_order_id or "")
    assert (row.broker_status, row.filled_quantity, row.filled_price) == (
        "filled",
        pytest.approx(10.0),
        pytest.approx(101.0),
    )
    assert row.booked_quantity == pytest.approx(10.0)
    assert row.settled_at is not None
    assert not journal.has_drift(row)


def test_bot_entry_polled_to_filled_records_the_fill(db_session: Session) -> None:
    bot = _bot(db_session)
    broker = _PartialFillBroker(fill_ratio=1.0)
    engine = ExecutionEngine(db_session, broker, poll_interval_seconds=0.0)
    price = broker.get_quote("AAPL").last
    assert price is not None

    outcome = engine.enter(
        bot,
        asset_id=bot.symbols[0].asset_id,
        ticker="AAPL",
        symbol="AAPL",
        shares=5,
        price=price,
        now=datetime.now(UTC),
        reason="entry",
    )

    assert outcome.action == "enter"
    [row] = db_session.execute(select(BrokerOrder)).scalars()
    db_session.refresh(row)
    assert (row.broker_status, row.filled_quantity, row.filled_price) == (
        "filled",
        pytest.approx(5.0),
        pytest.approx(101.0),
    )
    assert row.settled_at is not None
    assert not journal.has_drift(row)


# --- data repair -------------------------------------------------------------------------
def _repair_sql() -> str:
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "a7c9e1b3d5f6_resettle_stale_booked_orders.py"
    )
    spec = importlib.util.spec_from_file_location("resettle_migration", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return str(module.RESETTLE_SQL)


def _settled_row(db: Session, *, kind: str, status: str | None) -> BrokerOrder:
    now = datetime.now(UTC)
    row = BrokerOrder(
        client_order_id=journal.new_client_order_id(OrderOwnerKind.BOT),
        owner_kind=kind,
        owner_id=uuid.uuid4(),
        ticker="TMO",
        broker_symbol="TMO",
        asset_class="us_equity",
        side="sell",
        quantity=1.221186,
        purpose="ai_close_close",
        state=JournalState.RESOLVED.value,
        lease_until=now,
        booked_at=now,
        booked_quantity=0.0 if kind == "admin" else 1.221186,
        broker_status=status,
        filled_quantity=0.0,
        settled_at=now,
    )
    db.add(row)
    db.flush()
    return row


def test_repair_unsettles_only_stale_non_final_ledger_rows(db_session: Session) -> None:
    stale = _settled_row(db_session, kind="ai_session", status="pending")
    stale_bot = _settled_row(db_session, kind="bot", status="submitted")
    final = _settled_row(db_session, kind="ai_session", status="filled")
    admin = _settled_row(db_session, kind="admin", status="pending")
    unknown = _settled_row(db_session, kind="bot", status=None)
    assert journal.has_drift(stale)

    db_session.execute(text(_repair_sql()))
    db_session.expire_all()

    assert stale.settled_at is None and stale_bot.settled_at is None
    assert not journal.has_drift(stale)
    assert final.settled_at is not None
    assert admin.settled_at is not None
    assert unknown.settled_at is not None
