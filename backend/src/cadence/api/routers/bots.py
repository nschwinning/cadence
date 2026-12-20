"""Strategy-bot resource router. Mounted under ``/api/v1``.

Exposes the bot-session lifecycle (create / list / detail / stop / archive), the
per-session performance reads (KPIs, value history, trade ledger), the strategy
catalog, and the two cron-guarded jobs — the stateless-recompute ``/tick`` and the
daily value ``/snapshot-daily`` — both guarded by the shared ``X-Cron-Token`` header
(empty config rejects all), reusing :func:`require_valid_cron_token`.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from cadence.accounts.service import CurrentAccount, OwnerFilter
from cadence.api.cron_auth import require_valid_cron_token
from cadence.api.keys import KeyResolverDep
from cadence.api.ownership import ActBot, ReadBot, bot_owner
from cadence.api.schemas import (
    BotKpisRead,
    BotPresetRead,
    BotSessionCreateRequest,
    BotSessionListResponse,
    BotSessionRead,
    BotSessionSummaryRead,
    BotSnapshotResponse,
    BotStrategyCatalogEntry,
    BotTickDecisionItemRead,
    BotTickDecisionListResponse,
    BotTickDecisionRead,
    BotTickResponse,
    BotTradeListResponse,
    BotTradeRead,
    BotValueHistoryResponse,
    BotValuePointRead,
    OrderEntryRead,
    OrderListResponse,
    SkippedOwnerRead,
)
from cadence.bot_orchestrator import daily as orchestrator_daily
from cadence.bot_orchestrator import service as orchestrator_service
from cadence.bot_orchestrator.models import BotOrchestrator
from cadence.credentials.constants import Provider as KeyProvider
from cadence.credentials.jobs import OwnerJobs
from cadence.credentials.resolver import KeyResolver
from cadence.credentials.service import PLATFORM
from cadence.database import get_db
from cadence.orders import tracking
from cadence.orders.models import OrderOwnerKind
from cadence.strategy_bots import presets, registry, service
from cadence.strategy_bots.constants import BotValueResolution
from cadence.strategy_bots.errors import (
    BotSessionNotArchivableError,
    BotSessionNotFoundError,
    BotSessionNotStoppedError,
    IneligibleAssetError,
    InvalidBotBenchmarkError,
    InvalidBotConfigError,
    InvalidStrategyParamsError,
    UnknownPresetError,
    UnknownStrategyError,
)
from cadence.strategy_bots.models import BotSession
from cadence.strategy_bots.summary_agent import (
    BotSessionSummaryAgent,
    OpenAIBotSessionSummaryAgent,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/bots", tags=["bots"])


def get_bot_summary_agent() -> BotSessionSummaryAgent:
    """Provide the session-summary agent. Overridden with a fake in tests."""
    return OpenAIBotSessionSummaryAgent()


DbSession = Annotated[Session, Depends(get_db)]
SummaryAgentDep = Annotated[
    BotSessionSummaryAgent, Depends(get_bot_summary_agent)
]


def _to_read(db: Session, row: BotSession) -> BotSessionRead:
    """Serialise a bot session, marking its current value from the service."""
    read = BotSessionRead.model_validate(row)
    read.display_name = service.bot_display_name(row)
    read.current_value = service.bot_current_value(db, row)
    read.eod_value = service.bot_eod_value(db, row)
    if row.orchestrator_id is not None:
        orchestrator = db.get(BotOrchestrator, row.orchestrator_id)
        read.orchestrator_label = orchestrator.label if orchestrator else None
    return read


@router.get("/strategies", response_model=list[BotStrategyCatalogEntry])
def list_strategies() -> list[BotStrategyCatalogEntry]:
    """Return the registered bot strategies with their default param schema."""
    return [
        BotStrategyCatalogEntry(
            key=registration.key.value,
            display_name=registration.display_name,
            explanation=registration.explanation,
            required_history=registration.params_schema().required_history,
            params_schema=registration.params_schema.model_json_schema(),
        )
        for registration in registry.list_strategies()
    ]


@router.get("/presets", response_model=list[BotPresetRead])
def list_presets() -> list[BotPresetRead]:
    """Return the fixed course-recipe bot presets in catalog order."""
    return [
        BotPresetRead(
            key=preset.key,
            display_name=preset.display_name,
            description=preset.description,
            course_ref=preset.course_ref,
            strategy_key=preset.strategy_key.value,
            strategy_params=dict(preset.strategy_params),
            take_profit_pct=preset.take_profit_pct,
            stop_loss_pct=preset.stop_loss_pct,
            drawdown_stop_pct=preset.drawdown_stop_pct,
            is_default=preset.is_default,
        )
        for preset in presets.list_presets()
    ]


@router.post(
    "/sessions",
    response_model=BotSessionRead,
    status_code=status.HTTP_201_CREATED,
)
def create_bot_session(
    payload: BotSessionCreateRequest,
    db: DbSession,
    account: CurrentAccount,
    resolver: KeyResolverDep,
) -> BotSessionRead:
    """Create an active bot session over a set of eligible universe equities.

    422 for an unknown strategy or preset, a strategy/preset mismatch, invalid strategy
    params, an unknown benchmark, a non-eligible / non-equity asset, an empty traded
    set, or an unknown sizing method. Preset-overridable fields absent from the request
    are passed as ``UNSET`` so the preset's value applies; an explicit ``null`` is kept.
    """
    # Deploying needs the caller's Alpaca keys; refuse before anything is written.
    resolver.keys(account.user_id).require(KeyProvider.ALPACA)
    supplied = payload.model_fields_set
    try:
        row = service.create_bot_session(
            db,
            owner_user_id=account.user_id,
            strategy_key=payload.strategy_key,
            preset_key=payload.preset_key,
            tickers=payload.tickers,
            whole_universe=payload.whole_universe,
            initial_capital=payload.initial_capital,
            benchmark=payload.benchmark,
            strategy_params=(
                payload.strategy_params
                if "strategy_params" in supplied
                else service.UNSET
            ),
            label=payload.label,
            take_profit_pct=(
                payload.take_profit_pct
                if "take_profit_pct" in supplied
                else service.UNSET
            ),
            stop_loss_pct=(
                payload.stop_loss_pct if "stop_loss_pct" in supplied else service.UNSET
            ),
            drawdown_stop_pct=(
                payload.drawdown_stop_pct
                if "drawdown_stop_pct" in supplied
                else service.UNSET
            ),
            cash_buffer_pct=payload.cash_buffer_pct,
            sizing_method=payload.sizing_method,
            risk_pct=payload.risk_pct,
            atr_period=payload.atr_period,
            atr_k=payload.atr_k,
            max_position_pct=payload.max_position_pct,
            max_positions=payload.max_positions,
        )
    except (
        UnknownStrategyError,
        UnknownPresetError,
        InvalidStrategyParamsError,
        InvalidBotBenchmarkError,
        IneligibleAssetError,
        InvalidBotConfigError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return _to_read(db, row)


@router.get("/sessions", response_model=BotSessionListResponse)
def list_bot_sessions(
    db: DbSession,
    owner_ids: OwnerFilter,
    include_archived: Annotated[
        bool, Query(description="Include archived sessions in the result")
    ] = False,
) -> BotSessionListResponse:
    """Return bot sessions, newest first, hiding archived ones by default."""
    rows = service.list_bot_sessions(db, include_archived=include_archived, owner_ids=owner_ids)
    items = [_to_read(db, row) for row in rows]
    return BotSessionListResponse(items=items, total=len(items))


def _get_session_or_404(db: Session, session_id: uuid.UUID) -> BotSessionRead:
    try:
        row = service.get_bot_session(db, session_id)
    except BotSessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return _to_read(db, row)


@router.get("/sessions/{session_id}", response_model=BotSessionRead, dependencies=[ReadBot])
def get_bot_session(session_id: uuid.UUID, db: DbSession) -> BotSessionRead:
    """Return a single bot session (404 if unknown)."""
    return _get_session_or_404(db, session_id)


@router.post("/sessions/{session_id}/stop", response_model=BotSessionRead, dependencies=[ActBot])
def stop_bot_session(
    session_id: uuid.UUID, db: DbSession, resolver: KeyResolverDep
) -> BotSessionRead:
    """Stop an active session so it is no longer ticked (404 if unknown).

    Needs the owner's Alpaca keys: the next tick flattens the bot on that account.
    """
    owner = bot_owner(db, session_id)
    if owner is not None:
        resolver.keys(owner).require(KeyProvider.ALPACA)
    try:
        row = service.stop_bot_session(db, session_id)
    except BotSessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return _to_read(db, row)


@router.post("/sessions/{session_id}/archive", response_model=BotSessionRead, dependencies=[ActBot])
def archive_bot_session(session_id: uuid.UUID, db: DbSession) -> BotSessionRead:
    """Archive a stopped session (404 unknown, 409 if it is not stopped)."""
    try:
        row = service.archive_bot_session(db, session_id)
    except BotSessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except BotSessionNotArchivableError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return _to_read(db, row)


@router.get("/sessions/{session_id}/kpis", response_model=BotKpisRead, dependencies=[ReadBot])
def get_bot_session_kpis(session_id: uuid.UUID, db: DbSession) -> BotKpisRead:
    """Return a session's KPIs from its own ledger + snapshots (404 if unknown)."""
    try:
        row = service.get_bot_session(db, session_id)
    except BotSessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return BotKpisRead.model_validate(service.bot_session_kpis(db, row))


@router.get(
    "/sessions/{session_id}/summary", response_model=BotSessionSummaryRead,
    dependencies=[ReadBot],
)
def get_bot_session_summary(
    session_id: uuid.UUID, db: DbSession, agent: SummaryAgentDep
) -> BotSessionSummaryRead:
    """Return a stopped session's summary: its stats + cached AI narrative.

    404 if the session is unknown, 409 if it is not stopped (no summary for an
    active session). The AI narrative is generated lazily on first view and cached;
    an agent failure returns the stats with a ``null`` narrative so a later view
    retries.
    """
    try:
        row = service.get_bot_session(db, session_id)
    except BotSessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    try:
        summary = service.bot_session_summary(db, row, agent)
    except BotSessionNotStoppedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return BotSessionSummaryRead.model_validate(summary)


@router.get(
    "/sessions/{session_id}/value-history",
    response_model=BotValueHistoryResponse,
    dependencies=[ReadBot],
)
def list_bot_value_history(
    session_id: uuid.UUID,
    db: DbSession,
    resolution: BotValueResolution = BotValueResolution.DAILY,
) -> BotValueHistoryResponse:
    """Return a session's value history at ``resolution``, oldest first (404 if unknown).

    ``resolution`` defaults to ``daily``; ``5min``/``hourly`` read the intraday
    value points, ``daily``/``monthly`` the daily snapshot curve. An unknown
    resolution is rejected with ``422`` by enum validation.
    """
    try:
        row = service.get_bot_session(db, session_id)
    except BotSessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    items = [
        BotValuePointRead.model_validate(point)
        for point in service.list_bot_value_history(db, row, resolution=resolution)
    ]
    return BotValueHistoryResponse(items=items, total=len(items), resolution=resolution)


@router.get("/sessions/{session_id}/trades", response_model=BotTradeListResponse, dependencies=[ReadBot])
def list_bot_trades(
    session_id: uuid.UUID,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BotTradeListResponse:
    """Return one page of a session's trade ledger, most recent first (404 if unknown).

    ``total`` is the session's full trade count so the client can page; ``limit``
    defaults to 20 and is capped at 100.
    """
    try:
        row = service.get_bot_session(db, session_id)
    except BotSessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    trades, total = service.list_bot_trades_page(
        db, row, limit=limit, offset=offset
    )
    items = [BotTradeRead.model_validate(trade) for trade in trades]
    return BotTradeListResponse(items=items, total=total)


@router.get(
    "/sessions/{session_id}/decisions",
    response_model=BotTickDecisionListResponse,
    dependencies=[ReadBot],
)
def list_bot_decisions(
    session_id: uuid.UUID,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BotTickDecisionListResponse:
    """Return one page of a session's tick decisions, newest first (404 if unknown).

    ``total`` counts the retained ticks; ``outcome_totals`` sums outcomes over all of them.
    """
    try:
        row = service.get_bot_session(db, session_id)
    except BotSessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    records, total, outcome_totals = service.list_bot_decisions_page(
        db, row, limit=limit, offset=offset
    )
    items = [
        BotTickDecisionRead(
            ticked_at=record.ticked_at,
            skipped=record.skipped,
            outcome_counts=record.outcome_counts,
            decisions=[BotTickDecisionItemRead(**item) for item in record.items],
        )
        for record in records
    ]
    return BotTickDecisionListResponse(items=items, total=total, outcome_totals=outcome_totals)


@router.get(
    "/sessions/{session_id}/orders", response_model=OrderListResponse, dependencies=[ReadBot]
)
def list_bot_orders(
    session_id: uuid.UUID,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrderListResponse:
    """One page of the bot's journaled orders, newest first (404 if unknown)."""
    try:
        service.get_bot_session(db, session_id)
    except BotSessionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    entries, total = tracking.list_owner_orders(
        db, owner_kind=OrderOwnerKind.BOT, owner_id=session_id, limit=limit, offset=offset
    )
    return OrderListResponse(
        items=[OrderEntryRead.model_validate(e) for e in entries], total=total
    )


def _add_ticks(a: service.TickResult, b: service.TickResult) -> service.TickResult:
    """Combine two owners' tick results (the market is open if either saw it open)."""
    return service.TickResult(
        market_open=a.market_open or b.market_open,
        processed=a.processed + b.processed,
        skipped=a.skipped + b.skipped,
        flattened=a.flattened + b.flattened,
        failed=a.failed + b.failed,
        reconciled=a.reconciled + b.reconciled,
    )


def _market_open(resolver: KeyResolver) -> bool:
    """The market clock read with the platform broker (closed when it has no keys)."""
    try:
        return bool(resolver.broker(PLATFORM).is_market_open())
    except Exception:  # noqa: BLE001 - only reported, never acted on
        return False


@router.post("/tick", response_model=BotTickResponse)
def run_tick(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    resolver: KeyResolverDep,
) -> BotTickResponse:
    """Flatten stopped sessions and advance every active bot session once.

    Cron-guarded and market-hours gated. Every call records its outcome (including
    market-closed no-ops and crashes) for the dashboard's tick health. Each owner's
    bots run on that owner's keys; an owner without Alpaca keys is skipped and listed
    in ``skipped_owners``, and one owner's failure never stops the others.
    """
    ran_at = datetime.now(UTC)
    jobs = OwnerJobs(resolver)
    try:
        owners = service.bot_owners(db)
        # With no bots at all, still report whether the market is open.
        result = service.TickResult(market_open=False if owners else _market_open(resolver))
        errors: list[str] = []
        for owner in owners:
            clients = jobs.clients(owner)
            if clients is None:
                continue
            try:
                owner_result = service.run_tick(
                    db,
                    broker=clients.broker,
                    market_data=clients.market_data(),
                    notifier=clients.notifier,
                    now=ran_at,
                    owner=owner,
                )
            except Exception as exc:  # one owner's crash must not stop the others
                db.rollback()
                logger.warning("tick: owner %s failed", owner, exc_info=True)
                message = str(exc) or type(exc).__name__
                jobs.skip(owner, f"tick failed: {message}")
                errors.append(message)
                continue
            result = _add_ticks(result, owner_result)
        # Bots the tick just finished flattening hand their cash back to the orchestrator
        # that deployed them (composed here so strategy_bots stays orchestrator-agnostic).
        orchestrator_service.settle_all_returned_capital(db)
    except Exception as exc:
        # The request session rolls back; record the crashed tick on its own so the
        # dashboard sees it, then let the cron see the 500 as before.
        db.rollback()
        service.record_failed_tick(
            ran_at=ran_at, error=str(exc) or type(exc).__name__, market_open=True
        )
        raise
    service.record_tick_run(
        db, ran_at=ran_at, result=result, error="; ".join(errors) or None
    )
    return BotTickResponse(
        market_open=result.market_open,
        processed=result.processed,
        skipped=result.skipped,
        flattened=result.flattened,
        failed=result.failed,
        reconciled=result.reconciled,
        skipped_owners=[SkippedOwnerRead.model_validate(e) for e in jobs.skipped],
    )


@router.post("/snapshot-daily", response_model=BotSnapshotResponse)
def run_snapshot_daily(
    _token: Annotated[None, Depends(require_valid_cron_token)],
    db: DbSession,
    resolver: KeyResolverDep,
) -> BotSnapshotResponse:
    """Reconcile bot orders, snapshot every active bot, then every orchestrator (cron-guarded).

    Reconciling first books fills that landed after the last tick of the session.

    Bots first, so each orchestrator's daily push can rank its bots by today's P&L. Both
    steps share one ``now`` so their snapshot dates match. Orchestrator-deployed bots
    send no push of their own; their orchestrator's daily push covers them.

    Each owner's bots are snapshotted with that owner's keys and pushes go through the
    owner's Pushover keys; an owner without Alpaca keys is skipped and listed in
    ``skipped_owners``.
    """
    now = datetime.now(UTC)
    jobs = OwnerJobs(resolver)
    snapshots = reconciled = 0
    for owner in service.bot_owners(db):
        clients = jobs.clients(owner)
        if clients is None:
            continue
        result = service.run_bot_snapshots(
            db, broker=clients.broker, notifier=clients.notifier, now=now, owner=owner
        )
        snapshots += result.snapshots
        reconciled += result.reconciled
    orchestrator_count = orchestrator_daily.run_orchestrator_daily(
        db, now=now, notifier_for=resolver.notifier
    )
    return BotSnapshotResponse(
        snapshots=snapshots,
        reconciled=reconciled,
        orchestrator_snapshots=orchestrator_count,
        skipped_owners=[SkippedOwnerRead.model_validate(e) for e in jobs.skipped],
    )
