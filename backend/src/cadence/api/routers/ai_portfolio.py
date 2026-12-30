"""AI-managed portfolio router. Mounted under ``/api/v1``.

Building a portfolio and rebalancing are both non-blocking: they queue background
work and return the event immediately (202). Clients poll the build-status
endpoint until the event reaches a terminal status. The daily-rebalance fan-out is
guarded by a shared-secret ``X-Cron-Token`` header (empty config rejects all).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from cadence.accounts.lookups import session_owner_id
from cadence.accounts.service import CurrentAccount, OwnerFilter
from cadence.ai_portfolio.agent import AIPortfolioAgent, OpenAIAIPortfolioAgent
from cadence.ai_portfolio.background import (
    AIPortfolioJobRunner,
    default_job_runner,
)
from cadence.ai_portfolio.constants import (
    MANAGED_STRATEGY_KEYS,
    RULE_VARIANTS,
    EventStatus,
    EventType,
)
from cadence.ai_portfolio.errors import (
    AIPortfolioValidationError,
    EventNotFoundError,
    SessionNotEligibleError,
)
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.ai_portfolio.service import AIBuildParams
from cadence.api.cron_auth import require_valid_cron_token
from cadence.api.keys import (
    KeyResolverDep,
    get_session_broker,
    get_session_read_broker,
)
from cadence.api.ownership import ActSession, ReadEvent, ReadSession
from cadence.api.routers.assets import get_market_data_provider
from cadence.api.schemas import (
    AIBenchmarkIngestResponse,
    AIDailyCryptoRebalanceResponse,
    AIDailyRebalanceResponse,
    AIDailyReconcileResponse,
    AIDailyRunSnapshotResponse,
    AIDailySnapshotResponse,
    AIPortfolioBuildRequest,
    AIPortfolioBuildResponse,
    AIPortfolioEventListResponse,
    AIPortfolioEventRead,
    AIPortfolioRunDetail,
    AIPortfolioRunListResponse,
    AIRebalanceResponse,
    AIStopLossScanResponse,
    ClosedPositionRead,
    CloseReadinessRead,
    PaperTradeRead,
    SkippedOwnerRead,
)
from cadence.assets.market_data import MarketDataProvider
from cadence.broker.base import Broker
from cadence.config import settings
from cadence.credentials.constants import Provider as KeyProvider
from cadence.credentials.constants import provider_for_model
from cadence.credentials.errors import MissingKeysError
from cadence.credentials.jobs import OwnerClients, OwnerJobs
from cadence.database import get_db
from cadence.orders.models import OrderOwnerKind
from cadence.orders.reconcile import reconcile_orders
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import (
    REBALANCING_SCHEDULE_MODES,
    ScheduleMode,
    SessionStatus,
)
from cadence.paper_trading.errors import SessionNotFoundError
from cadence.paper_trading.models import PaperTradingSession

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai-portfolio", tags=["ai-portfolio"])


def get_ai_portfolio_agent() -> AIPortfolioAgent:
    """Provide the AI portfolio agent. Overridden with a fake in tests."""
    return OpenAIAIPortfolioAgent()


def get_ai_job_runner() -> AIPortfolioJobRunner:
    """Provide the process-wide AI job runner. Overridden in tests."""
    return default_job_runner


DbSession = Annotated[Session, Depends(get_db)]
Agent = Annotated[AIPortfolioAgent, Depends(get_ai_portfolio_agent)]
JobRunner = Annotated[AIPortfolioJobRunner, Depends(get_ai_job_runner)]
SessionBrokerDep = Annotated[Broker, Depends(get_session_broker)]
SessionReadBrokerDep = Annotated[Broker, Depends(get_session_read_broker)]
Provider = Annotated[MarketDataProvider, Depends(get_market_data_provider)]


@router.post(
    "/build",
    response_model=AIPortfolioBuildResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def build_ai_portfolio_endpoint(
    payload: AIPortfolioBuildRequest,
    db: DbSession,
    agent: Agent,
    resolver: KeyResolverDep,
    provider: Provider,
    job_runner: JobRunner,
    account: CurrentAccount,
) -> AIPortfolioBuildResponse:
    """Queue an AI portfolio build and return the event immediately (202)."""
    params = AIBuildParams(
        allocated_capital=payload.allocated_capital,
        risk_profile=payload.risk_profile,
        asset_types=payload.asset_types,
        benchmark=(
            payload.benchmark.value
            if payload.benchmark is not None
            else settings.DEFAULT_BENCHMARK
        ),
        model=(
            payload.model.value
            if payload.model is not None
            else settings.AI_PORTFOLIO_MODEL
        ),
        use_technical_indicators=payload.use_technical_indicators,
        stop_loss_enabled=payload.stop_loss_enabled,
        stop_loss_pct=payload.stop_loss_pct,
        risk_guardrails_enabled=payload.risk_guardrails_enabled,
        max_allocation_pct=payload.max_allocation_pct,
        max_asset_class_pct=payload.max_asset_class_pct,
        min_positions=payload.min_positions,
        max_invested_pct=payload.max_invested_pct,
        learning_feedback_enabled=payload.learning_feedback_enabled,
        learning_feedback_window=payload.learning_feedback_window,
        use_fundamentals=payload.use_fundamentals,
        use_price_ml=payload.use_price_ml,
        use_news_sentiment=payload.use_news_sentiment,
        include_watchlist=payload.include_watchlist,
        universe=payload.universe.value,
        churn_control_enabled=payload.churn_control_enabled,
        churn_min_trade_usd=payload.churn_min_trade_usd,
        churn_drift_band_pct=payload.churn_drift_band_pct,
        churn_min_holding_days=payload.churn_min_holding_days,
        rebalance_cadence=payload.rebalance_cadence.value,
        savings_plan=None if payload.savings_plan is None else payload.savings_plan.to_terms(),
    )
    # Refuse before anything is written when the caller lacks the keys the build needs.
    keys = resolver.keys(account.user_id)
    keys.require(KeyProvider.ALPACA, *_ai_providers(params.model))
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


@router.get("/build/status/{event_id}", response_model=AIPortfolioEventRead, dependencies=[ReadEvent])
def get_build_status(
    event_id: uuid.UUID,
    db: DbSession,
    job_runner: JobRunner,
) -> AIPortfolioEventRead:
    """Return an event's current status (reaping a dead worker)."""
    try:
        event = job_runner.status(db, event_id)
    except EventNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return AIPortfolioEventRead.model_validate(event)


@router.post(
    "/sessions/{session_id}/rebalance", response_model=AIRebalanceResponse,
    dependencies=[ActSession],
)
def rebalance_session(
    session_id: uuid.UUID,
    db: DbSession,
    agent: Agent,
    resolver: KeyResolverDep,
    provider: Provider,
    job_runner: JobRunner,
) -> AIRebalanceResponse:
    """Trigger an AI rebalance for an eligible session.

    A rebalance already queued/running for the session is not started again — its
    in-flight event is returned with ``started=false`` instead.
    """
    try:
        _require_eligible_session(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except SessionNotEligibleError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    owner = session_owner_id(db, session_id)
    keys = resolver.keys(owner)
    model = paper_service.get_session(db, session_id).model
    keys.require(KeyProvider.ALPACA, *_ai_providers(model))
    event, started = job_runner.start_rebalance(
        db, session_id, agent, resolver.broker(owner), provider, keys=keys
    )
    return AIRebalanceResponse(event_id=event.id, status=event.status, started=started)


@router.post(
    "/sessions/{session_id}/close", response_model=AIPortfolioRunDetail,
    dependencies=[ActSession],
)
def close_session_endpoint(
    session_id: uuid.UUID,
    db: DbSession,
    broker: SessionBrokerDep,
) -> AIPortfolioRunDetail:
    """Close a session: liquidate all its open positions and stop it.

    Runs synchronously (no agent) and returns the resulting ``close`` event with
    the liquidation trades and the positions it closed — the same shape as a run
    detail, so the client can show the outcome or link straight to the run.
    """
    from cadence.ai_portfolio import service as ai_service

    try:
        event = ai_service.close_session(db, session_id, broker)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except SessionNotEligibleError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    return _run_detail(db, event)


@router.get(
    "/sessions/{session_id}/close-readiness",
    response_model=CloseReadinessRead,
    dependencies=[ReadSession],
)
def close_readiness_endpoint(
    session_id: uuid.UUID,
    db: DbSession,
    broker: SessionReadBrokerDep,
) -> CloseReadinessRead:
    """Whether a close would be allowed right now (no side effects, no reconcile)."""
    from cadence.ai_portfolio import service as ai_service

    try:
        readiness = ai_service.close_readiness(db, session_id, broker)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return CloseReadinessRead.model_validate(readiness)


def _ai_providers(model: str | None) -> list[KeyProvider]:
    """The AI provider whose key ``model`` needs; none for a rules-based portfolio."""
    return [] if model is None else [provider_for_model(model)]


def _session_clients(
    db: Session, jobs: OwnerJobs, session_row: PaperTradingSession
) -> OwnerClients | None:
    """The session owner's clients when they hold every key its rebalance needs."""
    owner = session_owner_id(db, session_row.id)
    clients = jobs.clients(owner)
    if clients is None:
        return None
    missing = [p for p in _ai_providers(session_row.model) if not clients.keys.has(p)]
    if missing:
        jobs.skip(owner, str(MissingKeysError(missing)))
        return None
    return clients


def _active_session_owners(db: Session) -> list[uuid.UUID]:
    """The owners of the active sessions, in a stable order."""
    sessions = paper_service.list_sessions(db, status=SessionStatus.ACTIVE, limit=500)
    return sorted({session_owner_id(db, s.id) for s in sessions}, key=str)


def _skipped(jobs: OwnerJobs) -> list[SkippedOwnerRead]:
    return [SkippedOwnerRead.model_validate(entry) for entry in jobs.skipped]


@router.post("/rebalance-daily", response_model=AIDailyRebalanceResponse)
def rebalance_daily(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    agent: Agent,
    resolver: KeyResolverDep,
    provider: Provider,
    job_runner: JobRunner,
) -> AIDailyRebalanceResponse:
    """Rebalance every active session enrolled in rebalancing that is due today.

    Guarded by the ``X-Cron-Token`` header. The fan-out targets every active AI
    session enrolled in a rebalancing cadence — daily, weekly, or monthly — and
    applies a per-session calendar-boundary due-check before starting it: a daily
    session is always due; a weekly session is due only on the first run of a new
    ISO week; a monthly session only on the first run of a new calendar month
    (boundaries in US/Eastern). A session that has never completed a rebalance is due
    now, so its opening allocation is not delayed by its cadence. Each due session's
    rebalance runs as a background job; sessions already rebalancing are skipped. A
    freshly-built session whose initial build orders have not yet filled is deferred
    — rebalancing it against a not-yet-real position state would trade on unsettled
    holdings — and picked up by a later trigger once its orders settle. A session
    skipped only because its cadence is not yet due is reported distinctly. A
    ``notifier`` is threaded to each job so executed rebalances (and failures) are
    pushed — this is what distinguishes the daily path from the silent manual trigger.

    Each session runs on its owner's keys (broker, AI, web search, notifications); an
    owner without the keys a session needs is skipped and listed in ``skipped_owners``.
    """
    from cadence.ai_portfolio import events as ai_events
    from cadence.ai_portfolio import service as ai_service
    from cadence.ai_portfolio.scheduling import rebalance_due

    now = datetime.now(UTC)
    sessions = paper_service.list_sessions(db, status=SessionStatus.ACTIVE, limit=500)
    targets = [
        s
        for s in sessions
        if s.schedule_mode in REBALANCING_SCHEDULE_MODES
        and s.strategy_key in MANAGED_STRATEGY_KEYS
    ]

    triggered: list[uuid.UUID] = []
    skipped: list[uuid.UUID] = []
    deferred: list[uuid.UUID] = []
    not_due: list[uuid.UUID] = []
    jobs = OwnerJobs(resolver)
    for session_row in targets:
        clients = _session_clients(db, jobs, session_row)
        if clients is None:
            continue
        if not ai_service.build_orders_settled(db, clients.broker, session_row):
            deferred.append(session_row.id)
            continue
        last_rebalanced_at = ai_events.get_last_rebalanced_at(db, session_row.id)
        if not rebalance_due(session_row.schedule_mode, last_rebalanced_at, now):
            not_due.append(session_row.id)
            continue
        _event, started = job_runner.start_rebalance(
            db,
            session_row.id,
            agent,
            clients.broker,
            provider,
            notifier=clients.notifier,
            keys=clients.keys,
        )
        if started:
            triggered.append(session_row.id)
        else:
            skipped.append(session_row.id)

    # Append the latest daily closes for all tracked assets (piggybacks this
    # cron's after-close slots). Wrapped so an ingestion failure cannot abort the
    # rebalance run or change its response.
    try:
        from cadence.assets import service as assets_service
        from cadence.price_history import service as price_history_service

        price_history_service.ingest_latest(db, provider, assets_service.list_assets(db, lists=None))
    except Exception:
        logger.warning(
            "rebalance-daily: price-history ingestion failed", exc_info=True
        )

    return AIDailyRebalanceResponse(
        sessions_triggered=len(triggered),
        session_ids=triggered,
        skipped_already_running=skipped,
        skipped_awaiting_build_fill=deferred,
        skipped_not_due=not_due,
        skipped_owners=_skipped(jobs),
    )


@router.post(
    "/rebalance-crypto-daily", response_model=AIDailyCryptoRebalanceResponse
)
def rebalance_crypto_daily(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    agent: Agent,
    resolver: KeyResolverDep,
    provider: Provider,
    job_runner: JobRunner,
) -> AIDailyCryptoRebalanceResponse:
    """Rebalance only the crypto sleeve of every active daily-rebalancing session.

    The weekend cadence: crypto trades 24/7, so this fan-out tends crypto on days
    the equities market is closed. Guarded by the ``X-Cron-Token`` header. Starts
    each job in crypto-only mode and, before creating any job, skips sessions whose
    **configured** asset scope does not include crypto (distinct
    ``skipped_not_crypto_scope`` bucket) — a stocks-only session is never rebalanced
    on weekends even if it happens to hold or target crypto. The ``notifier`` is
    threaded so executed crypto rebalances are pushed just like the weekday path.

    Targeting is restricted to **daily-cadence** sessions only (``DAILY_REBALANCING``);
    weekly- and monthly-cadence sessions are intentionally excluded. This is what
    guarantees a mixed stock+crypto weekly/monthly session rebalances its whole
    portfolio exactly once per period on a weekday run, rather than having its crypto
    sleeve tended separately on the weekend (e.g. crypto on Saturday the 1st and the
    rest of the portfolio on Monday the 3rd).
    """
    from cadence.ai_portfolio import service as ai_service

    sessions = paper_service.list_sessions(db, status=SessionStatus.ACTIVE, limit=500)
    targets = [
        s
        for s in sessions
        if s.schedule_mode == ScheduleMode.DAILY_REBALANCING.value
        and s.strategy_key in MANAGED_STRATEGY_KEYS
    ]

    triggered: list[uuid.UUID] = []
    skipped: list[uuid.UUID] = []
    deferred: list[uuid.UUID] = []
    skipped_not_crypto_scope: list[uuid.UUID] = []
    jobs = OwnerJobs(resolver)
    for session_row in targets:
        clients = _session_clients(db, jobs, session_row)
        if clients is None:
            continue
        if not ai_service.build_orders_settled(db, clients.broker, session_row):
            deferred.append(session_row.id)
            continue
        if not ai_service.session_allows_crypto(session_row):
            skipped_not_crypto_scope.append(session_row.id)
            continue
        _event, started = job_runner.start_rebalance(
            db,
            session_row.id,
            agent,
            clients.broker,
            provider,
            notifier=clients.notifier,
            crypto_only=True,
            keys=clients.keys,
        )
        if started:
            triggered.append(session_row.id)
        else:
            skipped.append(session_row.id)

    return AIDailyCryptoRebalanceResponse(
        sessions_triggered=len(triggered),
        session_ids=triggered,
        skipped_already_running=skipped,
        skipped_awaiting_build_fill=deferred,
        skipped_not_crypto_scope=skipped_not_crypto_scope,
        skipped_owners=_skipped(jobs),
    )


@router.post("/reconcile-daily", response_model=AIDailyReconcileResponse)
def reconcile_daily(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    resolver: KeyResolverDep,
) -> AIDailyReconcileResponse:
    """Reconcile non-terminal orders across every session against the broker.

    Guarded by the ``X-Cron-Token`` header. Runs synchronously: for each session it
    re-fetches non-terminal orders and updates their stored status/fill; one
    session's failure is logged and skipped so the batch always completes. Then, per
    brokerage account, it books the AI orders a run left unbooked. Returns how many
    sessions were reconciled, trades updated and order records booked.
    """
    sessions = paper_service.list_sessions(db, include_archived=True, limit=500)

    sessions_reconciled = 0
    trades_reconciled = 0
    jobs = OwnerJobs(resolver)
    owners: dict[uuid.UUID, OwnerClients] = {}
    for session_row in sessions:
        owner = session_owner_id(db, session_row.id)
        clients = jobs.clients(owner)
        if clients is None:  # the owner's orders wait for a later pass
            continue
        owners.setdefault(owner, clients)
        try:
            result = paper_service.reconcile_session_orders(
                db, clients.broker, session_row.id
            )
        except Exception:  # one bad session can't abort the batch
            logger.warning(
                "reconcile-daily: session %s failed", session_row.id, exc_info=True
            )
            continue
        sessions_reconciled += 1
        trades_reconciled += result.trades_reconciled

    # Book AI orders a run left unbooked, once per brokerage account.
    orders_booked = 0
    for owner, clients in owners.items():
        try:
            orders_booked += reconcile_orders(
                db,
                clients.broker,
                owner_kind=OrderOwnerKind.AI_SESSION,
                account_user_id=owner,
            ).booked
        except Exception:  # one account can't abort the batch
            db.rollback()
            logger.warning(
                "reconcile-daily: order journal for owner %s failed", owner, exc_info=True
            )

    return AIDailyReconcileResponse(
        sessions_reconciled=sessions_reconciled,
        trades_reconciled=trades_reconciled,
        orders_booked=orders_booked,
        skipped_owners=_skipped(jobs),
    )


@router.post("/snapshot-daily", response_model=AIDailySnapshotResponse)
def snapshot_daily(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    resolver: KeyResolverDep,
) -> AIDailySnapshotResponse:
    """Record an end-of-day value snapshot for every active AI session.

    Guarded by the ``X-Cron-Token`` header. Runs synchronously: it marks each
    session's holdings to market, upserts one snapshot per session for today, and
    sends a single daily P&L report via the ``notifier`` (best-effort). Returns how
    many sessions were snapshotted.
    """
    from cadence.ai_portfolio import service as ai_service

    jobs = OwnerJobs(resolver)
    session_ids: list[uuid.UUID] = []
    for owner in _active_session_owners(db):
        clients = jobs.clients(owner)
        if clients is None:
            continue
        session_ids += ai_service.snapshot_all_sessions(
            db, broker=clients.broker, notifier=clients.notifier, owner_ids={owner}
        )
    return AIDailySnapshotResponse(
        sessions_snapshotted=len(session_ids),
        session_ids=session_ids,
        skipped_owners=_skipped(jobs),
    )


@router.post("/daily-run-snapshot", response_model=AIDailyRunSnapshotResponse)
def daily_run_snapshot(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
) -> AIDailyRunSnapshotResponse:
    """Assemble the backend-only consolidated daily-run learning snapshots.

    Guarded by the ``X-Cron-Token`` header. A dedicated job, separate from the
    rebalance run and the value-snapshot (P&L) job, intended to run **after** the
    ``/snapshot-daily`` cron so the day's value snapshot exists and the day's orders
    are reconciled. For each selected session with a value snapshot for the day it
    upserts one consolidated learning row (reasoning + indicators + reconciled filled
    orders + run stats + P&L). Best-effort per session. The rows are backend-only and
    never returned — only the count and affected sessions are. Returns how many were
    recorded.
    """
    from cadence.ai_portfolio import service as ai_service

    session_ids = ai_service.assemble_daily_run_snapshots(db)
    return AIDailyRunSnapshotResponse(
        snapshots_recorded=len(session_ids), session_ids=session_ids
    )


@router.post("/scan-stop-losses", response_model=AIStopLossScanResponse)
def scan_stop_losses_endpoint(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    resolver: KeyResolverDep,
) -> AIStopLossScanResponse:
    """Scan all active opted-in sessions and stop out breached positions.

    Guarded by the ``X-Cron-Token`` header. Intended to run more frequently than the
    daily rebalance. Runs synchronously: for every active session that opted into the
    automatic stop-loss it marks each held position against a live batched quote and
    fully exits positions that have breached ``avg_cost × (1 − stop_loss_pct)``
    (equity exits only when the market is open; crypto anytime). Returns how many
    positions were stopped out and the affected sessions.
    """
    from cadence.ai_portfolio import service as ai_service

    jobs = OwnerJobs(resolver)
    outcomes = []
    for owner in _active_session_owners(db):
        clients = jobs.clients(owner)
        if clients is None:
            continue
        outcomes += ai_service.scan_stop_losses(
            db, broker=clients.broker, notifier=clients.notifier, owner_ids={owner}
        )
    return AIStopLossScanResponse(
        positions_stopped=len(outcomes),
        session_ids=sorted({o.session_id for o in outcomes}),
        skipped_owners=_skipped(jobs),
    )


@router.post("/fetch-benchmarks", response_model=AIBenchmarkIngestResponse)
def fetch_benchmarks(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    provider: Provider,
) -> AIBenchmarkIngestResponse:
    """Fetch and store the daily close of every catalog benchmark index.

    Guarded by the ``X-Cron-Token`` header. Iterates the fixed benchmark catalog,
    fetches each index's history via the market-data provider, and upserts every
    returned daily bar into the stored price series (idempotent per benchmark+date).
    A benchmark whose fetch fails is skipped; the others still ingest. Returns the
    per-benchmark upsert counts.

    Also stores the tracked assets' latest daily closes, so the end-of-day snapshot
    that follows values equities at today's close rather than yesterday's. That
    ingestion is wrapped: its failure never affects the benchmark ingestion.
    """
    from cadence.assets import service as assets_service
    from cadence.paper_trading import benchmark as benchmark_module
    from cadence.price_history import service as price_history_service

    counts = benchmark_module.ingest_benchmark_prices(db, provider)
    try:
        asset_closes = price_history_service.ingest_latest(
            db, provider, assets_service.list_assets(db, lists=None)
        )
    except Exception:
        db.rollback()
        logger.warning("fetch-benchmarks: asset close ingestion failed", exc_info=True)
        asset_closes = 0
    return AIBenchmarkIngestResponse(
        benchmarks_ingested=sum(1 for n in counts.values() if n > 0),
        prices_upserted=sum(counts.values()),
        counts=counts,
        asset_closes_upserted=asset_closes,
    )


@router.get(
    "/sessions/{session_id}/events",
    response_model=AIPortfolioEventListResponse,
    dependencies=[ReadSession],
)
def list_session_events(
    session_id: uuid.UUID,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AIPortfolioEventListResponse:
    """Return a page of a session's AI events (build + rebalances), newest first."""
    from cadence.ai_portfolio import service as ai_service

    events = ai_service.list_session_events(
        db, session_id, limit=limit, offset=offset
    )
    total = ai_service.count_session_events(db, session_id)
    return AIPortfolioEventListResponse(
        items=[AIPortfolioEventRead.model_validate(event) for event in events],
        total=total,
    )


@router.get("/runs", response_model=AIPortfolioRunListResponse)
def list_ai_runs_endpoint(
    db: DbSession,
    owner_ids: OwnerFilter,
    event_type: Annotated[EventType | None, Query()] = None,
    run_status: Annotated[EventStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AIPortfolioRunListResponse:
    """List AI runs across all sessions, newest first (the Runs history page)."""
    from cadence.ai_portfolio import service as ai_service

    events = ai_service.list_ai_runs(
        db,
        event_type=event_type,
        status=run_status,
        limit=limit,
        offset=offset,
        owner_ids=owner_ids,
    )
    total = ai_service.count_ai_runs(
        db, event_type=event_type, status=run_status, owner_ids=owner_ids
    )
    return AIPortfolioRunListResponse(
        items=[AIPortfolioEventRead.model_validate(e) for e in events],
        total=total,
    )


@router.get("/runs/{event_id}", response_model=AIPortfolioRunDetail, dependencies=[ReadEvent])
def get_ai_run_detail(
    event_id: uuid.UUID,
    db: DbSession,
) -> AIPortfolioRunDetail:
    """Return one AI run with the trades it opened and the positions it closed."""
    from cadence.ai_portfolio import service as ai_service

    try:
        event = ai_service.get_event(db, event_id)
    except EventNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc

    return _run_detail(db, event)


def _run_detail(db: Session, event: AIPortfolioEvent) -> AIPortfolioRunDetail:
    """The event with its trades and closed positions, and who decided them."""
    session_row = (
        None if event.session_id is None else db.get(PaperTradingSession, event.session_id)
    )
    rules_based = (
        AIBuildParams.from_payload(event.request_payload or {}).strategy_key
        if session_row is None
        else session_row.strategy_key
    ) in RULE_VARIANTS
    trades = paper_service.get_trades_by_event(db, event.id)
    closed = paper_service.get_closed_positions_by_event(db, event.id)
    return AIPortfolioRunDetail(
        event=AIPortfolioEventRead.model_validate(event),
        trades=[PaperTradeRead.model_validate(t) for t in trades],
        closed_positions=[ClosedPositionRead.model_validate(c) for c in closed],
        rebalance_prompt_version=(
            None if session_row is None or rules_based else session_row.rebalance_prompt_version
        ),
        rules_based=rules_based,
    )


def _require_eligible_session(db: Session, session_id: uuid.UUID) -> None:
    """Raise if the session is missing or not an active managed session."""
    session_row: PaperTradingSession = paper_service.get_session(db, session_id)
    if session_row.strategy_key not in MANAGED_STRATEGY_KEYS:
        raise SessionNotEligibleError("only AI-managed and rules-based portfolios can be rebalanced")
    if session_row.status != SessionStatus.ACTIVE.value:
        raise SessionNotEligibleError(
            f"session is {session_row.status}, not active"
        )
