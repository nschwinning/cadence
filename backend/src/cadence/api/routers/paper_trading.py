"""Paper-trading resource router. Mounted under ``/api/v1``.

Trade/run/position writes happen via the ai_portfolio flow; this router exposes
the session reads (listing plus a session's trades, run history, and closed
positions) and the session archive/unarchive actions.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from cadence.accounts.lookups import session_owner_id
from cadence.accounts.service import CurrentAccount, OwnerFilter, owner_name
from cadence.api.keys import (
    KeyResolverDep,
    get_session_broker,
    get_session_read_broker,
    read_broker,
)
from cadence.api.ownership import ActSession, ReadSession, session_owner
from cadence.api.schemas import (
    BenchmarkCatalogEntry,
    ClosedPositionListResponse,
    ClosedPositionRead,
    ModelCatalogEntry,
    ModelMigrateRequest,
    ModelMigrateResponse,
    OrderEntryRead,
    OrderListResponse,
    PaperTradeListResponse,
    PaperTradeRead,
    PaperTradeReconcileRead,
    PaperTradingSessionKpisRead,
    PaperTradingSessionListResponse,
    PaperTradingSessionRead,
    SessionBenchmarkChangeRequest,
    SessionCapitalIncreaseRequest,
    SessionChurnControlChangeRequest,
    SessionModelChangeRequest,
    SessionRunListResponse,
    SessionRunRead,
    SessionScopeChangeRequest,
    SessionSectorPerformanceRead,
    SessionValueComparisonResponse,
    SessionValueComparisonSeries,
    SessionValueHistoryResponse,
    SessionValueSnapshotRead,
)
from cadence.bot_orchestrator import service as orchestrator_service
from cadence.broker import ConnectionError as BrokerConnectionError
from cadence.broker.base import Broker
from cadence.database import get_db
from cadence.orders import tracking
from cadence.orders.models import OrderOwnerKind
from cadence.paper_trading import service
from cadence.paper_trading.constants import (
    AI_MODEL_DISPLAY_NAMES,
    BENCHMARK_DISPLAY_NAMES,
    RETIRED_AI_MODELS,
    AIModel,
    Benchmark,
    SessionStatus,
)
from cadence.paper_trading.errors import (
    InvalidAssetScopeError,
    InvalidBenchmarkError,
    InvalidCapitalChangeError,
    InvalidModelError,
    SessionArchivedError,
    SessionNotArchivableError,
    SessionNotFoundError,
)
from cadence.paper_trading.models import PaperTradingSession

router = APIRouter(prefix="/paper-trading", tags=["paper-trading"])

DbSession = Annotated[Session, Depends(get_db)]
#: The session owner's broker: strict for actions (409 without keys), degrading for reads.
SessionBrokerDep = Annotated[Broker, Depends(get_session_broker)]
SessionReadBrokerDep = Annotated[Broker, Depends(get_session_read_broker)]


@router.get("/sessions", response_model=PaperTradingSessionListResponse)
def list_sessions(
    db: DbSession,
    resolver: KeyResolverDep,
    owner_ids: OwnerFilter,
    status_filter: Annotated[
        SessionStatus | None,
        Query(alias="status", description="Filter by session status"),
    ] = None,
    include_archived: Annotated[
        bool,
        Query(description="Include archived sessions in the result"),
    ] = False,
    limit: int = 50,
) -> PaperTradingSessionListResponse:
    """Return paper-trading sessions, most recently updated first.

    Each session is marked to market at request time, so its ``current_value``,
    ``realised_pnl``, and ``unrealised_pnl`` reflect current quotes rather than the
    last stored snapshot.
    """
    items = [
        _session_read(db, read_broker(resolver, session_owner_id(db, row.id)), row)
        for row in service.list_sessions(
            db,
            status=status_filter,
            include_archived=include_archived,
            limit=limit,
            owner_ids=owner_ids,
        )
    ]
    total = service.count_sessions(
        db, status=status_filter, include_archived=include_archived, owner_ids=owner_ids
    )
    return PaperTradingSessionListResponse(items=items, total=total)


@router.get(
    "/sessions/value-history-comparison",
    response_model=SessionValueComparisonResponse,
)
def list_sessions_value_comparison(
    db: DbSession,
    owner_ids: OwnerFilter,
) -> SessionValueComparisonResponse:
    """Return every non-archived session with its value points, for comparison.

    Registered before the ``/sessions/{session_id}/...`` routes so the literal
    ``value-history-comparison`` segment is never parsed as a session id.
    """
    return SessionValueComparisonResponse(
        sessions=[
            SessionValueComparisonSeries.model_validate(series)
            for series in service.list_sessions_value_comparison(db, owner_ids=owner_ids)
        ]
    )


def _require_session(db: Session, session_id: uuid.UUID) -> None:
    """Raise 404 if the session does not exist."""
    try:
        service.get_session(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


def _session_read(
    db: Session, broker: Broker, row: PaperTradingSession
) -> PaperTradingSessionRead:
    """Build a session read, marking its live money triple to market.

    Computes the ``(current_value, realised_pnl, unrealised_pnl)`` triple from
    current quotes (all-time basis) via ``session_pnl_triple`` and assigns it onto
    the validated read, so every session the client sees carries live figures rather
    than a stale stored valuation. A quote the broker cannot price falls back to the
    position's average cost inside ``compute_session_value`` rather than failing.
    """
    read = PaperTradingSessionRead.model_validate(row)
    read.owner_user_id = session_owner(db, row.id)
    if read.owner_user_id is not None:
        read.owner = owner_name(db, read.owner_user_id)
    triple = service.session_pnl_triple(db, session_id=row.id, broker=broker)
    read.current_value = triple.current_value
    read.realised_pnl = triple.realised_pnl
    read.unrealised_pnl = triple.unrealised_pnl
    read.holdings = [
        position.ticker for position in service.list_open_positions(db, row.id)
    ]
    return read


@router.post(
    "/sessions/{session_id}/archive", response_model=PaperTradingSessionRead,
    dependencies=[ActSession],
)
def archive_session(
    session_id: uuid.UUID, db: DbSession, broker: SessionReadBrokerDep
) -> PaperTradingSessionRead:
    """Soft-archive a stopped session (409 if it is not stopped)."""
    try:
        row = service.archive_session(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except SessionNotArchivableError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return _session_read(db, broker, row)


@router.post(
    "/sessions/{session_id}/unarchive", response_model=PaperTradingSessionRead,
    dependencies=[ActSession],
)
def unarchive_session(
    session_id: uuid.UUID, db: DbSession, broker: SessionReadBrokerDep
) -> PaperTradingSessionRead:
    """Restore an archived session to the default listing."""
    try:
        row = service.unarchive_session(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return _session_read(db, broker, row)


@router.post(
    "/sessions/{session_id}/reconcile", response_model=PaperTradeReconcileRead,
    dependencies=[ActSession],
)
def reconcile_session(
    session_id: uuid.UUID, db: DbSession, broker: SessionBrokerDep
) -> PaperTradeReconcileRead:
    """Reconcile a session's non-terminal orders against the broker (404 if unknown).

    Returns the reconciliation counts plus the session's refreshed trades so the
    client can render the updated statuses in one round-trip.
    """
    try:
        result = service.reconcile_session_orders(db, broker, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    trades = [
        PaperTradeRead.model_validate(row)
        for row in service.get_session_trades(db, session_id)
    ]
    return PaperTradeReconcileRead(
        trades_seen=result.trades_seen,
        trades_reconciled=result.trades_reconciled,
        trades_filled=result.trades_filled,
        trades_basis_corrected=result.trades_basis_corrected,
        trades=trades,
    )


@router.get(
    "/sessions/{session_id}/trades", response_model=PaperTradeListResponse,
    dependencies=[ReadSession],
)
def list_session_trades(
    session_id: uuid.UUID,
    db: DbSession,
    limit: int = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaperTradeListResponse:
    """Return a session's trades, most recent first."""
    _require_session(db, session_id)
    items = [
        PaperTradeRead.model_validate(row)
        for row in service.get_session_trades(
            db, session_id, limit=limit, offset=offset
        )
    ]
    total = service.count_session_trades(db, session_id)
    return PaperTradeListResponse(items=items, total=total)


@router.get(
    "/sessions/{session_id}/orders", response_model=OrderListResponse,
    dependencies=[ReadSession],
)
def list_session_orders(
    session_id: uuid.UUID,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrderListResponse:
    """One page of the AI portfolio's journaled orders, newest first."""
    _require_session(db, session_id)
    entries, total = tracking.list_owner_orders(
        db,
        owner_kind=OrderOwnerKind.AI_SESSION,
        owner_id=session_id,
        limit=limit,
        offset=offset,
    )
    return OrderListResponse(
        items=[OrderEntryRead.model_validate(e) for e in entries], total=total
    )


@router.get("/sessions/{session_id}/runs", response_model=SessionRunListResponse, dependencies=[ReadSession])
def list_session_runs(
    session_id: uuid.UUID,
    db: DbSession,
    limit: int = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SessionRunListResponse:
    """Return a session's run history, most recent first."""
    _require_session(db, session_id)
    items = [
        SessionRunRead.model_validate(row)
        for row in service.get_session_runs(
            db, session_id, limit=limit, offset=offset
        )
    ]
    total = service.count_session_runs(db, session_id)
    return SessionRunListResponse(items=items, total=total)


@router.get(
    "/sessions/{session_id}/positions",
    response_model=ClosedPositionListResponse,
    dependencies=[ReadSession],
)
def list_session_positions(
    session_id: uuid.UUID,
    db: DbSession,
    limit: int = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ClosedPositionListResponse:
    """Return a session's closed positions, most recently exited first."""
    _require_session(db, session_id)
    items = [
        ClosedPositionRead.model_validate(row)
        for row in service.get_closed_positions(
            db, session_id, limit=limit, offset=offset
        )
    ]
    total = service.count_closed_positions(db, session_id)
    return ClosedPositionListResponse(items=items, total=total)


@router.get(
    "/sessions/{session_id}/kpis",
    response_model=PaperTradingSessionKpisRead,
    dependencies=[ReadSession],
)
def get_session_kpis(
    session_id: uuid.UUID, db: DbSession, broker: SessionReadBrokerDep
) -> PaperTradingSessionKpisRead:
    """Return a session's live performance KPIs (404 if unknown).

    Marks the session's open positions to market via the broker on each call, so
    the current value and unrealised P&L reflect current quotes rather than the
    last stored snapshot.
    """
    try:
        kpis = service.session_kpis(db, session_id=session_id, broker=broker)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return PaperTradingSessionKpisRead(
        current_value=kpis.current_value,
        unallocated_cash=kpis.unallocated_cash,
        realised_pnl=kpis.realised_pnl,
        unrealised_pnl=kpis.unrealised_pnl,
        total_fees=kpis.total_fees,
        daily_avg_orders=kpis.daily_avg_orders,
        total_return=kpis.total_return,
        total_return_pct=kpis.total_return_pct,
        sharpe_ratio=kpis.sharpe_ratio,
        benchmark=kpis.benchmark,
        benchmark_return_pct=kpis.benchmark_return_pct,
        excess_return_pct=kpis.excess_return_pct,
        excess_return=kpis.excess_return,
        max_drawdown=kpis.max_drawdown,
        win_rate=kpis.win_rate,
        average_win=kpis.average_win,
        average_loss=kpis.average_loss,
        best_trade=kpis.best_trade,
        worst_trade=kpis.worst_trade,
        ai_cost_usd=kpis.ai_cost_usd,
    )


@router.get(
    "/sessions/{session_id}/sector-performance",
    response_model=SessionSectorPerformanceRead,
    dependencies=[ReadSession],
)
def get_session_sector_performance(
    session_id: uuid.UUID, db: DbSession, broker: SessionReadBrokerDep
) -> SessionSectorPerformanceRead:
    """Return the session's P&L attributed by sector and category (404 if unknown).

    Marks open positions to market and joins open + closed positions to the asset
    catalogue, so each sector/category group's realised, unrealised and total P&L,
    market value, and return reflect current quotes rather than a stored snapshot.
    """
    try:
        result = service.session_sector_performance(
            db, session_id=session_id, broker=broker
        )
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return SessionSectorPerformanceRead.model_validate(
        {"by_sector": result.by_sector, "by_category": result.by_category}
    )


@router.get(
    "/sessions/{session_id}/value-history",
    response_model=SessionValueHistoryResponse,
    dependencies=[ReadSession],
)
def list_session_value_history(
    session_id: uuid.UUID,
    db: DbSession,
) -> SessionValueHistoryResponse:
    """Return a session's daily value snapshots (with benchmark), oldest first."""
    _require_session(db, session_id)
    items = [
        SessionValueSnapshotRead.model_validate(point.snapshot).model_copy(
            update={"benchmark_value": point.benchmark_value}
        )
        for point in service.list_value_history(db, session_id=session_id)
    ]
    return SessionValueHistoryResponse(items=items, total=len(items))


@router.get("/benchmarks", response_model=list[BenchmarkCatalogEntry])
def list_benchmarks() -> list[BenchmarkCatalogEntry]:
    """Return the fixed benchmark catalog as ``[{id, name}]``."""
    return [
        BenchmarkCatalogEntry(id=member.value, name=BENCHMARK_DISPLAY_NAMES[member])
        for member in Benchmark
    ]


@router.get("/models", response_model=list[ModelCatalogEntry])
def list_models() -> list[ModelCatalogEntry]:
    """Return the fixed AI model catalog as ``[{id, name}]``."""
    return [
        ModelCatalogEntry(
            id=member.value,
            name=AI_MODEL_DISPLAY_NAMES[member],
            retired=member in RETIRED_AI_MODELS,
        )
        for member in AIModel
    ]


@router.post("/models/migrate", response_model=ModelMigrateResponse)
def migrate_models(
    payload: ModelMigrateRequest, db: DbSession, account: CurrentAccount
) -> ModelMigrateResponse:
    """Move all of the caller's active sessions and orchestrators between models (422 if invalid)."""
    owner_ids = {account.user_id}
    try:
        ids = service.migrate_session_models(
            db,
            from_model=payload.from_model,
            to_model=payload.to_model,
            owner_ids=owner_ids,
            commit=False,
        )
        orchestrator_ids = orchestrator_service.migrate_orchestrator_models(
            db,
            from_model=payload.from_model,
            to_model=payload.to_model,
            owner_ids=owner_ids,
        )
    except InvalidModelError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    db.commit()
    return ModelMigrateResponse(
        migrated_session_ids=ids, migrated_orchestrator_ids=orchestrator_ids
    )


@router.put(
    "/sessions/{session_id}/model",
    response_model=PaperTradingSessionRead,
    dependencies=[ActSession],
)
def change_session_model(
    session_id: uuid.UUID,
    payload: SessionModelChangeRequest,
    db: DbSession,
    broker: SessionReadBrokerDep,
) -> PaperTradingSessionRead:
    """Switch a session's AI model (404 unknown, 422 invalid/retired, 409 archived)."""
    try:
        row = service.change_session_model(db, session_id=session_id, model=payload.model)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SessionArchivedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except InvalidModelError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return _session_read(db, broker, row)


@router.put(
    "/sessions/{session_id}/benchmark",
    response_model=PaperTradingSessionRead,
    dependencies=[ActSession],
)
def change_session_benchmark(
    session_id: uuid.UUID,
    payload: SessionBenchmarkChangeRequest,
    db: DbSession,
    broker: SessionReadBrokerDep,
) -> PaperTradingSessionRead:
    """Switch a session's benchmark (404 unknown session, 422 invalid id)."""
    try:
        row = service.change_session_benchmark(
            db, session_id=session_id, benchmark=payload.benchmark
        )
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except InvalidBenchmarkError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return _session_read(db, broker, row)


@router.put(
    "/sessions/{session_id}/churn-control",
    response_model=PaperTradingSessionRead,
    dependencies=[ActSession],
)
def change_session_churn_control(
    session_id: uuid.UUID,
    payload: SessionChurnControlChangeRequest,
    db: DbSession,
    broker: SessionReadBrokerDep,
) -> PaperTradingSessionRead:
    """Change a session's churn-control settings (404 unknown, 422 invalid)."""
    try:
        row = service.change_session_churn_control(
            db,
            session_id=session_id,
            enabled=payload.enabled,
            min_trade_usd=payload.min_trade_usd,
            drift_band_pct=payload.drift_band_pct,
            min_holding_days=payload.min_holding_days,
        )
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return _session_read(db, broker, row)


@router.put(
    "/sessions/{session_id}/scope",
    response_model=PaperTradingSessionRead,
    dependencies=[ActSession],
)
def change_session_scope(
    session_id: uuid.UUID,
    payload: SessionScopeChangeRequest,
    db: DbSession,
    broker: SessionBrokerDep,
) -> PaperTradingSessionRead:
    """Change a session's asset scope, liquidating now-out-of-scope holdings.

    404 unknown session, 422 unsupported scope. A narrowing sells the held
    positions the new scope excludes through the broker; an unconfigured/unreachable
    broker surfaces as 503 via the app-level ``ConnectionError`` handler, leaving the
    scope unchanged.
    """
    try:
        row = service.change_session_scope(
            db, session_id=session_id, scope=payload.asset_types, broker=broker
        )
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except InvalidAssetScopeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except BrokerConnectionError as exc:
        # A narrowing needs the broker to liquidate; an unconfigured/unreachable
        # broker fails the request rather than persisting an un-liquidated scope.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc) or "Brokerage is unavailable",
        ) from exc
    return _session_read(db, broker, row)


@router.post(
    "/sessions/{session_id}/capital",
    response_model=PaperTradingSessionRead,
    dependencies=[ActSession],
)
def increase_session_capital(
    session_id: uuid.UUID,
    payload: SessionCapitalIncreaseRequest,
    db: DbSession,
    broker: SessionBrokerDep,
) -> PaperTradingSessionRead:
    """Increase a session's capital by a positive amount (increase-only).

    Records the contribution in the capital-events ledger and raises the session's
    contributed capital; the added cash becomes investable and is deployed by the
    next scheduled rebalance. 404 unknown session, 422 for a non-positive amount.
    """
    try:
        row = service.increase_session_capital(
            db, session_id=session_id, amount=payload.amount
        )
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except InvalidCapitalChangeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return _session_read(db, broker, row)
