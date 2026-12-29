"""Resolve journaled orders their owner never booked.

A row is a candidate once it is unbooked, still ``intent``/``submitted``, and its owner's
lease has expired (so an owner still working on it is never raced). Each candidate is
looked up at the broker by its client order id and then:

- **not found** → ``not_submitted``: the broker never received it, nothing to book;
- **terminal with a fill** → the filled quantity is booked into the owning bot or AI
  portfolio exactly once (the journal's booked mark commits with the ledger writes);
- **terminal without a fill** (rejected / cancelled / expired) → resolved, nothing booked;
- **still working** → left for a later pass.

Every row is processed and committed on its own, so one failure never blocks the rest.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from cadence.broker.base import Broker, BrokerError
from cadence.broker.models import AssetClass, Order, OrderSide
from cadence.orders import journal
from cadence.orders.models import (
    NOT_FOUND_STATUS,
    UNRESOLVED_STATES,
    BrokerOrder,
    JournalState,
    OrderOwnerKind,
)

_logger = logging.getLogger(__name__)

#: Signal type stamped on AI-portfolio trades booked by reconciliation.
RECONCILED_SIGNAL_SUFFIX = "_reconciled"


@dataclass(frozen=True)
class ReconcileResult:
    """How many journal rows a pass booked, closed out without booking, or left open."""

    booked: int = 0
    closed: int = 0
    remaining: int = 0


def reconcile_orders(
    db: Session,
    broker: Broker,
    *,
    owner_kind: OrderOwnerKind | None = None,
    owner_id: uuid.UUID | None = None,
    account_user_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> ReconcileResult:
    """Resolve every unbooked journal row whose lease has expired.

    Optionally only one owner's (``owner_kind`` / ``owner_id``) or one brokerage
    account's (``account_user_id``) rows. ``broker`` must be the broker of the
    account the rows were placed on, so a pass over several accounts runs once per
    account with that account's broker.
    """
    now = now or datetime.now(UTC)
    stmt = (
        select(BrokerOrder.id)
        .where(BrokerOrder.booked_at.is_(None))
        .where(BrokerOrder.state.in_(UNRESOLVED_STATES))
        .where(BrokerOrder.lease_until < now)
        .order_by(BrokerOrder.created_at)
    )
    if owner_kind is not None:
        stmt = stmt.where(BrokerOrder.owner_kind == owner_kind.value)
    if owner_id is not None:
        stmt = stmt.where(BrokerOrder.owner_id == owner_id)
    if account_user_id is not None:
        stmt = stmt.where(BrokerOrder.account_user_id == account_user_id)
    ids = list(db.execute(stmt).scalars())

    booked = closed = remaining = 0
    for row_id in ids:
        try:
            outcome = _resolve_one(db, broker, row_id)
            db.commit()
        except Exception:
            db.rollback()
            _logger.warning("reconcile: journal row %s failed", row_id, exc_info=True)
            outcome = "remaining"
        if outcome == "booked":
            booked += 1
        elif outcome == "closed":
            closed += 1
        elif outcome == "remaining":
            remaining += 1
    settle_booked(
        db, broker, owner_kind=owner_kind, owner_id=owner_id, account_user_id=account_user_id
    )
    return ReconcileResult(booked=booked, closed=closed, remaining=remaining)


#: How many booked-but-unsettled rows one pass looks up at the broker.
SETTLE_BATCH = 50


def settle_booked(
    db: Session,
    broker: Broker,
    *,
    owner_kind: OrderOwnerKind | None = None,
    owner_id: uuid.UUID | None = None,
    account_user_id: uuid.UUID | None = None,
    limit: int = SETTLE_BATCH,
) -> int:
    """Record the final fill of orders booked before the broker finished them.

    Looks up to ``limit`` booked, unsettled rows (oldest first, same scope options as
    :func:`reconcile_orders`) at the broker. A row whose order is final gets the final
    status, fill and settlement time; one the broker no longer knows is settled as
    ``not_found`` with its last known fill. Ledgers are never touched — a difference
    between booked and filled quantity is only recorded (fill drift). Each row commits
    on its own; a failed lookup is logged and retried on a later pass. Returns how many
    rows were settled.
    """
    stmt = (
        select(BrokerOrder.id)
        .where(BrokerOrder.booked_at.is_not(None))
        .where(BrokerOrder.settled_at.is_(None))
        .order_by(BrokerOrder.created_at)
        .limit(limit)
    )
    if owner_kind is not None:
        stmt = stmt.where(BrokerOrder.owner_kind == owner_kind.value)
    if owner_id is not None:
        stmt = stmt.where(BrokerOrder.owner_id == owner_id)
    if account_user_id is not None:
        stmt = stmt.where(BrokerOrder.account_user_id == account_user_id)
    settled = 0
    for row_id in list(db.execute(stmt).scalars()):
        try:
            if _settle_one(db, broker, row_id):
                settled += 1
            db.commit()
        except Exception:
            db.rollback()
            _logger.warning("settle: journal row %s failed", row_id, exc_info=True)
    return settled


def _settle_one(db: Session, broker: Broker, row_id: uuid.UUID) -> bool:
    row = db.execute(
        select(BrokerOrder)
        .where(BrokerOrder.id == row_id)
        .where(BrokerOrder.settled_at.is_(None))
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if row is None:
        return False
    try:
        order = broker.get_order_by_client_id(row.client_order_id)
    except BrokerError as exc:
        _logger.warning(
            "settle: could not look up %s (status=%s): %s",
            row.client_order_id,
            exc.status_code,
            exc,
        )
        return False
    now = datetime.now(UTC)
    if order is None:
        row.broker_status = NOT_FOUND_STATUS
        row.settled_at = now
        return True
    row.broker_order_id = row.broker_order_id or order.order_id
    row.broker_status = order.status.value
    row.filled_quantity = order.filled_quantity
    row.filled_price = order.filled_price
    if not order.is_complete:
        return False
    row.settled_at = now
    if journal.has_drift(row):
        _logger.warning(
            "settle: %s %s %s booked %s but filled %s (%s %s)",
            row.side,
            row.quantity,
            row.ticker,
            row.booked_quantity,
            row.filled_quantity,
            row.owner_kind,
            row.owner_id,
        )
    return True


def _resolve_one(db: Session, broker: Broker, row_id: uuid.UUID) -> str:
    """Resolve one row in the caller's unit of work; return its outcome."""
    row = db.execute(
        select(BrokerOrder)
        .where(BrokerOrder.id == row_id)
        .where(BrokerOrder.booked_at.is_(None))
        .where(BrokerOrder.state.in_(UNRESOLVED_STATES))
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if row is None:  # resolved meanwhile, or another pass holds it
        return "skipped"

    try:
        order = broker.get_order_by_client_id(row.client_order_id)
    except BrokerError as exc:
        _logger.warning(
            "reconcile: could not look up %s (status=%s): %s",
            row.client_order_id,
            exc.status_code,
            exc,
        )
        return "remaining"

    if order is None:
        _set_state(db, row, JournalState.NOT_SUBMITTED)
        _logger.info("reconcile: %s never reached the broker", row.client_order_id)
        return "closed"

    row.broker_order_id = order.order_id
    row.broker_status = order.status.value
    row.filled_quantity = order.filled_quantity
    row.filled_price = order.filled_price
    if not order.is_complete:
        row.state = JournalState.SUBMITTED.value
        return "remaining"

    if order.filled_quantity <= 0 or order.filled_price is None:
        _set_state(db, row, JournalState.RESOLVED)
        return "closed"

    _book(db, row, order)
    _logger.info(
        "reconcile: booked %s %s %s for %s %s",
        row.side,
        order.filled_quantity,
        row.ticker,
        row.owner_kind,
        row.owner_id,
    )
    return "booked"


def _set_state(db: Session, row: BrokerOrder, state: JournalState) -> None:
    db.execute(
        update(BrokerOrder)
        .where(BrokerOrder.id == row.id)
        .values(state=state.value)
        .execution_options(synchronize_session=False)
    )
    row.state = state.value


def _book(db: Session, row: BrokerOrder, order: Order) -> None:
    """Book a terminal fill into the row's owner and mark the row booked."""
    kind = OrderOwnerKind(row.owner_kind)
    if kind is OrderOwnerKind.ADMIN or row.owner_id is None:
        _mark_booked(db, row, order, 0.0)
        return
    if kind is OrderOwnerKind.BOT:
        _book_bot(db, row, order)
    else:
        _book_ai_session(db, row, order)


def _mark_booked(db: Session, row: BrokerOrder, order: Order, booked_quantity: float) -> None:
    journal.mark_booked(
        db,
        row.client_order_id,
        booked_quantity=booked_quantity,
        broker_status=order.status.value,
        filled_quantity=order.filled_quantity,
        filled_price=order.filled_price,
    )


def _book_bot(db: Session, row: BrokerOrder, order: Order) -> None:
    from cadence.strategy_bots.engine import book_entry_fill, book_exit_fill
    from cadence.strategy_bots.models import BotSession

    bot = db.get(BotSession, row.owner_id)
    if bot is None:
        _logger.warning("reconcile: bot %s no longer exists; not booking", row.owner_id)
        _mark_booked(db, row, order, 0.0)
        return
    _mark_booked(db, row, order, order.filled_quantity)
    quantity = order.filled_quantity
    price = order.filled_price or 0.0
    reason = f"{row.purpose}{RECONCILED_SIGNAL_SUFFIX}"
    if row.side == OrderSide.BUY.value:
        book_entry_fill(
            db,
            bot,
            # Not the id from the order's context: that asset may be deleted by now.
            asset_id=next((s.asset_id for s in bot.symbols if s.ticker == row.ticker), None),
            ticker=row.ticker,
            symbol=row.broker_symbol,
            quantity=quantity,
            price=price,
            order=order,
            now=order.filled_at or datetime.now(UTC),
            reason=reason,
        )
    else:
        book_exit_fill(
            db,
            bot,
            ticker=row.ticker,
            symbol=row.broker_symbol,
            quantity=quantity,
            price=price,
            order=order,
            reason=reason,
        )


def _book_ai_session(db: Session, row: BrokerOrder, order: Order) -> None:
    from cadence.paper_trading import service as paper_service
    from cadence.paper_trading.models import PaperTradingSession

    if db.get(PaperTradingSession, row.owner_id) is None:
        _logger.warning("reconcile: session %s no longer exists; not booking", row.owner_id)
        _mark_booked(db, row, order, 0.0)
        return
    event_id = row.context.get("event_id")
    paper_service.book_fill(
        db,
        session_id=row.owner_id,  # type: ignore[arg-type]
        ticker=row.ticker,
        side=OrderSide(row.side),
        quantity=order.filled_quantity,
        price=order.filled_price or 0.0,
        filled_price=order.filled_price,
        signal_type=f"{row.purpose}{RECONCILED_SIGNAL_SUFFIX}",
        asset_class=AssetClass(row.asset_class),
        order_id=order.order_id,
        order_status=order.status,
        filled_quantity=order.filled_quantity,
        ai_portfolio_event_id=uuid.UUID(event_id) if event_id else None,
        client_order_id=row.client_order_id,
        now=order.filled_at,
    )
