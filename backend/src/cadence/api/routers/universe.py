"""Universe resource router: the target size and the monthly update. Under ``/api/v1``."""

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
from cadence.api.routers.recommendations import Fundamentals, Provider
from cadence.api.schemas import (
    ChangedStockRead,
    UniverseJobRead,
    UniversePreviewRead,
    UniverseRemovalPreview,
    UniverseSectorPreview,
    UniverseStateRead,
    UniverseTargetUpdate,
    UniverseUpdateListResponse,
    UniverseUpdateRead,
)
from cadence.database import get_db
from cadence.platform_settings import service as platform_settings
from cadence.universe import job, service
from cadence.universe.constants import MAX_TARGET_STOCKS, MIN_TARGET_STOCKS
from cadence.universe.index import IndexSource, IndexUnavailableError, WebIndexSource
from cadence.universe.update import load_index, plan_now
from cadence.watchlist.constants import UpdateStatus

router = APIRouter(prefix="/universe", tags=["universe"])

DbSession = Annotated[Session, Depends(get_db)]


def get_index_source() -> IndexSource:
    """Provide the lists of the baseline index. Overridden with a fake in tests."""
    return WebIndexSource()


Index = Annotated[IndexSource, Depends(get_index_source)]


@router.get("/update", response_model=UniverseStateRead)
def get_universe_update(db: DbSession) -> UniverseStateRead:
    """The baseline index, the target, the number of stocks and the last automatic update."""
    return UniverseStateRead.model_validate(service.get_state(db))


@router.get("/update/preview", response_model=UniversePreviewRead)
def preview_universe_update(
    db: DbSession,
    source: Index,
    target: Annotated[int, Query(ge=MIN_TARGET_STOCKS, le=MAX_TARGET_STOCKS)],
) -> UniversePreviewRead:
    """What an update with this target would change now (admin only); changes nothing."""
    try:
        index = load_index(source, now=datetime.now(UTC))
    except IndexUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    plan = plan_now(db, index, target)
    added = [
        ChangedStockRead(ticker=stock.symbol, name=stock.name, reason=sector.addition_reason)
        for sector in plan.sectors
        for stock in sector.expected_additions
    ]
    current_stocks = len(service.list_stocks(db))
    return UniversePreviewRead(
        target_stocks=target,
        current_stocks=current_stocks,
        planned_stocks=current_stocks + len(added) + len(plan.moves) - len(plan.removals),
        added=added,
        removed=[
            UniverseRemovalPreview(
                ticker=change.stock.ticker,
                name=change.stock.name,
                reason=change.reason,
                asset_id=change.stock.asset_id,
                portfolios=change.stock.holders,
            )
            for change in plan.removals
        ],
        moved=[
            ChangedStockRead(
                ticker=change.stock.ticker, name=change.stock.name, reason=change.reason
            )
            for change in plan.moves
        ],
        sectors=[UniverseSectorPreview.model_validate(sector) for sector in plan.sectors],
    )


@router.get("/updates", response_model=UniverseUpdateListResponse)
def list_universe_updates(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> UniverseUpdateListResponse:
    """All automatic updates, newest first."""
    updates, total = service.list_updates(db, limit=limit, offset=offset)
    return UniverseUpdateListResponse(
        items=[UniverseUpdateRead.model_validate(update) for update in updates], total=total
    )


@router.get("/updates/{update_id}", response_model=UniverseUpdateRead)
def get_single_universe_update(update_id: int, db: DbSession) -> UniverseUpdateRead:
    """One automatic update with the stocks it added, removed and moved."""
    update = service.get_update(db, update_id)
    if update is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Universe update {update_id} not found",
        )
    return UniverseUpdateRead.model_validate(update)


@router.put("/target", response_model=UniverseStateRead)
def set_universe_target(
    payload: UniverseTargetUpdate, db: DbSession, account: CurrentAccount
) -> UniverseStateRead:
    """Set the target number of universe stocks, or turn updates off (admin only)."""
    platform_settings.set_universe_target(db, payload.stocks, updated_by=account.user_id)
    return UniverseStateRead.model_validate(service.get_state(db))


@router.post("/update-due", response_model=UniverseJobRead)
def run_due_universe_update(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    resolver: KeyResolverDep,
    job_runner: Annotated[AIPortfolioJobRunner, Depends(get_ai_job_runner)],
    source: Index,
    provider: Provider,
    fundamentals: Fundamentals,
) -> UniverseJobRead:
    """Update the universe if this month's update is due, then sell and delete removed stocks.

    Guarded by the ``X-Cron-Token`` header. A failed update answers 502 after the sales, so
    that the scheduler reports the job as failed.
    """
    result = job.run_job(
        db,
        now=datetime.now(UTC),
        resolver=resolver,
        job_runner=job_runner,
        index=source,
        market_data=provider,
        fundamentals=fundamentals,
    )
    if result.update is not None and result.update.status == UpdateStatus.FAILED.value:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Universe update failed: {result.update.error}",
        )
    return UniverseJobRead.model_validate(result)
