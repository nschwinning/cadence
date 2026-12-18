"""The signed-in user's own brokerage account. Mounted under ``/api/v1``.

``GET /account`` is a plain read that always answers 200 — a broker failure is reported
in the payload (``broker_available=false``). ``POST /account/flatten-orphans`` sells
recomputed orphan quantities and ``POST /account/restore-positions`` buys back
shortfalls/shorts; both accept a symbol (or none for all) but never a quantity.
``POST /account/reconcile-orders`` resolves unbooked journaled orders on demand and
``GET /account/orders`` lists every journaled order on the account.
``GET /account/discrepancies/{symbol}`` explains one orphan/shortfall/short, which the
trader can assign to an owner (``POST .../assignments``) or clear again. Reads
need the viewer role, actions the trader role (see ``auth.required_role``).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from cadence.accounts.service import CurrentAccount
from cadence.api.keys import get_broker, get_caller_read_broker
from cadence.api.schemas import (
    AccountFlattenOutcomeRead,
    AccountFlattenRequest,
    AccountFlattenResponse,
    AccountRead,
    AccountReconcileResponse,
    AssignmentCreate,
    AssignmentRead,
    AttributionRead,
    DiscrepancyRead,
    OrderEntryRead,
    OrderListResponse,
)
from cadence.broker.base import Broker, BrokerError
from cadence.broker_account import assignments, attribution, service
from cadence.broker_account.models import AssignmentOwnerKind
from cadence.database import get_db
from cadence.orders import tracking
from cadence.orders.models import OrderOwnerKind

router = APIRouter(prefix="/account", tags=["account"])

DbSession = Annotated[Session, Depends(get_db)]
#: The caller's own broker: strict for actions (409 without keys), degrading for reads.
BrokerDep = Annotated[Broker, Depends(get_broker)]
ReadBrokerDep = Annotated[Broker, Depends(get_caller_read_broker)]


def _broker_unavailable(exc: BrokerError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=str(exc) or "Brokerage is unavailable",
    )


@router.get("", response_model=AccountRead)
def get_account(db: DbSession, broker: ReadBrokerDep, account: CurrentAccount) -> AccountRead:
    """The caller's account: live figures, cash check, open orders, positions comparison.

    Compared with the caller's own sessions and bots. Without Alpaca keys the broker is
    reported unavailable ("missing Alpaca keys").
    """
    return AccountRead.model_validate(service.account_overview(db, broker, owner=account.user_id))


@router.post("/flatten-orphans", response_model=AccountFlattenResponse)
def flatten_orphans(
    payload: AccountFlattenRequest, db: DbSession, broker: BrokerDep, account: CurrentAccount
) -> AccountFlattenResponse:
    """Sell the orphan excess for one symbol, or for every orphan when none is given."""
    try:
        outcomes = service.flatten_orphans(
            db, broker, symbol=payload.symbol, account_user_id=account.user_id
        )
    except BrokerError as exc:
        raise _broker_unavailable(exc) from exc
    return AccountFlattenResponse(
        outcomes=[AccountFlattenOutcomeRead.model_validate(o) for o in outcomes]
    )


@router.post("/restore-positions", response_model=AccountFlattenResponse)
def restore_positions(
    payload: AccountFlattenRequest, db: DbSession, broker: BrokerDep, account: CurrentAccount
) -> AccountFlattenResponse:
    """Buy back shortfalls/shorts to Cadence's quantity for one symbol, or for all."""
    try:
        outcomes = service.restore_positions(
            db, broker, symbol=payload.symbol, account_user_id=account.user_id
        )
    except BrokerError as exc:
        raise _broker_unavailable(exc) from exc
    return AccountFlattenResponse(
        outcomes=[AccountFlattenOutcomeRead.model_validate(o) for o in outcomes]
    )


@router.post("/write-off-positions", response_model=AccountFlattenResponse)
def write_off_positions(
    payload: AccountFlattenRequest, db: DbSession, broker: BrokerDep, account: CurrentAccount
) -> AccountFlattenResponse:
    """Lower the caller's own crypto ledgers to the account's holding (fee residue only)."""
    try:
        outcomes = service.write_off_positions(
            db, broker, symbol=payload.symbol, owner=account.user_id
        )
    except BrokerError as exc:
        raise _broker_unavailable(exc) from exc
    return AccountFlattenResponse(
        outcomes=[AccountFlattenOutcomeRead.model_validate(o) for o in outcomes]
    )


@router.post("/reconcile-orders", response_model=AccountReconcileResponse)
def reconcile_orders(
    db: DbSession, broker: BrokerDep, account: CurrentAccount
) -> AccountReconcileResponse:
    """Resolve the unbooked journaled orders on the caller's account now."""
    return AccountReconcileResponse.model_validate(
        service.reconcile_now(db, broker, owner=account.user_id)
    )


@router.get("/orders", response_model=OrderListResponse)
def list_orders(
    db: DbSession,
    account: CurrentAccount,
    owner_kind: OrderOwnerKind | None = None,
    owner_id: uuid.UUID | None = None,
    symbol: str | None = None,
    state: tracking.DisplayState | None = None,
    drift: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrderListResponse:
    """One page of the journaled orders on the caller's account, newest first."""
    entries, total = tracking.list_account_orders(
        db,
        account_user_id=account.user_id,
        filters=tracking.OrderFilters(
            owner_kind=owner_kind,
            owner_id=owner_id,
            symbol=symbol,
            state=state,
            drift_only=drift,
        ),
        limit=limit,
        offset=offset,
    )
    return OrderListResponse(
        items=[OrderEntryRead.model_validate(e) for e in entries], total=total
    )


@router.get("/discrepancies/{symbol}", response_model=DiscrepancyRead)
def get_discrepancy(
    symbol: str, db: DbSession, broker: ReadBrokerDep, account: CurrentAccount
) -> DiscrepancyRead:
    """Why one symbol differs between the account and Cadence, plus its assignments.

    ``attribution`` is ``None`` when the symbol is matched. 503 when the account's
    positions cannot be read; failing order/activity lookups only mark the broker
    evidence unavailable.
    """
    try:
        row = assignments.current_row(db, broker, account.user_id, symbol)
    except BrokerError as exc:
        raise _broker_unavailable(exc) from exc
    mismatched = row if row is not None and row.status != "matched" else None
    explained = (
        attribution.attribute(db, broker, mismatched, account_user_id=account.user_id)
        if mismatched is not None
        else None
    )
    history = assignments.history(db, account.user_id, symbol, mismatched)
    open_view = next(
        (
            h
            for h in history
            if h.closed_at is None and mismatched is not None and h.kind == mismatched.status
        ),
        None,
    )
    return DiscrepancyRead(
        symbol=row.symbol if row is not None else symbol,
        attribution=AttributionRead.model_validate(explained) if explained else None,
        assignment=AssignmentRead.model_validate(open_view) if open_view else None,
        history=[AssignmentRead.model_validate(h) for h in history],
    )


@router.post(
    "/discrepancies/{symbol}/assignments",
    response_model=AssignmentRead,
    status_code=status.HTTP_201_CREATED,
)
def assign_discrepancy(
    symbol: str,
    payload: AssignmentCreate,
    db: DbSession,
    broker: BrokerDep,
    account: CurrentAccount,
) -> AssignmentRead:
    """Assign the symbol's current discrepancy to an own portfolio/bot or outside Cadence."""
    try:
        view = assignments.create_assignment(
            db,
            broker,
            account_user_id=account.user_id,
            created_by=account.user_id,
            symbol=symbol,
            owner_kind=AssignmentOwnerKind(payload.owner_kind),
            owner_id=payload.owner_id,
            note=payload.note,
        )
    except BrokerError as exc:
        raise _broker_unavailable(exc) from exc
    except assignments.NotADiscrepancyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{symbol} has no orphan, shortfall or short to assign",
        ) from exc
    except assignments.UnknownOwnerError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Owner not found") from exc
    return AssignmentRead.model_validate(view)


@router.delete(
    "/discrepancies/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT
)
def clear_assignment(assignment_id: uuid.UUID, db: DbSession, account: CurrentAccount) -> None:
    """Clear an open assignment on the caller's account."""
    try:
        assignments.clear_assignment(db, account.user_id, assignment_id)
    except assignments.AssignmentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found"
        ) from exc
