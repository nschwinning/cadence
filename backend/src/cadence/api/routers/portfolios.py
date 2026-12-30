"""Portfolios resource router. Mounted under ``/api/v1``."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from cadence.accounts.service import CurrentAccount, OwnerFilter
from cadence.ai_portfolio.constants import RULE_STRATEGY_KEYS
from cadence.ai_portfolio.errors import AIPortfolioValidationError
from cadence.ai_portfolio.params import AIBuildParams
from cadence.api.keys import KeyResolverDep
from cadence.api.ownership import ActPortfolio, ReadPortfolio
from cadence.api.routers.ai_portfolio import Agent, JobRunner, Provider
from cadence.api.schemas import (
    AIPortfolioBuildResponse,
    PortfolioCreate,
    PortfolioListResponse,
    PortfolioRead,
    RulesPortfolioBuildRequest,
)
from cadence.assets.category import AssetScope
from cadence.config import settings
from cadence.credentials.constants import Provider as KeyProvider
from cadence.database import get_db
from cadence.environment import rules_portfolios_offered
from cadence.portfolios import service
from cadence.portfolios.errors import (
    PortfolioNotArchivableError,
    PortfolioNotFoundError,
    PortfolioValidationError,
)

router = APIRouter(prefix="/portfolios", tags=["portfolios"])

DbSession = Annotated[Session, Depends(get_db)]


@router.post("", response_model=PortfolioRead, status_code=status.HTTP_201_CREATED)
def create_portfolio(
    payload: PortfolioCreate, db: DbSession, account: CurrentAccount
) -> PortfolioRead:
    """Create a portfolio, normalizing and validating its tickers."""
    try:
        portfolio = service.create_portfolio(
            db,
            name=payload.name,
            stocks=payload.stocks,
            source=payload.source,
            description=payload.description,
            risk_profile=payload.risk_profile,
            max_allocation_pct=payload.max_allocation_pct,
            source_run_id=payload.source_run_id,
            owner_user_id=account.user_id,
        )
    except PortfolioValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return PortfolioRead.model_validate(portfolio)


def _require_rules_offered() -> None:
    if not rules_portfolios_offered():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


@router.post(
    "/rules",
    response_model=AIPortfolioBuildResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(_require_rules_offered)],
)
def build_rules_portfolio(
    payload: RulesPortfolioBuildRequest,
    db: DbSession,
    agent: Agent,
    resolver: KeyResolverDep,
    provider: Provider,
    job_runner: JobRunner,
    account: CurrentAccount,
) -> AIPortfolioBuildResponse:
    """Queue the build of a rules-based portfolio (404 while this deployment offers none).

    Needs Alpaca keys only. The first purchases follow at the next scheduled rebalance.
    """
    params = AIBuildParams(
        strategy_key=RULE_STRATEGY_KEYS[payload.rule_version],
        allocated_capital=payload.allocated_capital,
        risk_profile=None,
        asset_types=AssetScope.STOCKS.value,
        benchmark=(
            settings.DEFAULT_BENCHMARK if payload.benchmark is None else payload.benchmark.value
        ),
        model=None,
        stop_loss_enabled=payload.stop_loss_enabled,
        stop_loss_pct=payload.stop_loss_pct,
        churn_control_enabled=payload.churn_control_enabled,
        churn_min_trade_usd=payload.churn_min_trade_usd,
        churn_drift_band_pct=payload.churn_drift_band_pct,
        churn_min_holding_days=payload.churn_min_holding_days,
        include_watchlist=payload.include_watchlist,
        universe=payload.universe.value,
        rebalance_cadence=payload.rebalance_cadence.value,
        savings_plan=None if payload.savings_plan is None else payload.savings_plan.to_terms(),
    )
    keys = resolver.keys(account.user_id)
    keys.require(KeyProvider.ALPACA)
    broker = resolver.broker(account.user_id)
    try:
        event = job_runner.start_build(
            db, params, agent, broker, provider, owner_user_id=account.user_id, keys=keys
        )
    except AIPortfolioValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return AIPortfolioBuildResponse(event_id=event.id, status=event.status)


@router.get("", response_model=PortfolioListResponse)
def list_portfolios(
    db: DbSession,
    owner_ids: OwnerFilter,
    include_legacy: bool = True,
    include_archived: bool = False,
    limit: int = 50,
) -> PortfolioListResponse:
    """Return stored portfolios, newest first."""
    items = [
        PortfolioRead.model_validate(portfolio)
        for portfolio in service.list_portfolios(
            db,
            limit=limit,
            include_legacy=include_legacy,
            include_archived=include_archived,
            owner_ids=owner_ids,
        )
    ]
    total = service.count_portfolios(
        db,
        include_legacy=include_legacy,
        include_archived=include_archived,
        owner_ids=owner_ids,
    )
    return PortfolioListResponse(items=items, total=total)


@router.get("/{portfolio_id}", response_model=PortfolioRead, dependencies=[ReadPortfolio])
def get_portfolio(portfolio_id: uuid.UUID, db: DbSession) -> PortfolioRead:
    """Return a single portfolio by id."""
    try:
        portfolio = service.get_portfolio(db, portfolio_id)
    except PortfolioNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return PortfolioRead.model_validate(portfolio)


@router.post("/{portfolio_id}/archive", response_model=PortfolioRead, dependencies=[ActPortfolio])
def archive_portfolio(portfolio_id: uuid.UUID, db: DbSession) -> PortfolioRead:
    """Soft-archive a portfolio (409 if it has an active or paused session)."""
    try:
        portfolio = service.archive_portfolio(db, portfolio_id)
    except PortfolioNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except PortfolioNotArchivableError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return PortfolioRead.model_validate(portfolio)


@router.post("/{portfolio_id}/unarchive", response_model=PortfolioRead, dependencies=[ActPortfolio])
def unarchive_portfolio(portfolio_id: uuid.UUID, db: DbSession) -> PortfolioRead:
    """Restore an archived portfolio to the default listing."""
    try:
        portfolio = service.unarchive_portfolio(db, portfolio_id)
    except PortfolioNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return PortfolioRead.model_validate(portfolio)
