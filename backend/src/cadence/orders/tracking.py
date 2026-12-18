"""Read-only order lists over the journal: per portfolio/bot and per brokerage account."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy import ColumnElement, Select, and_, func, not_, select
from sqlalchemy.orm import Session

from cadence.broker.symbols import symbol_key
from cadence.orders.journal import has_drift, order_drift_expr
from cadence.orders.models import UNRESOLVED_STATES, BrokerOrder, OrderOwnerKind

#: Owner label of the administrator/account-correction orders (Flatten, Restore).
ACCOUNT_CORRECTION_LABEL = "Account correction"


class DisplayState(StrEnum):
    """The journal state as shown to users."""

    PENDING = "pending"
    BOOKED = "booked"
    CLOSED_OUT = "closed_out"


@dataclass(frozen=True)
class OrderFilters:
    """Account-log filters; ``None`` means unfiltered."""

    owner_kind: OrderOwnerKind | None = None
    owner_id: uuid.UUID | None = None
    symbol: str | None = None
    state: DisplayState | None = None
    drift_only: bool = False


@dataclass(frozen=True)
class OrderEntry:
    """One journaled order as listed to its owner."""

    client_order_id: str
    created_at: datetime
    ticker: str
    side: str
    purpose: str
    quantity: float
    filled_quantity: float | None
    booked_quantity: float | None
    filled_price: float | None
    broker_status: str | None
    state: DisplayState
    drift: bool
    owner_kind: str
    owner_id: uuid.UUID | None
    owner_label: str


def display_state(row: BrokerOrder) -> DisplayState:
    if row.booked_at is not None:
        return DisplayState.BOOKED
    if row.state in UNRESOLVED_STATES:
        return DisplayState.PENDING
    return DisplayState.CLOSED_OUT


def _state_expr(state: DisplayState) -> ColumnElement[bool]:
    unresolved = BrokerOrder.state.in_(UNRESOLVED_STATES)
    if state is DisplayState.BOOKED:
        return BrokerOrder.booked_at.is_not(None)
    if state is DisplayState.PENDING:
        return and_(BrokerOrder.booked_at.is_(None), unresolved)
    return and_(BrokerOrder.booked_at.is_(None), not_(unresolved))


def symbol_key_expr() -> ColumnElement[str]:
    """SQL twin of :func:`symbol_key` over the journaled ticker."""
    expr: ColumnElement[str] = func.upper(BrokerOrder.ticker)
    for ch in "-/. ":
        expr = func.replace(expr, ch, "")
    return expr


def owner_labels(db: Session, rows: Iterable[BrokerOrder]) -> dict[uuid.UUID, str]:
    """Display names of the bots and AI portfolios owning ``rows``, in two queries."""
    rows = list(rows)
    return labels_for(
        db,
        bot_ids={r.owner_id for r in rows if r.owner_kind == OrderOwnerKind.BOT.value and r.owner_id},
        ai_ids={
            r.owner_id
            for r in rows
            if r.owner_kind == OrderOwnerKind.AI_SESSION.value and r.owner_id
        },
    )


def labels_for(
    db: Session, *, bot_ids: set[uuid.UUID], ai_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Display names of the given bots and AI portfolios, in at most two queries."""
    from cadence.paper_trading.models import PaperTradingSession
    from cadence.strategy_bots.models import BotSession
    from cadence.strategy_bots.service import bot_display_name

    labels: dict[uuid.UUID, str] = {}
    if bot_ids:
        for bot in db.execute(select(BotSession).where(BotSession.id.in_(bot_ids))).scalars():
            labels[bot.id] = bot_display_name(bot)
    if ai_ids:
        for ai in db.execute(
            select(PaperTradingSession).where(PaperTradingSession.id.in_(ai_ids))
        ).scalars():
            labels[ai.id] = ai.portfolio_name or ai.strategy_key
    return labels


def owner_label(row: BrokerOrder, labels: dict[uuid.UUID, str]) -> str:
    if row.owner_kind == OrderOwnerKind.ADMIN.value or row.owner_id is None:
        return ACCOUNT_CORRECTION_LABEL
    return labels.get(row.owner_id, str(row.owner_id))


def _page(
    db: Session, stmt: Select[tuple[BrokerOrder]], limit: int, offset: int
) -> tuple[list[OrderEntry], int]:
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = list(
        db.execute(
            stmt.order_by(BrokerOrder.created_at.desc(), BrokerOrder.id.desc())
            .limit(limit)
            .offset(offset)
        ).scalars()
    )
    labels = owner_labels(db, rows)
    return [
        OrderEntry(
            client_order_id=row.client_order_id,
            created_at=row.created_at,
            ticker=row.ticker,
            side=row.side,
            purpose=row.purpose,
            quantity=row.quantity,
            filled_quantity=row.filled_quantity,
            booked_quantity=row.booked_quantity,
            filled_price=row.filled_price,
            broker_status=row.broker_status,
            state=display_state(row),
            drift=has_drift(row),
            owner_kind=row.owner_kind,
            owner_id=row.owner_id,
            owner_label=owner_label(row, labels),
        )
        for row in rows
    ], total


def list_owner_orders(
    db: Session,
    *,
    owner_kind: OrderOwnerKind,
    owner_id: uuid.UUID,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[OrderEntry], int]:
    """One page of a bot's or AI portfolio's orders, newest first, plus the total."""
    stmt = (
        select(BrokerOrder)
        .where(BrokerOrder.owner_kind == owner_kind.value)
        .where(BrokerOrder.owner_id == owner_id)
    )
    return _page(db, stmt, limit, offset)


def list_account_orders(
    db: Session,
    *,
    account_user_id: uuid.UUID,
    filters: OrderFilters | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[OrderEntry], int]:
    """One page of the orders on one user's brokerage account, newest first, plus the total."""
    filters = filters or OrderFilters()
    stmt = select(BrokerOrder).where(BrokerOrder.account_user_id == account_user_id)
    if filters.owner_kind is not None:
        stmt = stmt.where(BrokerOrder.owner_kind == filters.owner_kind.value)
    if filters.owner_id is not None:
        stmt = stmt.where(BrokerOrder.owner_id == filters.owner_id)
    if filters.symbol:
        stmt = stmt.where(symbol_key_expr() == symbol_key(filters.symbol))
    if filters.state is not None:
        stmt = stmt.where(_state_expr(filters.state))
    if filters.drift_only:
        stmt = stmt.where(order_drift_expr())
    return _page(db, stmt, limit, offset)
