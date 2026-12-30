"""Watchlist resource router: the target size and the weekly update. Under ``/api/v1``."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from cadence.accounts.service import CurrentAccount
from cadence.ai_portfolio.background import AIPortfolioJobRunner
from cadence.api.cron_auth import require_valid_cron_token
from cadence.api.keys import KeyResolverDep
from cadence.api.routers.ai_portfolio import get_ai_job_runner
from cadence.api.routers.recommendations import Agent, Fundamentals, Provider
from cadence.api.schemas import (
    WatchlistJobRead,
    WatchlistStateRead,
    WatchlistTargetUpdate,
    WatchlistUpdateListResponse,
    WatchlistUpdateRead,
)
from cadence.database import get_db
from cadence.platform_settings import service as platform_settings
from cadence.watchlist import job, service
from cadence.watchlist.constants import UpdateStatus

router = APIRouter(prefix="/watchlist", tags=["watchlist"])

DbSession = Annotated[Session, Depends(get_db)]


@router.get("/update", response_model=WatchlistStateRead)
def get_watchlist_update(db: DbSession) -> WatchlistStateRead:
    """The target size, the current size and the last automatic update."""
    return WatchlistStateRead.model_validate(service.get_state(db))


@router.get("/updates", response_model=WatchlistUpdateListResponse)
def list_watchlist_updates(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WatchlistUpdateListResponse:
    """All automatic updates, newest first."""
    updates, total = service.list_updates(db, limit=limit, offset=offset)
    return WatchlistUpdateListResponse(
        items=[WatchlistUpdateRead.model_validate(update) for update in updates], total=total
    )


@router.get("/updates/{update_id}", response_model=WatchlistUpdateRead)
def get_single_watchlist_update(
    update_id: int, db: DbSession
) -> WatchlistUpdateRead:
    """One automatic update with the stocks it added and removed."""
    update = service.get_update(db, update_id)
    if update is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Watchlist update {update_id} not found",
        )
    return WatchlistUpdateRead.model_validate(update)


@router.put("/target", response_model=WatchlistStateRead)
def set_watchlist_target(
    payload: WatchlistTargetUpdate, db: DbSession, account: CurrentAccount
) -> WatchlistStateRead:
    """Set the target size in percent of the S&P 500 universe, or turn updates off (admin only)."""
    platform_settings.set_watchlist_target(db, payload.percent, updated_by=account.user_id)
    return WatchlistStateRead.model_validate(service.get_state(db))


@router.post("/update-due", response_model=WatchlistJobRead)
def run_due_watchlist_update(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    resolver: KeyResolverDep,
    job_runner: Annotated[AIPortfolioJobRunner, Depends(get_ai_job_runner)],
    agent: Agent,
    provider: Provider,
    fundamentals: Fundamentals,
) -> WatchlistJobRead:
    """Update the watchlist if this week's update is due, then sell and delete removed stocks.

    Guarded by the ``X-Cron-Token`` header. A failed update answers 502 after the sales, so
    that the scheduler reports the job as failed.
    """
    result = job.run_job(
        db,
        now=datetime.now(UTC),
        resolver=resolver,
        job_runner=job_runner,
        agent=agent,
        market_data=provider,
        fundamentals=fundamentals,
    )
    if result.update is not None and result.update.status == UpdateStatus.FAILED.value:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Watchlist update failed: {result.update.error}",
        )
    return WatchlistJobRead.model_validate(result)
