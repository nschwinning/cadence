"""Tests for the journaled order lists (per portfolio/bot and per account)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from tests.test_auth import auth_on  # noqa: F401  (fixture)
from tests.test_broker_account import _ai_session, _bot
from tests.test_user_ownership import (  # noqa: F401  (fixtures)
    _alice,
    _bob,
    alice_data,
    asset,
    users,
)

from cadence.accounts.models import LEGACY_OWNER_ID, User
from cadence.assets.models import Asset
from cadence.orders.models import BrokerOrder, JournalState, OrderOwnerKind
from cadence.orders.tracking import (
    ACCOUNT_CORRECTION_LABEL,
    DisplayState,
    OrderFilters,
    list_account_orders,
    list_owner_orders,
)
from cadence.strategy_bots.service import bot_display_name

_T0 = datetime(2026, 6, 1, 14, 30, tzinfo=UTC)


def _order(
    db: Session,
    *,
    owner_kind: OrderOwnerKind = OrderOwnerKind.AI_SESSION,
    owner_id: uuid.UUID | None = None,
    account: uuid.UUID = LEGACY_OWNER_ID,
    ticker: str = "AAPL",
    minute: int = 0,
    quantity: float = 10,
    **fields: Any,
) -> BrokerOrder:
    row = BrokerOrder(
        account_user_id=account,
        client_order_id=f"cad-t-{uuid.uuid4().hex}",
        owner_kind=owner_kind.value,
        owner_id=owner_id,
        ticker=ticker,
        broker_symbol=ticker,
        asset_class="equity",
        side="buy",
        quantity=quantity,
        purpose="ai_rebalance_buy",
        context={},
        state=fields.pop("state", JournalState.RESOLVED.value),
        lease_until=_T0,
        created_at=_T0 + timedelta(minutes=minute),
        **fields,
    )
    db.add(row)
    db.flush()
    return row


def _booked(**extra: Any) -> dict[str, Any]:
    return {"booked_at": _T0, "booked_quantity": 10.0, "broker_status": "filled", **extra}


def test_owner_orders_page_newest_first_with_the_total(db_session: Session) -> None:
    owner = uuid.uuid4()
    for minute in range(25):
        _order(db_session, owner_id=owner, minute=minute)
    _order(db_session, owner_id=uuid.uuid4())  # someone else's

    first, total = list_owner_orders(
        db_session, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=owner
    )
    rest, _ = list_owner_orders(
        db_session, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=owner, offset=20
    )

    assert total == 25
    assert len(first) == 20 and len(rest) == 5
    assert first[0].created_at == _T0 + timedelta(minutes=24)
    assert rest[-1].created_at == _T0


def test_display_states_and_drift(db_session: Session) -> None:
    owner = uuid.uuid4()
    _order(db_session, owner_id=owner, minute=0, state=JournalState.SUBMITTED.value)
    _order(db_session, owner_id=owner, minute=1, state=JournalState.NOT_SUBMITTED.value)
    _order(
        db_session,
        owner_id=owner,
        minute=2,
        **_booked(settled_at=_T0, filled_quantity=6.0, broker_status="cancelled"),
    )

    entries, _ = list_owner_orders(
        db_session, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=owner
    )

    assert [(e.state, e.drift) for e in entries] == [
        (DisplayState.BOOKED, True),
        (DisplayState.CLOSED_OUT, False),
        (DisplayState.PENDING, False),
    ]
    assert (entries[0].quantity, entries[0].filled_quantity, entries[0].booked_quantity) == (
        10,
        6,
        10,
    )
    assert entries[2].booked_quantity is None


def test_account_log_matches_any_symbol_spelling(db_session: Session) -> None:
    for ticker in ("BTC/USD", "BTCUSD", "BTC-USD", "ETH-USD"):
        _order(db_session, owner_kind=OrderOwnerKind.ADMIN, ticker=ticker)

    entries, total = list_account_orders(
        db_session, account_user_id=LEGACY_OWNER_ID, filters=OrderFilters(symbol="btc/usd")
    )

    assert total == 3
    assert {e.ticker for e in entries} == {"BTC/USD", "BTCUSD", "BTC-USD"}


def test_account_log_filters_drift_state_and_owner(db_session: Session) -> None:
    owner = uuid.uuid4()
    drifted = _order(db_session, owner_id=owner, **_booked(settled_at=_T0, filled_quantity=6.0))
    _order(db_session, owner_id=owner, **_booked(settled_at=_T0, filled_quantity=10.0))
    _order(db_session, owner_id=owner, **_booked(filled_quantity=6.0))  # not settled yet
    _order(db_session, owner_id=owner, state=JournalState.SUBMITTED.value)
    _order(db_session, owner_kind=OrderOwnerKind.ADMIN, state=JournalState.SUBMITTED.value)

    def _list(**filters: Any) -> list[str]:
        entries, _ = list_account_orders(
            db_session, account_user_id=LEGACY_OWNER_ID, filters=OrderFilters(**filters)
        )
        return [e.client_order_id for e in entries]

    assert _list(drift_only=True) == [drifted.client_order_id]
    assert len(_list(state=DisplayState.PENDING)) == 2
    assert len(_list(state=DisplayState.BOOKED)) == 3
    assert len(_list(owner_kind=OrderOwnerKind.AI_SESSION, owner_id=owner)) == 4
    assert len(_list(owner_kind=OrderOwnerKind.ADMIN)) == 1


def test_account_log_excludes_other_users_and_labels_owners(
    db_session: Session, asset: Asset  # noqa: F811
) -> None:
    bob = User(keycloak_sub=f"sub-bob-{uuid.uuid4()}", username="bob")
    db_session.add(bob)
    db_session.flush()
    ai = _ai_session(db_session, name="Growth")
    bot = _bot(db_session, "AAPL")
    _order(db_session, owner_id=ai.id, minute=0)
    _order(db_session, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id, minute=1)
    _order(db_session, owner_kind=OrderOwnerKind.ADMIN, minute=2)
    _order(db_session, owner_id=uuid.uuid4(), account=bob.id, minute=3)

    entries, total = list_account_orders(db_session, account_user_id=LEGACY_OWNER_ID)

    assert total == 3
    assert [e.owner_label for e in entries] == [
        ACCOUNT_CORRECTION_LABEL,
        bot_display_name(bot),
        "Growth",
    ]


# --- API --------------------------------------------------------------------------
def test_owner_reads_their_portfolio_orders_with_drift(
    client: TestClient,
    db_session: Session,
    users: dict[str, uuid.UUID],  # noqa: F811
    alice_data: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    session_id = alice_data["session_id"]
    _order(
        db_session,
        owner_id=session_id,
        account=users["alice"],
        **_booked(settled_at=_T0, filled_quantity=6.0, broker_status="cancelled"),
    )

    resp = client.get(f"/api/v1/paper-trading/sessions/{session_id}/orders", headers=_alice())

    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    [item] = body["items"]
    assert (item["quantity"], item["filled_quantity"], item["booked_quantity"]) == (10, 6, 10)
    assert (item["state"], item["drift"]) == ("booked", True)


def test_another_users_portfolio_orders_are_not_found(
    client: TestClient, alice_data: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    resp = client.get(
        f"/api/v1/paper-trading/sessions/{alice_data['session_id']}/orders", headers=_bob()
    )

    assert resp.status_code == 404


def test_bot_without_orders_lists_nothing(
    client: TestClient, alice_data: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    resp = client.get(f"/api/v1/bots/sessions/{alice_data['bot_id']}/orders", headers=_alice())

    assert resp.status_code == 200
    assert resp.json() == {"items": [], "total": 0}


def test_account_orders_are_the_callers_own(
    client: TestClient, db_session: Session, users: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    _order(db_session, owner_kind=OrderOwnerKind.ADMIN, account=users["alice"], ticker="BTC/USD")
    _order(db_session, owner_kind=OrderOwnerKind.ADMIN, account=users["alice"], ticker="AAPL")
    _order(db_session, owner_kind=OrderOwnerKind.ADMIN, account=users["bob"], ticker="BTC/USD")

    all_resp = client.get("/api/v1/account/orders", headers=_alice())
    btc_resp = client.get(
        "/api/v1/account/orders", params={"symbol": "BTCUSD"}, headers=_alice()
    )

    assert all_resp.json()["total"] == 2
    [item] = btc_resp.json()["items"]
    assert (item["ticker"], item["owner_label"]) == ("BTC/USD", ACCOUNT_CORRECTION_LABEL)
    too_many = client.get("/api/v1/account/orders", params={"limit": 101}, headers=_alice())
    assert too_many.status_code == 422
