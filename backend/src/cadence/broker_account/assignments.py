"""Manual assignments of orphans, shortfalls and shorts to an owner: audit records only.

An assignment never changes a ledger, journal record or position and never sends an
order. One assignment per symbol and discrepancy kind is open at a time; it closes when
cleared, superseded, fixed (Flatten/Restore/Write off) or resolved (no longer that kind).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.accounts.models import User
from cadence.broker.base import Broker
from cadence.broker.symbols import symbol_key
from cadence.broker_account import service
from cadence.broker_account.models import (
    AssignmentCloseReason,
    AssignmentOwnerKind,
    DiscrepancyAssignment,
)
from cadence.orders import tracking

NOTE_MAX_LENGTH = 500
OUTSIDE_CADENCE_LABEL = "Outside Cadence"


class NotADiscrepancyError(Exception):
    """The symbol is currently matched (or unknown), so there is nothing to assign."""


class UnknownOwnerError(Exception):
    """The owner is not one of the caller's own portfolios or bots."""


class AssignmentNotFoundError(Exception):
    """No open assignment with that id on the caller's account."""


@dataclass(frozen=True)
class AssignmentView:
    id: uuid.UUID
    symbol: str
    kind: str
    quantity: float
    owner_kind: str
    owner_id: uuid.UUID | None
    owner_label: str
    note: str | None
    created_by: str
    created_at: datetime
    closed_at: datetime | None
    closed_reason: str | None
    #: The current discrepancy differs from the assigned quantity.
    changed: bool = False


def _now() -> datetime:
    return datetime.now(UTC)


def _discrepancy(row: service.PositionRow) -> float:
    return abs(row.broker_quantity - row.cadence_quantity)


def _changed(assigned: float, current: float | None) -> bool:
    if current is None:
        return False
    return abs(assigned - current) > max(service.QUANTITY_EPSILON, 1e-4 * assigned)


def _views(
    db: Session,
    rows: list[DiscrepancyAssignment],
    current: dict[tuple[str, str], float] | None = None,
) -> list[AssignmentView]:
    labels = tracking.labels_for(
        db,
        bot_ids={r.owner_id for r in rows if r.owner_kind == AssignmentOwnerKind.BOT and r.owner_id},
        ai_ids={
            r.owner_id
            for r in rows
            if r.owner_kind == AssignmentOwnerKind.AI_SESSION and r.owner_id
        },
    )
    creators = {r.created_by for r in rows}
    names = (
        {
            user_id: username
            for user_id, username in db.execute(
                select(User.id, User.username).where(User.id.in_(creators))
            ).tuples()
        }
        if creators
        else {}
    )
    current = current or {}
    return [
        AssignmentView(
            id=r.id,
            symbol=r.symbol,
            kind=r.kind,
            quantity=r.quantity,
            owner_kind=r.owner_kind,
            owner_id=r.owner_id,
            owner_label=(
                OUTSIDE_CADENCE_LABEL
                if r.owner_id is None
                else labels.get(r.owner_id, str(r.owner_id))
            ),
            note=r.note,
            created_by=names.get(r.created_by) or str(r.created_by),
            created_at=r.created_at,
            closed_at=r.closed_at,
            closed_reason=r.closed_reason,
            changed=r.closed_at is None
            and _changed(r.quantity, current.get((r.symbol_key, r.kind))),
        )
        for r in rows
    ]


def _open(db: Session, account_user_id: uuid.UUID) -> list[DiscrepancyAssignment]:
    return list(
        db.execute(
            select(DiscrepancyAssignment)
            .where(DiscrepancyAssignment.account_user_id == account_user_id)
            .where(DiscrepancyAssignment.closed_at.is_(None))
        ).scalars()
    )


def _close(rows: Iterable[DiscrepancyAssignment], reason: AssignmentCloseReason) -> None:
    now = _now()
    for row in rows:
        row.closed_at = now
        row.closed_reason = reason.value


# Overview ----------------------------------------------------------------------------
def sync_open(
    db: Session, account_user_id: uuid.UUID, positions: list[service.PositionRow]
) -> dict[str, AssignmentView]:
    """Close assignments whose symbol is now matched or another kind; view the rest by key.

    Only called with a readable broker, so "missing from the comparison" means matched.
    """
    current: dict[tuple[str, str], float] = {
        (symbol_key(p.symbol), p.status): _discrepancy(p)
        for p in positions
        if p.status != "matched"
    }
    still_open: list[DiscrepancyAssignment] = []
    resolved: list[DiscrepancyAssignment] = []
    for row in _open(db, account_user_id):
        (still_open if (row.symbol_key, row.kind) in current else resolved).append(row)
    if resolved:
        _close(resolved, AssignmentCloseReason.RESOLVED)
        db.flush()
    views = _views(db, still_open, current)
    return {row.symbol_key: view for row, view in zip(still_open, views, strict=True)}


# Create / clear / history ------------------------------------------------------------
def _validate_owner(
    db: Session,
    account_user_id: uuid.UUID,
    owner_kind: AssignmentOwnerKind,
    owner_id: uuid.UUID | None,
) -> uuid.UUID | None:
    if owner_kind is AssignmentOwnerKind.EXTERNAL:
        return None
    if owner_id is None:
        raise UnknownOwnerError("an owner id is required")
    owned = (
        service._owned_sessions(account_user_id)
        if owner_kind is AssignmentOwnerKind.AI_SESSION
        else service._owned_bots(account_user_id)
    )
    if owner_id not in set(db.execute(owned).scalars()):
        raise UnknownOwnerError(str(owner_id))
    return owner_id


def current_row(
    db: Session, broker: Broker, account_user_id: uuid.UUID, symbol: str
) -> service.PositionRow | None:
    """The symbol's live comparison row. Raises ``BrokerError`` when the broker is down."""
    rows = service.compare_positions(
        broker.get_positions(),
        service._cadence_quantities(db, account_user_id),
        broker.get_open_orders(),
        service.unbooked_symbols(db, account_user_id),
    )
    wanted = symbol_key(symbol)
    return next((r for r in rows if symbol_key(r.symbol) == wanted), None)


def create_assignment(
    db: Session,
    broker: Broker,
    *,
    account_user_id: uuid.UUID,
    created_by: uuid.UUID,
    symbol: str,
    owner_kind: AssignmentOwnerKind,
    owner_id: uuid.UUID | None,
    note: str | None,
) -> AssignmentView:
    """Assign the symbol's current discrepancy, superseding the open assignment of its kind.

    The discrepancy is recomputed from live data. Raises :class:`NotADiscrepancyError`
    when the symbol is matched, :class:`UnknownOwnerError` for a foreign or unknown
    owner and ``ValueError`` for an over-long note.
    """
    if note is not None and len(note) > NOTE_MAX_LENGTH:
        raise ValueError(f"note longer than {NOTE_MAX_LENGTH} characters")
    owner = _validate_owner(db, account_user_id, owner_kind, owner_id)
    row = current_row(db, broker, account_user_id, symbol)
    if row is None or row.status == "matched":
        raise NotADiscrepancyError(symbol)
    key = symbol_key(row.symbol)
    previous = [
        a for a in _open(db, account_user_id) if a.symbol_key == key and a.kind == row.status
    ]
    if previous:
        _close(previous, AssignmentCloseReason.SUPERSEDED)
        db.flush()
    assignment = DiscrepancyAssignment(
        account_user_id=account_user_id,
        symbol_key=key,
        symbol=row.symbol,
        kind=row.status,
        quantity=_discrepancy(row),
        owner_kind=owner_kind.value,
        owner_id=owner,
        note=(note.strip() or None) if note else None,
        created_by=created_by,
        created_at=_now(),
    )
    db.add(assignment)
    db.commit()
    db.refresh(assignment)
    [view] = _views(db, [assignment])
    return view


def clear_assignment(db: Session, account_user_id: uuid.UUID, assignment_id: uuid.UUID) -> None:
    """Close an open assignment on the caller's account. Raises :class:`AssignmentNotFoundError`."""
    row = db.get(DiscrepancyAssignment, assignment_id)
    if row is None or row.account_user_id != account_user_id or row.closed_at is not None:
        raise AssignmentNotFoundError(str(assignment_id))
    _close([row], AssignmentCloseReason.CLEARED)
    db.commit()


def history(
    db: Session,
    account_user_id: uuid.UUID,
    symbol: str,
    current: service.PositionRow | None = None,
) -> list[AssignmentView]:
    """Every assignment of the symbol on the caller's account, newest first."""
    key = symbol_key(symbol)
    rows = list(
        db.execute(
            select(DiscrepancyAssignment)
            .where(DiscrepancyAssignment.account_user_id == account_user_id)
            .where(DiscrepancyAssignment.symbol_key == key)
            .order_by(DiscrepancyAssignment.created_at.desc(), DiscrepancyAssignment.id.desc())
        ).scalars()
    )
    now: dict[tuple[str, str], float] | None = (
        {(key, current.status): _discrepancy(current)}
        if current is not None and current.status != "matched"
        else None
    )
    return _views(db, rows, now)


def close_fixed(db: Session, account_user_id: uuid.UUID, symbols: Iterable[str]) -> None:
    """Close the open assignments of every symbol a Flatten/Restore/Write off acted on."""
    keys = {symbol_key(s) for s in symbols}
    if not keys:
        return
    _close(
        [a for a in _open(db, account_user_id) if a.symbol_key in keys],
        AssignmentCloseReason.FIXED,
    )
    db.flush()
