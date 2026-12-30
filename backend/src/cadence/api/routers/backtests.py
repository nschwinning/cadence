"""HTTP API for backtests: start, follow, compare, cancel, delete and download.

Thin layer over :mod:`cadence.backtests`. A run is processed in the background: the
endpoint queues and commits it, then hands its id to the runner, so a client polls the
run until it has ended. Every route answers 404 while ``BACKTESTS_ENABLED`` is off.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from cadence.accounts.service import CurrentAccount, OwnerFilter
from cadence.api.keys import KeyResolverDep
from cadence.api.ownership import ActBacktest, ReadBacktest
from cadence.api.schemas import (
    BacktestCombinationRead,
    BacktestComparisonRead,
    BacktestCreateRequest,
    BacktestFiguresRead,
    BacktestListResponse,
    BacktestOptionsRead,
    BacktestResultRead,
    BacktestRunRead,
    BacktestRunSummaryRead,
    BacktestSegmentRead,
    BacktestSegmentResultRead,
    BacktestStockRead,
    BacktestTradeListResponse,
    BacktestTradeRead,
    DecisionCheckRead,
    IndicatorEffectRead,
    PortfolioBacktestCreateRequest,
    PortfolioBacktestOptionsRead,
    PortfolioBacktestResultRead,
    PortfolioBacktestRunRead,
    PortfolioBacktestSummaryRead,
    PortfolioSeriesRead,
    ScheduleFiguresRead,
)
from cadence.backtests import portfolio_service, service
from cadence.backtests.background import BacktestRunner, get_backtest_runner
from cadence.backtests.constants import (
    BARS_PER_DAY,
    DEFAULT_FEE_BPS,
    DEFAULT_INITIAL_CAPITAL,
    DEFAULT_SLIPPAGE_BPS,
    DEFAULT_TEST_SHARE,
    EARLIEST_START,
    PORTFOLIO_EARLIEST_STARTS,
    PORTFOLIO_MIN_CAPITAL,
    PORTFOLIO_RESULT_LIMITS,
    RESULT_LIMITS,
    SHOWN_SERIES,
    BacktestBarSize,
    BacktestKind,
    BacktestStatus,
)
from cadence.backtests.documents import BacktestSettings, Comparison, Coverage
from cadence.backtests.errors import (
    BacktestError,
    BacktestNotFoundError,
    BacktestStateError,
    InvalidBacktestError,
)
from cadence.backtests.metrics import Costs
from cadence.backtests.models import BacktestResult, BacktestRun
from cadence.backtests.portfolio_documents import PortfolioFigures, PortfolioSettings
from cadence.backtests.portfolio_figures import (
    decision_checks,
    indicator_effect,
    schedule_comparison,
)
from cadence.backtests.portfolio_report import build_portfolio_report
from cadence.backtests.report import build_report
from cadence.config import settings
from cadence.database import get_db
from cadence.strategy_bots.constants import MarketDataFeed


def _require_enabled() -> None:
    if not settings.BACKTESTS_ENABLED:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


router = APIRouter(
    prefix="/backtests", tags=["backtests"], dependencies=[Depends(_require_enabled)]
)

DbSession = Annotated[Session, Depends(get_db)]
RunnerDep = Annotated[BacktestRunner, Depends(get_backtest_runner)]

_STATUS_CODES: dict[type[BacktestError], int] = {
    BacktestNotFoundError: status.HTTP_404_NOT_FOUND,
    BacktestStateError: status.HTTP_409_CONFLICT,
    InvalidBacktestError: status.HTTP_422_UNPROCESSABLE_ENTITY,
}


def _http_error(exc: BacktestError) -> HTTPException:
    return HTTPException(status_code=_STATUS_CODES[type(exc)], detail=str(exc))


# Serialisation -------------------------------------------------------------------------
def _shared(run: BacktestRun, run_settings: BacktestSettings | PortfolioSettings) -> dict[str, Any]:
    """The fields both kinds of runs have."""
    return {
        "id": run.id,
        "owner_user_id": run.owner_user_id,
        "owner": run.owner,
        "status": BacktestStatus(run.status),
        "step": run.step,
        "combinations_done": run.combinations_done,
        "combinations_total": run.combinations_total,
        "error": run.error,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "start": run_settings.start,
        "end": run_settings.end,
        "stock_count": len(run_settings.stocks),
    }


def _portfolio_fields(run: BacktestRun, run_settings: PortfolioSettings) -> dict[str, Any]:
    return {**_shared(run, run_settings), "universe": run_settings.universe}


def _summary(run: BacktestRun, combinations: list[service.Combination]) -> BacktestRunSummaryRead:
    run_settings = BacktestSettings.model_validate(run.settings)
    best = combinations[0]
    return BacktestRunSummaryRead(
        **_shared(run, run_settings),
        bar_sizes=run_settings.bar_sizes,
        preset_names=[preset.display_name for preset in run_settings.presets],
        best=BacktestCombinationRead.model_validate(best) if best.selection else None,
    )


def _detail(db: Session, run: BacktestRun) -> BacktestRunRead:
    combinations = service.combinations(db, [run])[run.id]
    run_settings = BacktestSettings.model_validate(run.settings)
    return BacktestRunRead(
        **_summary(run, combinations).model_dump(),
        settings=run_settings,
        segments=[
            BacktestSegmentRead(segment=segment, first_day=first_day, last_day=last_day)
            for segment, (first_day, last_day) in run_settings.segments().items()
        ],
        coverage=[Coverage.model_validate(row) for row in run.coverage],
        comparisons=[
            BacktestComparisonRead.model_validate(Comparison.model_validate(row))
            for row in run.buy_and_hold
        ],
        combinations=[BacktestCombinationRead.model_validate(row) for row in combinations],
        limits=list(RESULT_LIMITS),
    )


def _portfolio_detail(db: Session, run: BacktestRun) -> PortfolioBacktestRunRead:
    run_settings = PortfolioSettings.model_validate(run.settings)
    # A cancelled run can hold the simulations it had finished; they are not a result.
    succeeded = run.status == BacktestStatus.SUCCEEDED
    return PortfolioBacktestRunRead(
        **_portfolio_fields(run, run_settings),
        settings=run_settings,
        coverage=[Coverage.model_validate(row) for row in run.coverage],
        result=_portfolio_result(db, run) if succeeded else None,
        limits=list(PORTFOLIO_RESULT_LIMITS),
    )


def _portfolio_result(db: Session, run: BacktestRun) -> PortfolioBacktestResultRead:
    results = portfolio_service.results(db, run.id)
    figures = {
        series: PortfolioFigures.model_validate(row.figures) for series, row in results.items()
    }
    return PortfolioBacktestResultRead(
        checks=[DecisionCheckRead.model_validate(row) for row in decision_checks(figures)],
        indicator_effect=IndicatorEffectRead.model_validate(indicator_effect(figures)),
        series=[
            PortfolioSeriesRead(
                series=series,
                figures=figures[series],
                daily_values=[(day, value) for day, value in results[series].daily_values],
            )
            for series in SHOWN_SERIES
            if series in figures
        ],
        schedules=[
            ScheduleFiguresRead.model_validate(row) for row in schedule_comparison(figures)
        ],
    )


def _segment_result(
    db: Session, run: BacktestRun, run_settings: BacktestSettings, result: BacktestResult
) -> BacktestSegmentResultRead:
    comparison = next(
        row
        for row in map(Comparison.model_validate, run.buy_and_hold)
        if (row.bar_size, row.segment) == (result.bar_size, result.segment)
    )
    equal_weight, market = comparison.equal_weight, comparison.market
    first_day, last_day = run_settings.segments()[comparison.segment]
    return BacktestSegmentResultRead(
        segment=comparison.segment,
        first_day=first_day,
        last_day=last_day,
        figures=BacktestFiguresRead.model_validate(result),
        excess=result.total_return - equal_weight.total_return if equal_weight else None,
        comparison=BacktestComparisonRead.model_validate(comparison),
        daily_values=[(day, value) for day, value in result.daily_values],
        equal_weight_values=equal_weight.daily_values if equal_weight else [],
        market_values=market.daily_values if market else [],
        stocks=[
            BacktestStockRead.model_validate(row)
            for row in service.stock_summaries(db, result.id)
        ],
    )


# Runs ----------------------------------------------------------------------------------
@router.post("", response_model=BacktestRunRead, status_code=status.HTTP_202_ACCEPTED)
def start_backtest(
    payload: BacktestCreateRequest,
    db: DbSession,
    account: CurrentAccount,
    resolver: KeyResolverDep,
    runner: RunnerDep,
) -> BacktestRunRead:
    """Queue a run. 409 without Alpaca keys, 422 when a rule or limit is broken."""
    request = service.BacktestRequest(
        preset_keys=payload.preset_keys,
        bar_sizes=payload.bar_sizes,
        tickers=payload.tickers,
        universe=payload.universe,
        start=payload.start,
        end=payload.end,
        test_share=payload.test_share,
        initial_capital=payload.initial_capital,
        costs=Costs(fee_bps=payload.fee_bps, slippage_bps=payload.slippage_bps),
        feed=payload.feed,
    )
    try:
        run = service.create_run(
            db, request, owner_user_id=account.user_id, keys=resolver.keys(account.user_id)
        )
    except InvalidBacktestError as exc:
        raise _http_error(exc) from exc
    db.commit()
    runner.submit(run.id)
    return _detail(db, run)


@router.get("", response_model=BacktestListResponse)
def list_backtests(
    db: DbSession,
    owner_ids: OwnerFilter,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BacktestListResponse:
    """Runs, newest first."""
    runs, total = service.list_runs(db, owner_ids=owner_ids, limit=limit, offset=offset)
    combinations = service.combinations(
        db, [run for run in runs if run.kind == BacktestKind.BOTS]
    )
    return BacktestListResponse(
        items=[
            _summary(run, combinations[run.id])
            if run.kind == BacktestKind.BOTS
            else PortfolioBacktestSummaryRead(
                **_portfolio_fields(run, PortfolioSettings.model_validate(run.settings))
            )
            for run in runs
        ],
        total=total,
    )


@router.get("/options", response_model=BacktestOptionsRead)
def get_backtest_options() -> BacktestOptionsRead:
    """Defaults and limits for the start forms."""
    today = service.market_today()
    start, end = service.default_period(today)
    portfolio = portfolio_service.default_request(today)
    return BacktestOptionsRead(
        start=start,
        end=end,
        initial_capital=DEFAULT_INITIAL_CAPITAL,
        test_share=DEFAULT_TEST_SHARE,
        fee_bps=DEFAULT_FEE_BPS,
        slippage_bps=DEFAULT_SLIPPAGE_BPS,
        feed=MarketDataFeed.IEX,
        earliest_start=EARLIEST_START,
        max_bar_evaluations=settings.BACKTEST_MAX_BAR_EVALUATIONS,
        bars_per_day=BARS_PER_DAY,
        portfolio=PortfolioBacktestOptionsRead(
            earliest_starts=PORTFOLIO_EARLIEST_STARTS,
            end=portfolio.end,
            initial_capital=portfolio.initial_capital,
            min_initial_capital=PORTFOLIO_MIN_CAPITAL,
            fee_bps=portfolio.costs.fee_bps,
            slippage_bps=portfolio.costs.slippage_bps,
            feed=portfolio.feed,
        ),
    )


@router.post(
    "/portfolio", response_model=PortfolioBacktestRunRead, status_code=status.HTTP_202_ACCEPTED
)
def start_portfolio_backtest(
    payload: PortfolioBacktestCreateRequest,
    db: DbSession,
    account: CurrentAccount,
    resolver: KeyResolverDep,
    runner: RunnerDep,
) -> PortfolioBacktestRunRead:
    """Queue a run of the portfolio rules. 409 without Alpaca keys, 422 when a limit is broken."""
    defaults = portfolio_service.default_request(service.market_today())
    request = portfolio_service.PortfolioRequest(
        universe=payload.universe,
        start=payload.start or PORTFOLIO_EARLIEST_STARTS[payload.feed],
        end=payload.end or defaults.end,
        initial_capital=payload.initial_capital,
        costs=Costs(fee_bps=payload.fee_bps, slippage_bps=payload.slippage_bps),
        feed=payload.feed,
    )
    try:
        run = portfolio_service.create_run(
            db, request, owner_user_id=account.user_id, keys=resolver.keys(account.user_id)
        )
    except InvalidBacktestError as exc:
        raise _http_error(exc) from exc
    db.commit()
    runner.submit(run.id)
    return _portfolio_detail(db, run)


@router.get(
    "/portfolio/{run_id}", response_model=PortfolioBacktestRunRead, dependencies=[ReadBacktest]
)
def get_portfolio_backtest(run_id: uuid.UUID, db: DbSession) -> PortfolioBacktestRunRead:
    """One portfolio run with its settings, coverage and, once succeeded, its result."""
    try:
        return _portfolio_detail(db, service.get_run(db, run_id, BacktestKind.PORTFOLIO))
    except BacktestNotFoundError as exc:
        raise _http_error(exc) from exc


@router.get("/{run_id}", response_model=BacktestRunRead, dependencies=[ReadBacktest])
def get_backtest(run_id: uuid.UUID, db: DbSession) -> BacktestRunRead:
    """One bot run with its settings, coverage and ranked combinations."""
    try:
        return _detail(db, service.get_run(db, run_id, BacktestKind.BOTS))
    except BacktestNotFoundError as exc:
        raise _http_error(exc) from exc


@router.post("/{run_id}/cancel", dependencies=[ActBacktest])
def cancel_backtest(
    run_id: uuid.UUID, db: DbSession, runner: RunnerDep
) -> BacktestRunRead | PortfolioBacktestRunRead:
    """Cancel a queued or running run. 409 once it has ended."""
    try:
        run = service.cancel_run(db, run_id)
    except (BacktestNotFoundError, BacktestStateError) as exc:
        raise _http_error(exc) from exc
    db.commit()
    runner.cancel(run_id)
    return _detail(db, run) if run.kind == BacktestKind.BOTS else _portfolio_detail(db, run)


@router.delete(
    "/{run_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[ActBacktest]
)
def delete_backtest(run_id: uuid.UUID, db: DbSession) -> None:
    """Delete an ended run with its results and trades. 409 while it is live."""
    try:
        service.delete_run(db, run_id)
    except (BacktestNotFoundError, BacktestStateError) as exc:
        raise _http_error(exc) from exc
    db.commit()


# Results -------------------------------------------------------------------------------
@router.get(
    "/{run_id}/results/{result_id}",
    response_model=BacktestResultRead,
    dependencies=[ReadBacktest],
)
def get_backtest_result(
    run_id: uuid.UUID, result_id: uuid.UUID, db: DbSession
) -> BacktestResultRead:
    """The combination a result belongs to, with both segments and their daily values."""
    try:
        run = service.get_run(db, run_id, BacktestKind.BOTS)
        result = service.get_result(db, run_id, result_id)
    except BacktestNotFoundError as exc:
        raise _http_error(exc) from exc
    run_settings = BacktestSettings.model_validate(run.settings)
    preset = next(row for row in run_settings.presets if row.key == result.preset_key)
    return BacktestResultRead(
        run_id=run.id,
        preset_key=preset.key,
        preset_name=preset.display_name,
        bar_size=BacktestBarSize(result.bar_size),
        initial_capital=run_settings.initial_capital,
        segments=[
            _segment_result(db, run, run_settings, row)
            for row in service.combination_results(db, result)
        ],
    )


@router.get(
    "/{run_id}/results/{result_id}/trades",
    response_model=BacktestTradeListResponse,
    dependencies=[ReadBacktest],
)
def list_backtest_trades(
    run_id: uuid.UUID,
    result_id: uuid.UUID,
    db: DbSession,
    ticker: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BacktestTradeListResponse:
    """One segment result's trades in entry order, optionally of one stock."""
    try:
        service.get_result(db, run_id, result_id)
    except BacktestNotFoundError as exc:
        raise _http_error(exc) from exc
    trades, total = service.list_trades(db, result_id, ticker=ticker, limit=limit, offset=offset)
    return BacktestTradeListResponse(
        items=[BacktestTradeRead.model_validate(trade) for trade in trades], total=total
    )


@router.get(
    "/{run_id}/report",
    response_class=Response,
    responses={200: {"content": {"application/zip": {}}}},
    dependencies=[ReadBacktest],
)
def download_backtest_report(run_id: uuid.UUID, db: DbSession) -> Response:
    """The run as a ZIP of a readable summary, its settings and CSV files. 409 unless succeeded."""
    try:
        run = service.get_run(db, run_id)
        build = build_report if run.kind == BacktestKind.BOTS else build_portfolio_report
        content = build(db, run)
    except (BacktestNotFoundError, BacktestStateError) as exc:
        raise _http_error(exc) from exc
    name = f"backtest-{run.created_at:%Y-%m-%d}-{str(run.id)[:8]}.zip"
    return Response(
        content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
