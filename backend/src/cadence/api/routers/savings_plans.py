"""Savings-plan routes: per-session plan management and the cron booking trigger."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from cadence.api.cron_auth import require_valid_cron_token
from cadence.api.keys import KeyResolverDep
from cadence.api.ownership import ActSession, ReadSession
from cadence.api.schemas import (
    SavingsPlanBookResponse,
    SavingsPlanInput,
    SavingsPlanPaymentRead,
    SavingsPlanRead,
    SavingsPlanUpdate,
    SkippedOwnerRead,
)
from cadence.credentials.jobs import OwnerJobs
from cadence.database import get_db
from cadence.paper_trading.errors import SessionNotFoundError
from cadence.savings_plans import service
from cadence.savings_plans.constants import DEFAULT_PAYMENT_LIMIT, MAX_PAYMENT_LIMIT
from cadence.savings_plans.errors import (
    InvalidSavingsPlanError,
    SavingsPlanError,
    SavingsPlanExistsError,
    SavingsPlanNotAllowedError,
    SavingsPlanNotFoundError,
)
from cadence.savings_plans.schedule import today_et

router = APIRouter(prefix="/savings-plans", tags=["savings-plans"])
session_router = APIRouter(prefix="/paper-trading", tags=["paper-trading"])

DbSession = Annotated[Session, Depends(get_db)]

_PLAN_PATH = "/sessions/{session_id}/savings-plan"


def _http_error(exc: SessionNotFoundError | SavingsPlanError) -> HTTPException:
    if isinstance(exc, SessionNotFoundError | SavingsPlanNotFoundError):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(exc, SavingsPlanExistsError | SavingsPlanNotAllowedError):
        code = status.HTTP_409_CONFLICT
    elif isinstance(exc, InvalidSavingsPlanError):
        code = status.HTTP_422_UNPROCESSABLE_ENTITY
    else:  # pragma: no cover - every domain error is mapped above
        code = status.HTTP_400_BAD_REQUEST
    return HTTPException(status_code=code, detail=str(exc))


@session_router.get(_PLAN_PATH, response_model=SavingsPlanRead, dependencies=[ReadSession])
def get_savings_plan(session_id: uuid.UUID, db: DbSession) -> SavingsPlanRead:
    """The session's savings plan; 404 when the session or its plan does not exist."""
    try:
        plan = service.get_plan(db, session_id)
    except (SessionNotFoundError, SavingsPlanError) as exc:
        raise _http_error(exc) from exc
    return SavingsPlanRead.model_validate(plan)


@session_router.post(
    _PLAN_PATH,
    response_model=SavingsPlanRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[ActSession],
)
def create_savings_plan(
    session_id: uuid.UUID, payload: SavingsPlanInput, db: DbSession
) -> SavingsPlanRead:
    """Give an AI portfolio a savings plan; 409 if it has one or is stopped/archived."""
    try:
        plan = service.create_plan(db, session_id=session_id, terms=payload.to_terms())
    except (SessionNotFoundError, SavingsPlanError) as exc:
        raise _http_error(exc) from exc
    return SavingsPlanRead.model_validate(plan)


@session_router.put(_PLAN_PATH, response_model=SavingsPlanRead, dependencies=[ActSession])
def update_savings_plan(
    session_id: uuid.UUID, payload: SavingsPlanUpdate, db: DbSession
) -> SavingsPlanRead:
    """Replace the plan's amount, schedule and active flag."""
    try:
        plan = service.update_plan(
            db, session_id=session_id, terms=payload.to_terms(), active=payload.active
        )
    except (SessionNotFoundError, SavingsPlanError) as exc:
        raise _http_error(exc) from exc
    return SavingsPlanRead.model_validate(plan)


@session_router.delete(
    _PLAN_PATH, status_code=status.HTTP_204_NO_CONTENT, dependencies=[ActSession]
)
def delete_savings_plan(session_id: uuid.UUID, db: DbSession) -> Response:
    """Remove the plan; booked contributions and the payment history stay."""
    try:
        service.delete_plan(db, session_id=session_id)
    except (SessionNotFoundError, SavingsPlanError) as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@session_router.get(
    f"{_PLAN_PATH}/payments",
    response_model=list[SavingsPlanPaymentRead],
    dependencies=[ReadSession],
)
def list_savings_plan_payments(
    session_id: uuid.UUID,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAYMENT_LIMIT)] = DEFAULT_PAYMENT_LIMIT,
) -> list[SavingsPlanPaymentRead]:
    """The session's savings-plan payments, newest first."""
    try:
        payments = service.list_payments(db, session_id=session_id, limit=limit)
    except SessionNotFoundError as exc:
        raise _http_error(exc) from exc
    return [SavingsPlanPaymentRead.model_validate(p) for p in payments]


@router.post("/book-due", response_model=SavingsPlanBookResponse)
def book_due_savings_plans(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    resolver: KeyResolverDep,
) -> SavingsPlanBookResponse:
    """Book or skip every owner's due savings-plan payments (cron-triggered)."""
    today = today_et()
    jobs = OwnerJobs(resolver)
    booked = skipped = 0
    for owner in service.due_plan_owners(db, today):
        clients = jobs.clients(owner)
        if clients is None:
            continue
        result = service.book_due_payments(
            db, broker=clients.broker, notifier=clients.notifier, owner=owner, today=today
        )
        if result is None:
            jobs.skip(owner, "broker account unavailable; payments deferred")
            continue
        booked += result.booked
        skipped += result.skipped
    return SavingsPlanBookResponse(
        payments_booked=booked,
        payments_skipped=skipped,
        skipped_owners=[SkippedOwnerRead.model_validate(e) for e in jobs.skipped],
    )
