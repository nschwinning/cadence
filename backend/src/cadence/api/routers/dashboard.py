"""Dashboard router. Mounted under ``/api/v1``.

Exposes a single read-only endpoint returning an at-a-glance overview of the app
(asset-universe size and composition, portfolio count, paper-trading activity),
computed live from the database. No auth: it reports only aggregate counts.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from cadence.accounts.service import CurrentAccount
from cadence.api.keys import get_caller_read_broker
from cadence.api.schemas import (
    DashboardAiCostsRead,
    DashboardHoldingsOverlapRead,
    DashboardMetrics,
    DashboardOrchestratorAiCostRead,
    DashboardOverview,
    DashboardPortfolioAiCostRead,
)
from cadence.assets.category import AssetUniverse
from cadence.broker import Broker
from cadence.dashboard.constants import DashboardRange
from cadence.dashboard.service import (
    get_dashboard_ai_costs,
    get_dashboard_metrics,
    get_dashboard_overview,
    get_holdings_overlap,
)
from cadence.database import get_db

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

DbSession = Annotated[Session, Depends(get_db)]
# The caller's broker for best-effort live figures (degrades without keys).
BrokerDep = Annotated[Broker, Depends(get_caller_read_broker)]


@router.get("/metrics", response_model=DashboardMetrics)
def read_dashboard_metrics(
    db: DbSession, account: CurrentAccount, universe: AssetUniverse | None = None
) -> DashboardMetrics:
    """Return aggregate overview metrics over the caller's own data.

    ``universe`` limits the asset figures to one universe; without it they cover all.
    """
    return DashboardMetrics.model_validate(
        get_dashboard_metrics(db, owner_ids={account.user_id}, universe=universe)
    )


@router.get("/overview", response_model=DashboardOverview)
def read_dashboard_overview(
    db: DbSession, broker: BrokerDep, range: DashboardRange, account: CurrentAccount
) -> DashboardOverview:
    """Return the range-scoped overview over the active sessions.

    ``range`` is a required query parameter; an unsupported value is rejected with
    422 by the enum validation rather than silently defaulted.
    """
    return DashboardOverview.model_validate(
        get_dashboard_overview(
            db,
            range_=range,
            broker=broker,
            owner_ids={account.user_id},
            include_recommender_health=account.is_admin,
        )
    )


@router.get("/ai-costs", response_model=DashboardAiCostsRead)
def read_dashboard_ai_costs(db: DbSession, account: CurrentAccount) -> DashboardAiCostsRead:
    """Return the all-time AI cost per active portfolio and orchestrator, with a total.

    Range-independent: the figures are cumulative since each session began, so
    there is no ``range`` parameter. Costs degrade to ``null`` when the LiteLLM
    cost source is unavailable rather than failing.
    """
    costs = get_dashboard_ai_costs(db, owner_ids={account.user_id})
    return DashboardAiCostsRead(
        portfolios=[
            DashboardPortfolioAiCostRead(
                session_id=p.session_id, label=p.label, ai_cost_usd=p.ai_cost_usd
            )
            for p in costs.portfolios
        ],
        orchestrators=[
            DashboardOrchestratorAiCostRead(
                orchestrator_id=o.orchestrator_id,
                label=o.label,
                ai_cost_usd=o.ai_cost_usd,
            )
            for o in costs.orchestrators
        ],
        total_ai_cost_usd=costs.total_ai_cost_usd,
    )


@router.get("/holdings-overlap", response_model=DashboardHoldingsOverlapRead)
def read_dashboard_holdings_overlap(
    db: DbSession, broker: BrokerDep, account: CurrentAccount
) -> DashboardHoldingsOverlapRead:
    """Return how much the caller's active AI portfolios overlap in current holdings.

    Range-independent; positions are valued at average cost when the brokerage is
    unreachable.
    """
    return DashboardHoldingsOverlapRead.model_validate(
        get_holdings_overlap(db, broker=broker, owner_ids={account.user_id})
    )
