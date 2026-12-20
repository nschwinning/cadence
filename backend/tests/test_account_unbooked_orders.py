"""Account fix actions are withheld while an order for the symbol is journaled but unbooked."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.test_broker_account import _ai_session, _broker, _ledger, _row, _use_broker
from tests.test_crypto_fee_holdings import _crypto_broker

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.broker.models import AssetClass, Position
from cadence.broker_account import service
from cadence.orders.gateway import OrderGateway
from cadence.orders.models import BrokerOrder, JournalState, OrderOwnerKind
from cadence.orders.reconcile import reconcile_orders
from cadence.paper_trading.models import SessionPosition


def _unbooked(db: Session, ticker: str, side: str = "buy", qty: float = 1.0) -> None:
    db.add(
        BrokerOrder(
            client_order_id=f"test-{uuid.uuid4()}",
            owner_kind=OrderOwnerKind.AI_SESSION.value,
            ticker=ticker,
            broker_symbol=ticker.replace("-", "/"),
            asset_class="crypto" if ticker.endswith("-USD") else "equity",
            side=side,
            quantity=qty,
            purpose="ai_rebalance_" + side,
            state=JournalState.SUBMITTED.value,
            lease_until=datetime.now(UTC),
        )
    )
    db.flush()


def _positions(*holdings: tuple[str, float]) -> list[Position]:
    return [Position(symbol=s, quantity=q, avg_cost=100.0) for s, q in holdings]


def test_awaiting_booking_withholds_every_fix() -> None:
    cadence = {
        "NVDA": ("NVDA", 10.0, AssetClass.EQUITY),
        "XOM": ("XOM", 0.0, AssetClass.EQUITY),
        "ADAUSD": ("ADA-USD", 1000.0, AssetClass.CRYPTO),
    }
    broker = _positions(("NVDA", 6), ("XOM", 3), ("ADA-USD", 997.5))
    broker[2].asset_class = AssetClass.CRYPTO
    keys = frozenset({"NVDA", "XOM", "ADAUSD"})

    before = service.compare_positions(broker, cadence, [])
    assert (_row(before, "NVDA").restorable, _row(before, "XOM").flattenable) == (True, True)
    assert _row(before, "ADA-USD").write_off_eligible is True
    assert not any(r.awaiting_booking for r in before)

    rows = service.compare_positions(broker, cadence, [], keys)

    nvda, xom, ada = _row(rows, "NVDA"), _row(rows, "XOM"), _row(rows, "ADA-USD")
    assert (nvda.status, nvda.awaiting_booking, nvda.restorable) == ("shortfall", True, False)
    assert (xom.status, xom.awaiting_booking, xom.flattenable) == ("orphan", True, False)
    assert (ada.awaiting_booking, ada.write_off_eligible, ada.restorable) == (True, False, False)
    assert nvda.pending_order is False


def test_filled_unbooked_close_sell_is_not_restored(db_session: Session) -> None:
    session_row = _ai_session(db_session)
    _ledger(db_session, session_row, "AAPL", 5, 100.0)
    broker = _broker(("AAPL", 5))
    # The close sell fills at the broker, but its owner has not booked it yet.
    OrderGateway(
        broker,
        owner_kind=OrderOwnerKind.AI_SESSION,
        owner_id=session_row.id,
        account_user_id=LEGACY_OWNER_ID,
    ).sell("AAPL", 5, purpose="ai_close_close")

    row = _row(service.account_overview(db_session, broker, owner=LEGACY_OWNER_ID).positions, "AAPL")
    assert (row.status, row.awaiting_booking, row.restorable) == ("shortfall", True, False)

    for symbol in ("AAPL", None):
        outcomes = service.restore_positions(
            db_session, broker, symbol=symbol, account_user_id=LEGACY_OWNER_ID
        )
        assert [(o.symbol, o.result, o.reason) for o in outcomes] == [
            ("AAPL", "skipped", "awaiting_booking")
        ]
    assert broker.get_position("AAPL") is None

    reconcile_orders(db_session, broker, now=datetime.now(UTC) + timedelta(hours=1))
    db_session.expire_all()
    after = service.account_overview(db_session, broker, owner=LEGACY_OWNER_ID).positions
    assert [r.symbol for r in after if r.status != "matched"] == []


def test_unbooked_buy_is_not_flattened(db_session: Session) -> None:
    broker = _broker(("XOM", 3))
    _unbooked(db_session, "XOM", qty=3)

    row = _row(service.account_overview(db_session, broker).positions, "XOM")
    assert (row.status, row.awaiting_booking, row.flattenable) == ("orphan", True, False)
    outcomes = service.flatten_orphans(db_session, broker)
    assert [(o.result, o.reason) for o in outcomes] == [("skipped", "awaiting_booking")]
    assert broker.get_position("XOM").quantity == 3  # type: ignore[union-attr]


def test_unbooked_crypto_order_blocks_the_write_off(db_session: Session) -> None:
    _ledger(db_session, _ai_session(db_session), "ADA-USD", 1000, 0.5)
    broker = _crypto_broker(("ADA-USD", 997.5))
    _unbooked(db_session, "ADA-USD", side="sell", qty=2.5)

    row = _row(service.account_overview(db_session, broker).positions, "ADA-USD")
    assert (row.awaiting_booking, row.write_off_eligible) == (True, False)
    assert service.write_off_positions(db_session, broker) == []
    [outcome] = service.write_off_positions(db_session, broker, symbol="ADA-USD")
    assert (outcome.result, outcome.reason) == ("skipped", "awaiting_booking")
    db_session.expire_all()
    assert [p.quantity for p in db_session.execute(select(SessionPosition)).scalars()] == [1000]


def test_unbooked_symbols_are_owner_scoped(db_session: Session) -> None:
    _unbooked(db_session, "BTC-USD")

    assert service.unbooked_symbols(db_session, LEGACY_OWNER_ID) == frozenset({"BTCUSD"})
    assert service.unbooked_symbols(db_session, uuid.uuid4()) == frozenset()


def test_overview_api_exposes_awaiting_booking(client: TestClient, db_session: Session) -> None:
    _unbooked(db_session, "XOM", qty=3)
    _use_broker(_broker(("XOM", 3)))

    [position] = client.get("/api/v1/account").json()["positions"]

    assert (position["awaiting_booking"], position["flattenable"]) == (True, False)
