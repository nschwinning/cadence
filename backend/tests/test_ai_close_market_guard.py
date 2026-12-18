"""Closing an AI portfolio is refused while the market is closed and it holds stocks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from tests.test_ai_portfolio_service import _crypto_provider
from tests.test_orders_reconcile import _WorkingBroker

from cadence.ai_portfolio import service
from cadence.ai_portfolio._helpers import _apply_rebalance_trades
from cadence.ai_portfolio.agent import AITargetAllocation
from cadence.ai_portfolio.constants import AI_STRATEGY_KEY, EventStatus, EventType
from cadence.ai_portfolio.errors import SessionNotEligibleError
from cadence.ai_portfolio.executor import AIPortfolioExecutor
from cadence.ai_portfolio.flows.close import MARKET_CLOSED_MESSAGE
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.api.app import app
from cadence.api.keys import get_broker
from cadence.assets import service as assets_service
from cadence.broker.models import AssetClass, OrderStatus
from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.orders.models import BrokerOrder
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import Benchmark, SessionStatus
from cadence.paper_trading.models import PaperTradingSession, SessionPosition
from cadence.portfolios import service as portfolios_service


@pytest.fixture(autouse=True)
def _short_fill_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "REBALANCE_SELL_FILL_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(settings, "REBALANCE_SELL_FILL_POLL_SECONDS", 0.0)
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.0)


class _ClockBroker(StubBroker):
    """A stub broker whose market clock the test controls (``None`` = clock fails)."""

    def __init__(self, market_open: bool | None) -> None:
        super().__init__()
        self.market_open = market_open

    def is_market_open(self) -> bool:
        if self.market_open is None:
            raise RuntimeError("clock unavailable")
        return self.market_open


class _ClosedWorkingBroker(_WorkingBroker):
    def is_market_open(self) -> bool:
        return False


def _entry(ticker: str, quantity: float) -> SessionPosition:
    return SessionPosition(ticker=ticker, quantity=quantity, avg_cost=10.0)


def _ai_session(db: Session) -> PaperTradingSession:
    portfolio = portfolios_service.create_portfolio(db, name="AI", stocks=["AAPL"])
    return paper_service.create_session(
        db,
        portfolio_id=portfolio.id,
        strategy_key=AI_STRATEGY_KEY,
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
        allocated_capital=10_000.0,
    )


def _hold(
    db: Session, broker: StubBroker, row: PaperTradingSession, ticker: str, qty: float
) -> None:
    """Record ``qty`` of ``ticker`` on the session's ledger and at the broker."""
    cls = AssetClass.CRYPTO if ticker.endswith("-USD") else AssetClass.EQUITY
    broker.buy(ticker, qty, asset_class=cls)
    db.add(SessionPosition(session_id=row.id, ticker=ticker, quantity=qty, avg_cost=10.0))
    db.commit()


def _add_crypto(db: Session) -> None:
    assets_service.add_asset(db, "BTC-USD", _crypto_provider(), StubBroker())


def _close_events(db: Session, row: PaperTradingSession) -> int:
    return db.execute(
        select(func.count())
        .select_from(AIPortfolioEvent)
        .where(AIPortfolioEvent.session_id == row.id)
        .where(AIPortfolioEvent.event_type == EventType.CLOSE.value)
    ).scalar_one()


# --- helper -----------------------------------------------------------------------
_CLASSES = {"AAPL": AssetClass.EQUITY, "BTC-USD": AssetClass.CRYPTO}


def test_helper_blocks_equity_while_closed() -> None:
    assert service.close_blocked_by_market([_entry("AAPL", 3)], _CLASSES, False)


def test_helper_allows_crypto_only_while_closed() -> None:
    assert not service.close_blocked_by_market([_entry("BTC-USD", 0.5)], _CLASSES, False)


def test_helper_allows_empty_ledger_while_closed() -> None:
    assert not service.close_blocked_by_market([], _CLASSES, False)


def test_helper_ignores_zero_quantity_equity() -> None:
    ledger = [_entry("AAPL", 0), _entry("BTC-USD", 0.5)]
    assert not service.close_blocked_by_market(ledger, _CLASSES, False)


def test_helper_allows_equity_while_open() -> None:
    assert not service.close_blocked_by_market([_entry("AAPL", 3)], _CLASSES, True)


def test_helper_treats_unknown_ticker_as_equity() -> None:
    assert service.close_blocked_by_market([_entry("ZZZZ", 1)], _CLASSES, False)


# --- flow -------------------------------------------------------------------------
def test_close_refused_for_equities_while_market_closed(db_session: Session) -> None:
    broker = _ClockBroker(market_open=False)
    row = _ai_session(db_session)
    _hold(db_session, broker, row, "AAPL", 3)
    orders_before = len(broker._orders)

    with pytest.raises(SessionNotEligibleError) as exc:
        service.close_session(db_session, row.id, broker)

    assert str(exc.value) == MARKET_CLOSED_MESSAGE
    assert _close_events(db_session, row) == 0
    assert len(broker._orders) == orders_before  # no sell submitted
    db_session.refresh(row)
    assert row.status == SessionStatus.ACTIVE.value


def test_crypto_only_session_closes_while_market_closed(db_session: Session) -> None:
    _add_crypto(db_session)
    broker = _ClockBroker(market_open=False)
    row = _ai_session(db_session)
    _hold(db_session, broker, row, "BTC-USD", 0.5)

    event = service.close_session(db_session, row.id, broker)

    assert event.status == EventStatus.SUCCEEDED.value
    db_session.refresh(row)
    assert row.status == SessionStatus.STOPPED.value
    assert paper_service.list_open_positions(db_session, row.id) == []


def test_empty_session_closes_while_market_closed(db_session: Session) -> None:
    broker = _ClockBroker(market_open=False)
    row = _ai_session(db_session)

    service.close_session(db_session, row.id, broker)

    db_session.refresh(row)
    assert row.status == SessionStatus.STOPPED.value
    assert broker._orders == {}


def test_equity_session_closes_while_market_open(db_session: Session) -> None:
    broker = _ClockBroker(market_open=True)
    row = _ai_session(db_session)
    _hold(db_session, broker, row, "AAPL", 3)

    event = service.close_session(db_session, row.id, broker)

    assert event.status == EventStatus.SUCCEEDED.value
    db_session.refresh(row)
    assert row.status == SessionStatus.STOPPED.value
    assert broker.get_positions() == []


def test_unreadable_clock_allows_the_close(db_session: Session) -> None:
    broker = _ClockBroker(market_open=None)
    row = _ai_session(db_session)
    _hold(db_session, broker, row, "AAPL", 3)

    event = service.close_session(db_session, row.id, broker)

    assert event.status == EventStatus.SUCCEEDED.value
    db_session.refresh(row)
    assert row.status == SessionStatus.STOPPED.value


def test_unbooked_equity_fill_is_reconciled_before_the_guard(db_session: Session) -> None:
    broker = _ClosedWorkingBroker()
    row = _ai_session(db_session)
    event = AIPortfolioEvent(
        event_type=EventType.REBALANCE.value,
        status=EventStatus.SUCCEEDED.value,
        session_id=row.id,
    )
    db_session.add(event)
    db_session.flush()
    price = broker.get_quote("MSFT").last or 0.0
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
    _apply_rebalance_trades(db_session, row.id, [result], event_id=event.id, asset_classes={})
    db_session.commit()
    # The buy is still working, so nothing is on the ledger yet.
    assert paper_service.list_open_positions(db_session, row.id) == []

    # It then fills at the broker but is never booked; its lease has expired.
    broker.settle(result.client_order_id or "", status=OrderStatus.FILLED, qty=10, price=99.0)
    db_session.execute(
        update(BrokerOrder).values(lease_until=datetime.now(UTC) - timedelta(minutes=1))
    )
    db_session.commit()

    with pytest.raises(SessionNotEligibleError):
        service.close_session(db_session, row.id, broker)

    ledger = {p.ticker: p.quantity for p in paper_service.list_open_positions(db_session, row.id)}
    assert ledger == {"MSFT": 10}
    assert _close_events(db_session, row) == 0


# --- API --------------------------------------------------------------------------
def test_close_endpoint_409_with_market_closed_message(
    client: TestClient, db_session: Session
) -> None:
    broker = _ClockBroker(market_open=False)
    app.dependency_overrides[get_broker] = lambda: broker
    row = _ai_session(db_session)
    _hold(db_session, broker, row, "AAPL", 3)

    resp = client.post(f"/api/v1/ai-portfolio/sessions/{row.id}/close")

    assert resp.status_code == 409
    assert resp.json()["detail"] == MARKET_CLOSED_MESSAGE


def test_close_readiness_reports_refused_close(
    client: TestClient, db_session: Session
) -> None:
    broker = _ClockBroker(market_open=False)
    app.dependency_overrides[get_broker] = lambda: broker
    row = _ai_session(db_session)
    _hold(db_session, broker, row, "AAPL", 3)

    resp = client.get(f"/api/v1/ai-portfolio/sessions/{row.id}/close-readiness")

    assert resp.status_code == 200
    assert resp.json() == {
        "market_open": False,
        "holds_equities": True,
        "can_close_now": False,
    }


def test_close_readiness_allows_crypto_only(
    client: TestClient, db_session: Session
) -> None:
    _add_crypto(db_session)
    broker = _ClockBroker(market_open=False)
    app.dependency_overrides[get_broker] = lambda: broker
    row = _ai_session(db_session)
    _hold(db_session, broker, row, "BTC-USD", 0.5)

    resp = client.get(f"/api/v1/ai-portfolio/sessions/{row.id}/close-readiness")

    assert resp.status_code == 200
    assert resp.json() == {
        "market_open": False,
        "holds_equities": False,
        "can_close_now": True,
    }


def test_close_readiness_unknown_session_404(client: TestClient) -> None:
    resp = client.get(
        "/api/v1/ai-portfolio/sessions/00000000-0000-0000-0000-000000000000/close-readiness"
    )
    assert resp.status_code == 404
