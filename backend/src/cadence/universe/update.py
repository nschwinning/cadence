"""One update of the universe: fill the sectors, move and mark stocks together, record it."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.ai_portfolio.scheduling import MARKET_TIMEZONE
from cadence.ai_portfolio.stock_removal import count_holders
from cadence.assets.category import AssetCategory, AssetMembership
from cadence.assets.errors import (
    DuplicateAssetError,
    MarketDataUnavailableError,
    UnknownTickerError,
    UnsupportedCategoryError,
    UntradeableTickerError,
)
from cadence.assets.fundamentals import FundamentalsProvider
from cadence.assets.market_data import MarketDataProvider
from cadence.assets.models import Asset
from cadence.assets.service import add_asset, delete_asset, list_assets, refresh_evaluation
from cadence.broker.base import Broker
from cadence.broker.symbols import symbol_key
from cadence.platform_settings.service import get_universe_target
from cadence.universe.index import BaselineIndex, IndexSource, IndexStock, check_lists
from cadence.universe.models import UniverseUpdate
from cadence.universe.plan import PlannedChange, SectorPlan, TrackedStock, UniversePlan, plan_update
from cadence.universe.service import list_stocks
from cadence.watchlist import service as watchlist_service
from cadence.watchlist.constants import UpdateStatus
from cadence.watchlist.models import ChangedStock

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UpdateSources:
    """What an update asks: the index, the market data, the platform's broker and filings."""

    index: IndexSource
    market_data: MarketDataProvider
    broker: Broker
    fundamentals: FundamentalsProvider


class MarketDataMissingError(Exception):
    """The provider answered for none of the stocks an update tried to add."""


class _Outcome(Enum):
    ADDED = auto()
    REJECTED = auto()
    NO_DATA = auto()


def load_index(source: IndexSource, *, now: datetime) -> BaselineIndex:
    """Load and check the index lists, or raise :class:`IndexUnavailableError`."""
    return check_lists(source.load(), today=now.astimezone(MARKET_TIMEZONE).date())


def plan_now(session: Session, index: BaselineIndex, target: int) -> UniversePlan:
    """What an update with this target would change now."""
    holders = count_holders(session)

    def tracked(assets: Sequence[Asset]) -> list[TrackedStock]:
        return [
            TrackedStock(
                asset_id=asset.id,
                ticker=asset.ticker,
                name=asset.name or asset.ticker,
                is_pinned=asset.is_pinned,
                holders=holders[symbol_key(asset.ticker)],
            )
            for asset in assets
        ]

    return plan_update(
        index,
        target,
        universe=tracked(list_stocks(session)),
        watchlist=tracked(watchlist_service.list_stocks(session, marked=False)),
        tracked_tickers=[asset.ticker for asset in list_assets(session, membership=None)],
    )


def start_update(session: Session, *, now: datetime) -> UniverseUpdate:
    """Record that an update has started; a target must be set."""
    target = get_universe_target(session)
    if target is None:
        raise ValueError("a universe update needs a target number of stocks")
    record = UniverseUpdate(
        started_at=now, status=UpdateStatus.RUNNING.value, target_stocks=target.stocks
    )
    session.add(record)
    session.commit()
    return record


def fail_update(session: Session, record: UniverseUpdate, error: str) -> None:
    record.status = UpdateStatus.FAILED.value
    record.error = error
    record.finished_at = datetime.now(record.started_at.tzinfo)
    session.commit()


def run_update(session: Session, record: UniverseUpdate, sources: UpdateSources) -> None:
    """Carry out a started update and store its result.

    Stocks are moved and marked only at the very end, so a failure removes and moves nothing.
    """
    try:
        index = load_index(sources.index, now=record.started_at)
        plan = plan_now(session, index, record.target_stocks)
        _fill_sectors(session, record, plan.sectors, sources)
        _evaluate_again(session, plan, sources)
        record.moved = _move(session, plan.moves)
        record.removed = _mark_for_removal(session, plan.removals, record.started_at)
        record.index_symbols = sorted(stock.symbol for stock in index.stocks.values())
        record.status = UpdateStatus.SUCCEEDED.value
        record.finished_at = datetime.now(record.started_at.tzinfo)
        session.commit()
    except Exception as exc:
        logger.exception("universe update failed")
        session.rollback()
        fail_update(session, record, str(exc) or type(exc).__name__)
        return
    logger.info(
        "universe update: %s added, %s removed, %s moved, target %s",
        len(record.added),
        len(record.removed),
        len(record.moved),
        record.target_stocks,
    )


def _fill_sectors(
    session: Session, record: UniverseUpdate, sectors: Sequence[SectorPlan], sources: UpdateSources
) -> None:
    outcomes = [
        outcome for sector in sectors for outcome in _fill(session, record, sector, sources)
    ]
    if outcomes and all(outcome is _Outcome.NO_DATA for outcome in outcomes):
        raise MarketDataMissingError(
            "The market data provider answered for none of the stocks to add."
        )


def _fill(
    session: Session, record: UniverseUpdate, sector: SectorPlan, sources: UpdateSources
) -> list[_Outcome]:
    """Fill the sector's places, largest first; a stock without data keeps its place open."""
    outcomes: list[_Outcome] = []
    companies: set[str] = set()
    for candidate in sector.candidates:
        if len(companies) == sector.missing:
            break
        if candidate.company_id in companies:
            continue
        outcome = _try_candidate(session, record, candidate, sector.addition_reason, sources)
        outcomes.append(outcome)
        if outcome is not _Outcome.REJECTED:
            companies.add(candidate.company_id)
    return outcomes


def _try_candidate(
    session: Session,
    record: UniverseUpdate,
    candidate: IndexStock,
    reason: str,
    sources: UpdateSources,
) -> _Outcome:
    try:
        asset = add_asset(
            session,
            # The market data provider writes share classes with a dash.
            candidate.symbol.replace(".", "-"),
            sources.market_data,
            sources.broker,
            allowed_categories={AssetCategory.STOCK},
            membership=AssetMembership.UNIVERSE,
            fundamentals=sources.fundamentals,
        )
    except (UnsupportedCategoryError, UntradeableTickerError) as exc:
        logger.info("universe update: %s is not added: %s", candidate.symbol, exc)
        return _Outcome.REJECTED
    except (DuplicateAssetError, MarketDataUnavailableError, UnknownTickerError) as exc:
        logger.warning("universe update: %s is not added now: %s", candidate.symbol, exc)
        return _Outcome.NO_DATA
    if not asset.is_eligible:
        failed = [
            criterion["name"]
            for criterion in asset.criteria_results
            if criterion["value"] is not None and not criterion["passed"]
        ]
        logger.info("universe update: %s is not added: fails %s", asset.ticker, failed or "no data")
        delete_asset(session, asset.id)
        return _Outcome.REJECTED if failed else _Outcome.NO_DATA
    record.added = [*record.added, _changed(asset, reason)]
    session.commit()
    return _Outcome.ADDED


def _evaluate_again(session: Session, plan: UniversePlan, sources: UpdateSources) -> None:
    """Refresh the stocks that move and those that failed a criterion so far."""
    moving = {move.stock.asset_id for move in plan.moves}
    removed = {removal.stock.asset_id for removal in plan.removals}
    stocks = [*watchlist_service.list_stocks(session, marked=False), *list_stocks(session)]
    for asset in stocks:
        is_failing_universe_stock = (
            asset.membership == AssetMembership.UNIVERSE.value
            and not asset.is_eligible
            and asset.id not in removed
        )
        if asset.id in moving or is_failing_universe_stock:
            refresh_evaluation(session, asset, sources.market_data, sources.broker)


def _move(session: Session, moves: Sequence[PlannedChange]) -> list[ChangedStock]:
    moved: list[ChangedStock] = []
    for asset, reason in _unchanged_stocks(session, moves, AssetMembership.WATCHLIST):
        asset.membership = AssetMembership.UNIVERSE.value
        moved.append(_changed(asset, reason))
    return moved


def _mark_for_removal(
    session: Session, removals: Sequence[PlannedChange], now: datetime
) -> list[ChangedStock]:
    removed: list[ChangedStock] = []
    for asset, reason in _unchanged_stocks(session, removals, AssetMembership.UNIVERSE):
        asset.removal_requested_at = now
        removed.append(_changed(asset, reason))
    return removed


def _unchanged_stocks(
    session: Session, changes: Sequence[PlannedChange], membership: AssetMembership
) -> list[tuple[Asset, str]]:
    """The planned stocks without those a user deleted, pinned or removed in the meantime."""
    reasons = {change.stock.asset_id: change.reason for change in changes}
    assets = session.scalars(
        select(Asset)
        .where(
            Asset.id.in_(reasons),
            Asset.membership == membership.value,
            Asset.removal_requested_at.is_(None),
            Asset.is_pinned.is_(False),
        )
        .order_by(Asset.ticker)
    )
    return [(asset, reasons[asset.id]) for asset in assets]


def _changed(asset: Asset, reason: str) -> ChangedStock:
    return ChangedStock(ticker=asset.ticker, name=asset.name or asset.ticker, reason=reason)
