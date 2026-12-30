"""Backtest runs: validation and creation, reads, cancel and delete.

Nothing here trades or calls Alpaca. A created run is only queued; the worker process
(:mod:`.worker`) downloads the bars and simulates.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, Result, case, delete, func, select, update
from sqlalchemy.orm import Session, defer

from cadence.assets.category import STOCK_UNIVERSE_LISTS, AssetList, UniverseKey
from cadence.assets.models import Asset
from cadence.assets.service import list_eligible_stocks
from cadence.backtests.calendar import MARKET_TIMEZONE, trading_days
from cadence.backtests.constants import (
    BARS_PER_DAY,
    EARLIEST_START,
    LIVE_STATUSES,
    MIN_SEGMENT_TRADING_DAYS,
    BacktestBarSize,
    BacktestKind,
    BacktestSegment,
    BacktestStatus,
)
from cadence.backtests.documents import (
    BacktestSettings,
    Comparison,
    Document,
    PresetSettings,
    Stock,
)
from cadence.backtests.errors import (
    BacktestNotFoundError,
    BacktestStateError,
    InvalidBacktestError,
)
from cadence.backtests.metrics import Costs, rank_key, split_trading_days
from cadence.backtests.models import BacktestResult, BacktestRun, BacktestTrade
from cadence.backtests.simulator import Sizing
from cadence.broker.models import AssetClass
from cadence.broker.symbols import to_alpaca_symbol
from cadence.config import settings
from cadence.credentials.constants import Provider
from cadence.credentials.service import KeySet
from cadence.strategy_bots import registry
from cadence.strategy_bots.constants import MarketDataFeed, SizingMethod
from cadence.strategy_bots.errors import UnknownPresetError
from cadence.strategy_bots.presets import get_preset


@dataclass(frozen=True)
class BacktestRequest:
    """What a user chose; ``tickers`` is ``None`` for every eligible stock of ``universe``."""

    preset_keys: Sequence[str]
    bar_sizes: Sequence[BacktestBarSize]
    tickers: Sequence[str] | None
    start: date
    end: date
    test_share: float
    initial_capital: float
    costs: Costs
    feed: MarketDataFeed
    universe: UniverseKey = UniverseKey.SP500


@dataclass(frozen=True)
class Combination:
    """One preset on one bar size, with both segments' results as far as they exist."""

    preset_key: str
    preset_name: str
    bar_size: BacktestBarSize
    selection: BacktestResult | None
    test: BacktestResult | None
    #: Difference to holding the same stocks, as a fraction (0.01 = one percentage point).
    selection_excess: float | None
    test_excess: float | None


@dataclass(frozen=True)
class StockSummary:
    """One stock's trades within a result; ``profit`` includes a position still open."""

    ticker: str
    closed_trades: int
    winners: int
    profit: float


def default_period(today: date) -> tuple[date, date]:
    """The last full calendar year."""
    return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)


def market_today() -> date:
    return datetime.now(MARKET_TIMEZONE).date()


# Creating ------------------------------------------------------------------------------
def create_run(
    session: Session,
    request: BacktestRequest,
    *,
    owner_user_id: uuid.UUID,
    keys: KeySet,
    today: date | None = None,
) -> BacktestRun:
    """Validate ``request`` and store it as a queued run (not committed)."""
    keys.require(Provider.ALPACA)
    run_settings = _frozen_settings(session, request, today or market_today())
    return queue_run(
        session,
        BacktestKind.BOTS,
        run_settings,
        owner_user_id=owner_user_id,
        simulations=len(run_settings.presets) * len(run_settings.bar_sizes),
    )


def queue_run(
    session: Session,
    kind: BacktestKind,
    run_settings: Document,
    *,
    owner_user_id: uuid.UUID,
    simulations: int,
) -> BacktestRun:
    """Store a validated run as queued (not committed)."""
    run = BacktestRun(
        owner_user_id=owner_user_id,
        kind=kind,
        status=BacktestStatus.QUEUED,
        combinations_total=simulations,
        settings=run_settings.model_dump(mode="json"),
    )
    session.add(run)
    session.flush()
    session.refresh(run)
    return run


def _frozen_settings(session: Session, request: BacktestRequest, today: date) -> BacktestSettings:
    presets = [_preset_settings(key) for key in dict.fromkeys(request.preset_keys)]
    bar_sizes = [size for size in BacktestBarSize if size in request.bar_sizes]
    if not presets or not bar_sizes:
        raise InvalidBacktestError("Choose at least one preset and one bar size")
    days = _validated_days(request, today)
    stocks = _stocks(session, request.tickers, request.universe)
    _check_work_limit(presets, bar_sizes, stocks, days)
    return BacktestSettings(
        presets=presets,
        bar_sizes=bar_sizes,
        stocks=stocks,
        start=request.start,
        end=request.end,
        test_share=request.test_share,
        initial_capital=request.initial_capital,
        costs=request.costs,
        feed=request.feed,
        sizing=Sizing(
            method=SizingMethod(settings.BOT_SIZING_METHOD),
            risk_pct=settings.BOT_RISK_PCT,
            atr_period=settings.BOT_ATR_PERIOD,
            atr_k=settings.BOT_ATR_K,
            max_position_pct=settings.BOT_MAX_POSITION_PCT,
            max_positions=settings.BOT_MAX_POSITIONS,
            cash_buffer_pct=settings.BOT_CASH_BUFFER_PCT,
        ),
    )


def _preset_settings(key: str) -> PresetSettings:
    try:
        preset = get_preset(key)
    except UnknownPresetError as exc:
        raise InvalidBacktestError(f"Unknown preset: {key}") from exc
    # Parsed, so that parameters the preset leaves to their defaults are stored as well.
    params = registry.get_strategy(preset.strategy_key).parse_params(dict(preset.strategy_params))
    return PresetSettings(
        key=preset.key,
        display_name=preset.display_name,
        strategy_key=preset.strategy_key,
        strategy_params=params.model_dump(mode="json"),
        take_profit_pct=preset.take_profit_pct,
        stop_loss_pct=preset.stop_loss_pct,
        drawdown_stop_pct=preset.drawdown_stop_pct,
    )


def _validated_days(request: BacktestRequest, today: date) -> list[date]:
    if request.start < EARLIEST_START:
        raise InvalidBacktestError(f"The period cannot start before {EARLIEST_START}")
    if request.end >= today:
        raise InvalidBacktestError("The period must end before today")
    days = trading_days(request.start, request.end)
    for name, part in zip(
        ("selection", "test"), split_trading_days(days, request.test_share), strict=True
    ):
        if len(part) < MIN_SEGMENT_TRADING_DAYS:
            raise InvalidBacktestError(
                f"The {name} period has {len(part)} trading days; "
                f"at least {MIN_SEGMENT_TRADING_DAYS} are needed"
            )
    return days


def eligible_stocks(
    session: Session, lists: Collection[AssetList] = STOCK_UNIVERSE_LISTS
) -> list[Stock]:
    """Every stock of these lists that is eligible now, by ticker."""
    assets = sorted(list_eligible_stocks(session, lists), key=lambda asset: asset.ticker)
    return [as_stock(asset) for asset in assets]


def _stocks(
    session: Session, tickers: Sequence[str] | None, universe: UniverseKey
) -> list[Stock]:
    lists = STOCK_UNIVERSE_LISTS if tickers is not None else (AssetList(universe.value),)
    eligible = {stock.ticker: stock for stock in eligible_stocks(session, lists)}
    if tickers is None:
        chosen: Collection[str] = eligible
    else:
        chosen = {ticker.strip().upper() for ticker in tickers}
        unknown = sorted(chosen - eligible.keys())
        if unknown:
            raise InvalidBacktestError(
                f"Not an eligible stock in the universe: {', '.join(unknown)}"
            )
    if not chosen:
        raise InvalidBacktestError("Choose at least one stock")
    return [eligible[ticker] for ticker in sorted(chosen)]


def as_stock(asset: Asset) -> Stock:
    symbol = asset.alpaca_symbol or to_alpaca_symbol(asset.ticker, AssetClass.EQUITY)
    return Stock(ticker=asset.ticker, symbol=symbol)


def _check_work_limit(
    presets: Sequence[PresetSettings],
    bar_sizes: Sequence[BacktestBarSize],
    stocks: Sequence[Stock],
    days: Sequence[date],
) -> None:
    size = len(presets) * len(stocks) * len(days) * sum(BARS_PER_DAY[size] for size in bar_sizes)
    limit = settings.BACKTEST_MAX_BAR_EVALUATIONS
    if size > limit:
        raise InvalidBacktestError(
            f"This run needs {size:,} bar evaluations; the limit is {limit:,}. "
            "Choose fewer presets, stocks or bar sizes, or a shorter period."
        )


# Reading -------------------------------------------------------------------------------
def get_run(
    session: Session, run_id: uuid.UUID, kind: BacktestKind | None = None
) -> BacktestRun:
    """The run; with ``kind``, a run of the other kind counts as not found."""
    run = session.get(BacktestRun, run_id)
    if run is None or (kind is not None and run.kind != kind):
        raise BacktestNotFoundError(f"Backtest {run_id} not found")
    return run


def list_runs(
    session: Session, *, owner_ids: Collection[uuid.UUID] | None, limit: int, offset: int
) -> tuple[list[BacktestRun], int]:
    """A page of runs, newest first, plus the total. ``owner_ids`` ``None`` = every owner."""
    query = select(BacktestRun)
    count = select(func.count()).select_from(BacktestRun)
    if owner_ids is not None:
        query = query.where(BacktestRun.owner_user_id.in_(owner_ids))
        count = count.where(BacktestRun.owner_user_id.in_(owner_ids))
    runs = session.execute(
        query.order_by(BacktestRun.created_at.desc(), BacktestRun.id).limit(limit).offset(offset)
    ).scalars()
    return list(runs), session.execute(count).scalar_one()


def combinations(
    session: Session, runs: Iterable[BacktestRun]
) -> dict[uuid.UUID, list[Combination]]:
    """Each bot run's combinations, best selection return first. Daily values stay unloaded."""
    runs = list(runs)
    results: dict[tuple[uuid.UUID, str, str, str], BacktestResult] = {
        (result.run_id, result.preset_key, result.bar_size, result.segment): result
        for result in session.execute(
            select(BacktestResult)
            .where(BacktestResult.run_id.in_([run.id for run in runs]))
            .options(defer(BacktestResult.daily_values))
        ).scalars()
    }
    ranked: dict[uuid.UUID, list[Combination]] = {}
    for run in runs:
        run_settings = BacktestSettings.model_validate(run.settings)
        hold_returns = _hold_returns(run)
        rows = []
        for preset in run_settings.presets:
            for bar_size in run_settings.bar_sizes:
                selection, test = (
                    results.get((run.id, preset.key, bar_size, segment))
                    for segment in (BacktestSegment.SELECTION, BacktestSegment.TEST)
                )
                rows.append(
                    Combination(
                        preset_key=preset.key,
                        preset_name=preset.display_name,
                        bar_size=bar_size,
                        selection=selection,
                        test=test,
                        selection_excess=_excess(selection, hold_returns),
                        test_excess=_excess(test, hold_returns),
                    )
                )
        rows.sort(key=lambda row: rank_key(row.selection.total_return if row.selection else None))
        ranked[run.id] = rows
    return ranked


def _hold_returns(run: BacktestRun) -> dict[tuple[str, str], float]:
    comparisons = [Comparison.model_validate(document) for document in run.buy_and_hold]
    return {
        (comparison.bar_size, comparison.segment): comparison.equal_weight.total_return
        for comparison in comparisons
        if comparison.equal_weight is not None
    }


def _excess(
    result: BacktestResult | None, hold_returns: dict[tuple[str, str], float]
) -> float | None:
    if result is None:
        return None
    hold = hold_returns.get((result.bar_size, result.segment))
    return None if hold is None else result.total_return - hold


def get_result(session: Session, run_id: uuid.UUID, result_id: uuid.UUID) -> BacktestResult:
    result = session.get(BacktestResult, result_id)
    if result is None or result.run_id != run_id:
        raise BacktestNotFoundError(f"Backtest result {result_id} not found")
    return result


def combination_results(session: Session, result: BacktestResult) -> list[BacktestResult]:
    """Both segments of the combination ``result`` belongs to, selection first."""
    rows = session.execute(
        select(BacktestResult).where(
            BacktestResult.run_id == result.run_id,
            BacktestResult.preset_key == result.preset_key,
            BacktestResult.bar_size == result.bar_size,
        )
    ).scalars()
    return sorted(rows, key=lambda row: list(BacktestSegment).index(BacktestSegment(row.segment)))


def stock_summaries(session: Session, result_id: uuid.UUID) -> list[StockSummary]:
    closed = BacktestTrade.exit_at.is_not(None)
    rows = session.execute(
        select(
            BacktestTrade.ticker,
            func.count(case((closed, 1))),
            func.count(case((closed & (BacktestTrade.profit > 0), 1))),
            func.sum(BacktestTrade.profit),
        )
        .where(BacktestTrade.result_id == result_id)
        .group_by(BacktestTrade.ticker)
        .order_by(BacktestTrade.ticker)
    )
    return [StockSummary(*row) for row in rows]


def list_trades(
    session: Session, result_id: uuid.UUID, *, ticker: str | None, limit: int, offset: int
) -> tuple[list[BacktestTrade], int]:
    """A page of a result's trades in entry order, plus the matching total."""
    conditions = [BacktestTrade.result_id == result_id]
    if ticker is not None:
        conditions.append(BacktestTrade.ticker == ticker.strip().upper())
    trades = session.execute(
        select(BacktestTrade)
        .where(*conditions)
        .order_by(BacktestTrade.entry_at, BacktestTrade.id)
        .limit(limit)
        .offset(offset)
    ).scalars()
    total = session.execute(
        select(func.count()).select_from(BacktestTrade).where(*conditions)
    ).scalar_one()
    return list(trades), total


# Changing ------------------------------------------------------------------------------
def update_live_run(session: Session, run_id: uuid.UUID, **values: Any) -> bool:
    """Update a run that has not ended; ``False`` when it has (or no longer exists).

    The status check is part of the statement, so a cancelled run is never overwritten by
    the process that was working on it.
    """
    result = session.execute(
        update(BacktestRun)
        .where(BacktestRun.id == run_id, BacktestRun.status.in_(LIVE_STATUSES))
        .values(**values)
    )
    return _changed_rows(result) == 1


def cancel_run(session: Session, run_id: uuid.UUID) -> BacktestRun:
    run = get_run(session, run_id)
    if not update_live_run(
        session, run_id, status=BacktestStatus.CANCELLED, step=None, finished_at=datetime.now(UTC)
    ):
        raise BacktestStateError("This backtest has already ended")
    session.refresh(run)
    return run


def delete_run(session: Session, run_id: uuid.UUID) -> None:
    """Delete an ended run with its results and trades; the price bars stay."""
    get_run(session, run_id)
    result = session.execute(
        delete(BacktestRun).where(
            BacktestRun.id == run_id, BacktestRun.status.not_in(LIVE_STATUSES)
        )
    )
    if _changed_rows(result) == 0:
        raise BacktestStateError("A backtest can be deleted once it has ended; cancel it first")


def fail_orphaned_runs(session: Session) -> int:
    """Mark every run a previous backend process left unfinished as failed."""
    result = session.execute(
        update(BacktestRun)
        .where(BacktestRun.status.in_(LIVE_STATUSES))
        .values(
            status=BacktestStatus.FAILED,
            step=None,
            error="interrupted by a restart",
            finished_at=datetime.now(UTC),
        )
    )
    session.commit()
    return _changed_rows(result)


def _changed_rows(result: Result[Any]) -> int:
    return cast("CursorResult[Any]", result).rowcount
