"""Journal writes for broker orders.

Rows are written through **independent, immediately committed sessions** (never the
caller's), so the record of an order survives whatever happens to the caller's unit of
work afterwards. The one exception is :func:`mark_booked`, which runs in the caller's
session on purpose: the booking mark must commit or roll back together with the ledger
writes it describes.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, func, select, update
from sqlalchemy.orm import Session

from cadence import database
from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.broker.models import Order
from cadence.broker.symbols import symbol_key
from cadence.orders.models import (
    FINAL_BROKER_STATUSES,
    UNRESOLVED_STATES,
    BrokerOrder,
    JournalState,
    OrderOwnerKind,
)

_KIND_TAG = {
    OrderOwnerKind.BOT: "b",
    OrderOwnerKind.AI_SESSION: "a",
    OrderOwnerKind.ADMIN: "x",
}


class AlreadyBookedError(Exception):
    """The order was already booked (or closed out) — the caller must not book it again."""


def _session_factory() -> Session:
    # Resolved per call so a rebound ``SessionLocal`` (tests) is honoured.
    return database.SessionLocal()


#: Overridable in tests; production writes through the app's ``SessionLocal``.
session_factory: Callable[[], Session] = _session_factory


@contextmanager
def _independent() -> Iterator[Session]:
    db = session_factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _now() -> datetime:
    return datetime.now(UTC)


def new_client_order_id(owner_kind: OrderOwnerKind) -> str:
    """A client order id unique across every order Cadence has ever sent."""
    return f"cad-{_KIND_TAG[owner_kind]}-{uuid.uuid4().hex}"


def _account_for(
    db: Session, owner_kind: OrderOwnerKind, owner_id: uuid.UUID | None
) -> uuid.UUID:
    """The user an order trades for: its bot's or AI portfolio's owner (else legacy)."""
    from cadence.paper_trading.models import PaperTradingSession
    from cadence.portfolios.models import Portfolio
    from cadence.strategy_bots.models import BotSession

    owner: uuid.UUID | None = None
    if owner_id is not None and owner_kind is OrderOwnerKind.BOT:
        owner = db.execute(
            select(BotSession.owner_user_id).where(BotSession.id == owner_id)
        ).scalar_one_or_none()
    elif owner_id is not None and owner_kind is OrderOwnerKind.AI_SESSION:
        owner = db.execute(
            select(Portfolio.owner_user_id)
            .join(PaperTradingSession, PaperTradingSession.portfolio_id == Portfolio.id)
            .where(PaperTradingSession.id == owner_id)
        ).scalar_one_or_none()
    return owner if owner is not None else LEGACY_OWNER_ID


def record_intent(
    *,
    owner_kind: OrderOwnerKind,
    owner_id: uuid.UUID | None,
    ticker: str,
    broker_symbol: str,
    asset_class: str,
    side: str,
    quantity: float,
    purpose: str,
    context: dict[str, Any] | None,
    lease: timedelta,
    state: JournalState = JournalState.INTENT,
    error: str | None = None,
    account_user_id: uuid.UUID | None = None,
) -> str:
    """Durably record an intended order before it is sent; return its client order id.

    ``account_user_id`` is the user whose account the order trades for; when omitted it
    is derived from the owning bot or AI portfolio (the legacy owner otherwise).
    """
    client_order_id = new_client_order_id(owner_kind)
    with _independent() as db:
        account = account_user_id or _account_for(db, owner_kind, owner_id)
        db.add(
            BrokerOrder(
                account_user_id=account,
                client_order_id=client_order_id,
                owner_kind=owner_kind.value,
                owner_id=owner_id,
                ticker=ticker,
                broker_symbol=broker_symbol,
                asset_class=asset_class,
                side=side,
                quantity=quantity,
                purpose=purpose,
                context=context or {},
                state=state.value,
                error=error,
                lease_until=_now() + lease,
            )
        )
    return client_order_id


def record_submitted(
    client_order_id: str,
    *,
    order: Order | None,
    error: str | None = None,
    resolved: bool = False,
    expire_lease: bool = False,
    close: bool = False,
) -> None:
    """Record the broker's answer (or the submission error) for an intended order.

    The row stays ``submitted`` even on an error: the broker may have received the order
    before the failure, so only reconciliation can tell. ``resolved`` closes the row as
    booked right away (administrator orders, which have no ledger to book into).
    ``expire_lease`` hands the row to reconciliation immediately — used when the broker
    explicitly rejected the order, so the next pass confirms there is nothing to book
    instead of keeping the owner's symbol blocked for the whole lease.
    """
    values: dict[str, Any] = {"state": JournalState.SUBMITTED.value, "error": error}
    if order is not None:
        values.update(
            broker_order_id=order.order_id,
            broker_status=order.status.value,
            filled_quantity=order.filled_quantity,
            filled_price=order.filled_price,
        )
    if resolved and error is None:
        # Administrator orders: nothing is booked into any ledger.
        values.update(state=JournalState.RESOLVED.value, booked_at=_now(), booked_quantity=0.0)
        if order is not None and order.status.value in FINAL_BROKER_STATUSES:
            values["settled_at"] = values["booked_at"]
    if expire_lease:
        values["lease_until"] = _now()
    if close:
        # Nothing exists to book (an explicit rejection of an order with no ledger).
        values["state"] = JournalState.RESOLVED.value
    with _independent() as db:
        db.execute(
            update(BrokerOrder)
            .where(BrokerOrder.client_order_id == client_order_id)
            .values(**values)
        )


def mark_booked(
    db: Session,
    client_order_id: str,
    *,
    booked_quantity: float,
    broker_status: str | None,
    filled_quantity: float | None = None,
    filled_price: float | None = None,
) -> None:
    """Mark an order booked in the caller's unit of work (alongside its ledger writes).

    Records ``booked_quantity`` — what the owner booked into its ledger — so it can be
    compared with the broker's final fill. When the broker's fill (``filled_quantity``)
    is given, the row also gets ``broker_status``, the fill and its price, and is
    settled at once if that status is final. Without the fill the row is left for the
    settle pass, so it is never settled with the answer it had at submission.

    Raises :class:`AlreadyBookedError` when the row was already booked or closed out —
    e.g. reconciliation got there first — so the caller does not book it twice.
    """
    now = _now()
    values: dict[str, Any] = {
        "booked_at": now,
        "booked_quantity": booked_quantity,
        "state": JournalState.RESOLVED.value,
    }
    if filled_quantity is not None:
        values.update(
            broker_status=broker_status,
            filled_quantity=filled_quantity,
            filled_price=filled_price,
        )
        if broker_status in FINAL_BROKER_STATUSES:
            values["settled_at"] = now
    result = db.execute(
        update(BrokerOrder)
        .where(BrokerOrder.client_order_id == client_order_id)
        .where(BrokerOrder.booked_at.is_(None))
        .where(BrokerOrder.state.in_(UNRESOLVED_STATES))
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 0:  # type: ignore[attr-defined]
        raise AlreadyBookedError(client_order_id)


def drift_tolerance(quantity: Any) -> Any:
    """How far booked and filled quantity may differ before it counts as fill drift."""
    return func.greatest(1e-6, 1e-4 * quantity)


def order_drift_expr() -> ColumnElement[bool]:
    """SQL condition: a settled ledger order whose booked quantity differs from its fill.

    Administrator orders have no ledger, and rows booked before booked quantities were
    recorded (``NULL``) are unknown — neither ever counts as drift.
    """
    return and_(
        BrokerOrder.owner_kind != OrderOwnerKind.ADMIN.value,
        BrokerOrder.settled_at.is_not(None),
        BrokerOrder.booked_quantity.is_not(None),
        func.abs(func.coalesce(BrokerOrder.filled_quantity, 0.0) - BrokerOrder.booked_quantity)
        > drift_tolerance(BrokerOrder.quantity),
    )


def has_drift(row: BrokerOrder) -> bool:
    """Python twin of :func:`order_drift_expr` for one loaded row."""
    if (
        row.owner_kind == OrderOwnerKind.ADMIN.value
        or row.settled_at is None
        or row.booked_quantity is None
    ):
        return False
    tolerance = max(1e-6, 1e-4 * row.quantity)
    return abs((row.filled_quantity or 0.0) - row.booked_quantity) > tolerance


def unresolved_tickers(
    db: Session, *, owner_kind: OrderOwnerKind, owner_id: uuid.UUID
) -> set[str]:
    """Symbol keys of the tickers the owner still has unbooked, unresolved orders for."""
    rows = db.execute(
        select(BrokerOrder.ticker)
        .where(BrokerOrder.owner_kind == owner_kind.value)
        .where(BrokerOrder.owner_id == owner_id)
        .where(BrokerOrder.booked_at.is_(None))
        .where(BrokerOrder.state.in_(UNRESOLVED_STATES))
    ).scalars()
    return {symbol_key(t) for t in rows}


def has_unresolved(
    db: Session, *, owner_kind: OrderOwnerKind, owner_id: uuid.UUID, ticker: str
) -> bool:
    """Whether the owner still has an unbooked, unresolved order for ``ticker``."""
    return symbol_key(ticker) in unresolved_tickers(
        db, owner_kind=owner_kind, owner_id=owner_id
    )


def list_unresolved(db: Session) -> list[BrokerOrder]:
    """Every unbooked, unresolved order, oldest first."""
    return list(
        db.execute(
            select(BrokerOrder)
            .where(BrokerOrder.booked_at.is_(None))
            .where(BrokerOrder.state.in_(UNRESOLVED_STATES))
            .order_by(BrokerOrder.created_at)
        ).scalars()
    )
