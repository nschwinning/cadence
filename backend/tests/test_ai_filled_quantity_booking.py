"""AI-portfolio runs book only broker-confirmed fills, at the filled quantity."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from tests.test_ai_portfolio_service import (
    _below_trigger,
    _ledger_by_ticker,
    _stop_loss_session,
)
from tests.test_broker_account import _ai_session
from tests.test_orders_reconcile import _LATER, _row, _WorkingBroker

from cadence.ai_portfolio import service
from cadence.ai_portfolio._helpers import _apply_rebalance_trades
from cadence.ai_portfolio.agent import AITargetAllocation
from cadence.ai_portfolio.constants import EventStatus, EventType
from cadence.ai_portfolio.executor import AIPortfolioExecutor, TradeResult
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.api.app import app
from cadence.api.keys import get_broker
from cadence.broker.models import Order, OrderSide, OrderStatus
from cadence.broker.symbols import symbol_key
from cadence.config import settings
from cadence.orders import journal
from cadence.orders.gateway import OrderGateway
from cadence.orders.models import BrokerOrder, OrderOwnerKind
from cadence.orders.reconcile import reconcile_orders
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import STOP_LOSS_RUN_TRIGGER
from cadence.paper_trading.models import PaperTrade, PaperTradingSession, SessionPosition


@pytest.fixture(autouse=True)
def _short_fill_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "REBALANCE_SELL_FILL_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(settings, "REBALANCE_SELL_FILL_POLL_SECONDS", 0.0)
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.0)


class _PartialFillBroker(_WorkingBroker):
    """Orders stay working until polled; then ``fill_ratio`` of them fills."""

    def __init__(self, fill_ratio: float) -> None:
        super().__init__()
        self._ratio = fill_ratio

    def get_order(self, order_id: str) -> Order | None:
        order = self._orders.get(order_id)
        if order is not None and order.status == OrderStatus.SUBMITTED:
            order.status = OrderStatus.FILLED
            order.filled_quantity = order.quantity * self._ratio
            order.filled_price = 101.0
            order.filled_at = datetime.now(UTC)
        return order


def _buy_ten(db: Session, broker: _WorkingBroker) -> tuple[PaperTradingSession, TradeResult]:
    """Run a one-ticker AI rebalance that buys 10 MSFT and apply its trades."""
    row = _ai_session(db)
    event = AIPortfolioEvent(
        event_type=EventType.REBALANCE.value,
        status=EventStatus.SUCCEEDED.value,
        session_id=row.id,
    )
    db.add(event)
    db.flush()
    price = broker.get_quote("MSFT").last
    executor = AIPortfolioExecutor(
        broker, 10 * price, session_id=row.id, purpose="ai_rebalance"
    )
    target = AITargetAllocation(
        ticker="MSFT",
        company_name="Microsoft",
        allocation_pct=1.0,
        investment_thesis="thesis",
        confidence=0.7,
    )
    [result] = executor.execute_rebalance(
        targets=[target], current_positions={}, base_capital=10 * price
    )
    assert result.executed and result.shares == 10
    executed, _ = _apply_rebalance_trades(
        db, row.id, [result], event_id=event.id, asset_classes={}
    )
    assert executed == 1  # a sent order counts as executed whether or not it filled
    return row, result


def _positions(db: Session) -> dict[str, float]:
    return {p.ticker: p.quantity for p in db.execute(select(SessionPosition)).scalars()}


def test_partial_fill_is_booked_at_the_filled_quantity(db_session: Session) -> None:
    _, result = _buy_ten(db_session, _PartialFillBroker(fill_ratio=0.6))

    assert _positions(db_session) == {"MSFT": pytest.approx(6.0)}
    [trade] = db_session.execute(select(PaperTrade)).scalars()
    assert trade.quantity == pytest.approx(6.0)
    row = _row(db_session, result.client_order_id or "")
    assert row.booked_at is not None
    assert row.booked_quantity == pytest.approx(6.0)


def test_working_order_is_left_to_reconciliation_and_booked_once(
    db_session: Session,
) -> None:
    broker = _WorkingBroker()
    session_row, result = _buy_ten(db_session, broker)

    assert result.order_status == OrderStatus.SUBMITTED
    assert _positions(db_session) == {}
    assert _row(db_session, result.client_order_id or "").booked_at is None
    assert journal.unresolved_tickers(
        db_session, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=session_row.id
    ) == {symbol_key("MSFT")}

    broker.settle(result.client_order_id or "", status=OrderStatus.FILLED, qty=10, price=99.0)
    assert reconcile_orders(db_session, broker, now=_LATER).booked == 1
    assert reconcile_orders(db_session, broker, now=_LATER).booked == 0

    assert _positions(db_session) == {"MSFT": 10}
    [trade] = db_session.execute(select(PaperTrade)).scalars()
    assert trade.signal_type == "ai_rebalance_buy_reconciled"


def test_pending_stop_loss_sell_quarantines_without_booking_and_is_not_resent(
    db_session: Session,
) -> None:
    session_id, broker = _stop_loss_session(db_session, "AAPL", pct=0.15)
    held = _ledger_by_ticker(db_session, session_id)["AAPL"]
    broker.set_overrides({"AAPL": _below_trigger(held, 0.15)})
    sells: list[Order] = []

    def working_sell(order: Order) -> Order:  # sells are accepted but never fill
        order.order_id = broker._next_order_id()
        order.status = OrderStatus.SUBMITTED
        broker._orders[order.order_id] = order
        sells.append(order)
        return order

    broker.submit_order = working_sell  # type: ignore[method-assign]

    [outcome] = service.scan_stop_losses(db_session, broker=broker)

    assert outcome.quantity == 0  # nothing booked yet
    assert _ledger_by_ticker(db_session, session_id)["AAPL"].quantity == held.quantity
    runs = paper_service.get_session_runs(db_session, session_id, limit=100)
    assert any(r.run_trigger == STOP_LOSS_RUN_TRIGGER for r in runs)
    assert "AAPL" in paper_service.list_active_quarantined_tickers(db_session, session_id)

    # The next scan finds the position still breached but its exit still open.
    assert service.scan_stop_losses(db_session, broker=broker) == []
    assert len(sells) == 1

    # Once it fills, reconciliation books the exit and its P&L exactly once.
    [sell] = sells
    sell.status = OrderStatus.FILLED
    sell.filled_quantity = sell.quantity
    sell.filled_price = 90.0
    assert reconcile_orders(db_session, broker, now=_LATER).booked == 1
    assert "AAPL" not in _ledger_by_ticker(db_session, session_id)
    trade = db_session.execute(
        select(PaperTrade).where(PaperTrade.side == OrderSide.SELL.value)
    ).scalar_one()
    assert trade.signal_type == "stop_loss_close_reconciled"


def test_reconcile_daily_books_a_deferred_ai_fill(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    session_row = _ai_session(db_session)
    broker = _WorkingBroker()
    order = OrderGateway(
        broker, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=session_row.id
    ).buy("MSFT", 4, purpose="ai_rebalance_buy")
    client_id = order.client_order_id or ""
    broker.settle(client_id, status=OrderStatus.FILLED, qty=4, price=100.0)
    # Past the run's lease, as the next day's job would find it.
    db_session.execute(
        update(BrokerOrder)
        .where(BrokerOrder.client_order_id == client_id)
        .values(lease_until=datetime.now(UTC) - timedelta(minutes=1))
    )
    app.dependency_overrides[get_broker] = lambda: broker

    resp = client.post(
        "/api/v1/ai-portfolio/reconcile-daily", headers={"X-Cron-Token": "secret"}
    )

    assert resp.status_code == 200
    assert resp.json()["orders_booked"] == 1
    assert _positions(db_session) == {"MSFT": 4}
    again = client.post(
        "/api/v1/ai-portfolio/reconcile-daily", headers={"X-Cron-Token": "secret"}
    )
    assert again.json()["orders_booked"] == 0
