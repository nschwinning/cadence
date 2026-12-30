"""One update of a universe: fill the sectors, move and mark stocks together, record it."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.ai_portfolio.scheduling import MARKET_TIMEZONE
from cadence.ai_portfolio.stock_removal import count_sellers
from cadence.assets.category import AssetCategory, AssetList, UniverseKey
from cadence.assets.errors import (
    DuplicateAssetError,
    MarketDataUnavailableError,
    UnknownTickerError,
    UnsupportedCategoryError,
    UntradeableTickerError,
)
from cadence.assets.fundamentals import FundamentalsProvider
from cadence.assets.lists import entry_of
from cadence.assets.market_data import MarketDataProvider
from cadence.assets.models import Asset, AssetListEntry
from cadence.assets.service import add_asset, delete_asset, refresh_evaluation
from cadence.broker.base import Broker
from cadence.broker.symbols import symbol_key
from cadence.platform_settings.service import get_universe_target
from cadence.universe.constants import UNIVERSES, Universe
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


def load_index(source: IndexSource, universe: Universe, *, now: datetime) -> BaselineIndex:
    """Load and check the lists of the universe's index, or raise :class:`IndexUnavailableError`."""
    return check_lists(source.load(universe), universe, today=now.astimezone(MARKET_TIMEZONE).date())


def plan_now(
    session: Session, universe: UniverseKey, index: BaselineIndex, target: int
) -> UniversePlan:
    """What an update with this target would change now.

    Only the S&P 500 is the watchlist's reference index: no other universe takes its stocks.
    """
    own_list = AssetList(universe.value)
    takes_watchlist_stocks = universe is UniverseKey.SP500
    unavailable = [own_list, AssetList.WATCHLIST] if takes_watchlist_stocks else [own_list]
    return plan_update(
        index,
        target,
        universe=_tracked(
            list_stocks(session, universe), own_list, count_sellers(session, own_list)
        ),
        watchlist=(
            _tracked(
                watchlist_service.list_stocks(session, marked=False),
                AssetList.WATCHLIST,
                count_sellers(session, AssetList.WATCHLIST, joins=own_list),
            )
            if takes_watchlist_stocks
            else []
        ),
        tracked_tickers=list(
            session.scalars(
                select(Asset.ticker)
                .join(AssetListEntry)
                .where(AssetListEntry.list.in_([asset_list.value for asset_list in unavailable]))
            )
        ),
    )


def _tracked(
    assets: Sequence[Asset], asset_list: AssetList, sellers: Mapping[str, int]
) -> list[TrackedStock]:
    return [
        TrackedStock(
            asset_id=asset.id,
            ticker=asset.ticker,
            name=asset.name or asset.ticker,
            is_pinned=(entry := entry_of(asset, asset_list)) is not None and entry.is_pinned,
            sellers=sellers.get(symbol_key(asset.ticker), 0),
        )
        for asset in assets
    ]


def start_update(session: Session, universe: UniverseKey, *, now: datetime) -> UniverseUpdate:
    """Record that an update has started; the universe must have a target."""
    target = get_universe_target(session, universe)
    if target is None:
        raise ValueError("a universe update needs a target number of stocks")
    record = UniverseUpdate(
        universe=universe.value,
        started_at=now,
        status=UpdateStatus.RUNNING.value,
        target_stocks=target.stocks,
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
    universe = UNIVERSES[UniverseKey(record.universe)]
    try:
        index = load_index(sources.index, universe, now=record.started_at)
        plan = plan_now(session, universe.key, index, record.target_stocks)
        _fill_sectors(session, record, plan.sectors, sources)
        _evaluate_again(session, universe.key, plan, sources)
        record.moved = _move(session, plan.moves, record.started_at)
        record.removed = _mark_for_removal(
            session, universe.key, plan.removals, record.started_at
        )
        record.index_symbols = sorted(stock.symbol for stock in index.stocks.values())
        record.status = UpdateStatus.SUCCEEDED.value
        record.finished_at = datetime.now(record.started_at.tzinfo)
        session.commit()
    except Exception as exc:
        logger.exception("%s universe update failed", universe.name)
        session.rollback()
        fail_update(session, record, str(exc) or type(exc).__name__)
        return
    logger.info(
        "%s universe update: %s added, %s removed, %s moved, target %s",
        universe.name,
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
    name = UNIVERSES[UniverseKey(record.universe)].name
    asset_list = AssetList(record.universe)
    try:
        asset = add_asset(
            session,
            # The market data provider writes share classes with a dash.
            candidate.symbol.replace(".", "-"),
            sources.market_data,
            sources.broker,
            allowed_categories={AssetCategory.STOCK},
            asset_list=asset_list,
            fundamentals=sources.fundamentals,
        )
    except (UnsupportedCategoryError, UntradeableTickerError) as exc:
        logger.info("%s universe update: %s is not added: %s", name, candidate.symbol, exc)
        return _Outcome.REJECTED
    except (DuplicateAssetError, MarketDataUnavailableError, UnknownTickerError) as exc:
        logger.warning("%s universe update: %s is not added now: %s", name, candidate.symbol, exc)
        return _Outcome.NO_DATA
    was_stored = len(asset.lists) > 1
    if was_stored:
        evaluation = refresh_evaluation(session, asset, sources.market_data, sources.broker)
        if not evaluation.is_tradable:
            logger.info("%s universe update: %s is not added: not tradable", name, asset.ticker)
            delete_asset(session, asset.id, asset_list)
            return _Outcome.REJECTED
    if not asset.is_eligible:
        failed = [
            criterion["name"]
            for criterion in asset.criteria_results
            if criterion["value"] is not None and not criterion["passed"]
        ]
        logger.info(
            "%s universe update: %s is not added: fails %s", name, asset.ticker, failed or "no data"
        )
        delete_asset(session, asset.id, asset_list)
        return _Outcome.REJECTED if failed else _Outcome.NO_DATA
    record.added = [*record.added, _changed(asset, reason)]
    session.commit()
    return _Outcome.ADDED


def _evaluate_again(
    session: Session, universe: UniverseKey, plan: UniversePlan, sources: UpdateSources
) -> None:
    """Refresh the stocks that move and those that failed a criterion so far."""
    moving = {move.stock.asset_id for move in plan.moves}
    removed = {removal.stock.asset_id for removal in plan.removals}
    stocks = [
        asset
        for asset in watchlist_service.list_stocks(session, marked=False)
        if asset.id in moving
    ] + [
        asset
        for asset in list_stocks(session, universe)
        if not asset.is_eligible and asset.id not in removed
    ]
    for asset in stocks:
        refresh_evaluation(session, asset, sources.market_data, sources.broker)


def _move(
    session: Session, moves: Sequence[PlannedChange], now: datetime
) -> list[ChangedStock]:
    """Move watchlist stocks to the S&P 500.

    A stock stays on the watchlist, being removed, while a portfolio must sell it because the
    S&P 500 is not its universe.
    """
    sellers = count_sellers(session, AssetList.WATCHLIST, joins=AssetList.SP500)
    moved: list[ChangedStock] = []
    for asset, entry, reason in _unchanged_stocks(session, moves, AssetList.WATCHLIST):
        asset.lists.append(AssetListEntry(list=AssetList.SP500.value))
        if sellers[symbol_key(asset.ticker)]:
            entry.removal_requested_at = now
        else:
            asset.lists.remove(entry)
        moved.append(_changed(asset, reason))
    return moved


def _mark_for_removal(
    session: Session, universe: UniverseKey, removals: Sequence[PlannedChange], now: datetime
) -> list[ChangedStock]:
    removed: list[ChangedStock] = []
    for asset, entry, reason in _unchanged_stocks(session, removals, AssetList(universe.value)):
        entry.removal_requested_at = now
        removed.append(_changed(asset, reason))
    return removed


def _unchanged_stocks(
    session: Session, changes: Sequence[PlannedChange], asset_list: AssetList
) -> list[tuple[Asset, AssetListEntry, str]]:
    """The planned stocks without those a user deleted, pinned or removed in the meantime."""
    reasons = {change.stock.asset_id: change.reason for change in changes}
    entries = session.scalars(
        select(AssetListEntry)
        .join(Asset)
        .where(
            Asset.id.in_(reasons),
            AssetListEntry.list == asset_list.value,
            AssetListEntry.removal_requested_at.is_(None),
            AssetListEntry.is_pinned.is_(False),
        )
        .order_by(Asset.ticker)
    )
    return [(entry.asset, entry, reasons[entry.asset_id]) for entry in entries]


def _changed(asset: Asset, reason: str) -> ChangedStock:
    return ChangedStock(ticker=asset.ticker, name=asset.name or asset.ticker, reason=reason)
