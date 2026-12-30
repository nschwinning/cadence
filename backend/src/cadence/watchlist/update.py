"""One update of the watchlist: remove what no longer qualifies, reach the target, replace."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.agents import llm_trace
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
from cadence.assets.models import Asset
from cadence.assets.service import (
    add_asset,
    count_assets,
    delete_asset,
    list_assets,
    refresh_evaluation,
)
from cadence.broker.base import Broker
from cadence.broker.symbols import symbol_key
from cadence.credentials.context import run_keys
from cadence.credentials.service import PLATFORM, key_set
from cadence.platform_settings.service import (
    get_recommender_model,
    get_universe_target,
    get_watchlist_target,
)
from cadence.recommendations.agent import RecommenderAgent
from cadence.recommendations.constants import (
    CANDIDATE_OVERFETCH_FACTOR,
    MIN_CANDIDATES_REQUESTED,
)
from cadence.recommendations.watchlist_review import (
    ReviewedStock,
    StockWithReason,
    WatchlistReview,
    WatchlistReviewRequest,
)
from cadence.universe.models import UniverseUpdate
from cadence.universe.service import latest_index_symbols
from cadence.watchlist.constants import (
    READD_BLOCK,
    REPLACEMENT_LIMIT_PERCENT,
    REQUIRED_CRITERIA,
    UpdateStatus,
)
from cadence.watchlist.models import ChangedStock, WatchlistUpdate
from cadence.watchlist.service import list_stocks, target_size

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UpdateSources:
    """What an update asks: the AI, the market data, the platform's broker and filings."""

    agent: RecommenderAgent
    market_data: MarketDataProvider
    broker: Broker
    fundamentals: FundamentalsProvider


@dataclass
class _Changes:
    """Stocks already added, and the reason per asset id of those to remove at the end."""

    added: list[ChangedStock] = field(default_factory=list)
    removals: dict[int, str] = field(default_factory=dict)


def start_update(session: Session, *, now: datetime) -> WatchlistUpdate:
    """Record that an update has started; a target must be set."""
    target = get_watchlist_target(session)
    if target is None:
        raise ValueError("a watchlist update needs a target size")
    record = WatchlistUpdate(
        started_at=now,
        status=UpdateStatus.RUNNING.value,
        target_size=target_size(
            target.percent, count_assets(session, lists=[AssetList.SP500])
        ),
    )
    session.add(record)
    session.commit()
    return record


def fail_update(
    session: Session, record: WatchlistUpdate, error: str, added: Sequence[ChangedStock] = ()
) -> None:
    record.status = UpdateStatus.FAILED.value
    record.error = error
    record.added = list(added)
    record.finished_at = datetime.now(record.started_at.tzinfo)
    session.commit()


def run_update(session: Session, record: WatchlistUpdate, sources: UpdateSources) -> None:
    """Carry out a started update and store its result.

    Stocks to remove are only marked at the very end, so a failure removes nothing.
    """
    changes = _Changes()
    try:
        _collect_changes(session, record, sources, changes)
        removed = _mark_for_removal(session, changes.removals, record.started_at)
        record.added = changes.added
        record.removed = removed
        record.status = UpdateStatus.SUCCEEDED.value
        record.finished_at = datetime.now(record.started_at.tzinfo)
        session.commit()
    except Exception as exc:
        logger.exception("watchlist update failed")
        session.rollback()
        fail_update(session, record, str(exc) or type(exc).__name__, changes.added)
        return
    logger.info(
        "watchlist update: %s added, %s removed, target %s",
        len(record.added),
        len(record.removed),
        record.target_size,
    )


def _collect_changes(
    session: Session, record: WatchlistUpdate, sources: UpdateSources, changes: _Changes
) -> None:
    remaining: list[Asset] = []
    for asset in list_stocks(session, marked=False):
        reason = _disqualification(session, asset, sources)
        if reason is None:
            remaining.append(asset)
        else:
            changes.removals[asset.id] = reason

    excess = max(0, len(remaining) - record.target_size)
    missing = max(0, record.target_size - len(remaining))
    limit = 0 if excess else (record.target_size * REPLACEMENT_LIMIT_PERCENT + 99) // 100
    review = _ask_agent(
        session,
        sources.agent,
        WatchlistReviewRequest(
            stocks=[_reviewed(asset) for asset in remaining],
            excluded_tickers=_excluded_tickers(session, record.started_at),
            excess=excess,
            missing=missing,
            replacement_limit=min(limit, len(remaining)),
            candidate_count=max(
                MIN_CANDIDATES_REQUESTED, (missing + limit) * CANDIDATE_OVERFETCH_FACTOR
            ),
        ),
    )

    rated = _rated_assets(remaining, review.removals)
    if excess:
        changes.removals.update(rated[:excess])
        return
    replaceable = rated[:limit]
    _add_candidates(
        session, record, sources, review.candidates, missing + len(replaceable), changes.added
    )
    changes.removals.update(replaceable[: max(0, len(changes.added) - missing)])


def _disqualification(session: Session, asset: Asset, sources: UpdateSources) -> str | None:
    """Why the stock has to leave the watchlist, or ``None`` if it may stay."""
    current = refresh_evaluation(session, asset, sources.market_data, sources.broker)
    if not current.is_tradable:
        return "The brokerage no longer trades it."
    failed = [
        label for name, label in REQUIRED_CRITERIA.items() if name in current.failed_criteria
    ]
    return f"It no longer meets the minimum {' and '.join(failed)}." if failed else None


def _reviewed(asset: Asset) -> ReviewedStock:
    return ReviewedStock(
        ticker=asset.ticker,
        name=asset.name,
        sector=asset.sector,
        added_on=asset.created_at.date(),
        market_cap_usd=asset.market_cap_usd,
    )


def _ask_agent(
    session: Session, agent: RecommenderAgent, request: WatchlistReviewRequest
) -> WatchlistReview:
    model = get_recommender_model(session)
    with run_keys(key_set(session, PLATFORM)), llm_trace("watchlist-update"):
        return agent.review_watchlist(request, model)


def _rated_assets(
    assets: Iterable[Asset], removals: Iterable[StockWithReason]
) -> list[tuple[int, str]]:
    """Asset id and reason of the named stocks, in the AI's order; other names are ignored."""
    ids = {symbol_key(asset.ticker): asset.id for asset in assets}
    reasons: dict[int, str] = {}
    for removal in removals:
        asset_id = ids.get(symbol_key(removal.ticker))
        if asset_id is not None:
            reasons.setdefault(asset_id, removal.reason)
    return list(reasons.items())


def _excluded_tickers(session: Session, now: datetime) -> list[str]:
    tracked = {
        asset.ticker
        for asset in list_assets(session, lists=[AssetList.SP500, AssetList.WATCHLIST])
    }
    since = now - READD_BLOCK
    excluded = tracked | _tickers(
        session.scalars(select(WatchlistUpdate.removed).where(WatchlistUpdate.started_at > since))
    )
    if get_universe_target(session, UniverseKey.SP500) is not None:
        excluded |= _tickers(
            session.scalars(
                select(UniverseUpdate.removed).where(
                    UniverseUpdate.universe == UniverseKey.SP500.value,
                    UniverseUpdate.started_at > since,
                )
            )
        )
        excluded.update(latest_index_symbols(session))
    return sorted(excluded)


def _tickers(removed: Iterable[list[ChangedStock]]) -> set[str]:
    return {stock["ticker"] for stocks in removed for stock in stocks}


def _add_candidates(
    session: Session,
    record: WatchlistUpdate,
    sources: UpdateSources,
    candidates: Iterable[StockWithReason],
    count: int,
    added: list[ChangedStock],
) -> None:
    """Add up to ``count`` valid candidates and append each to ``added`` at once."""
    blocked = {symbol_key(ticker) for ticker in _excluded_tickers(session, record.started_at)}
    for candidate in candidates:
        if len(added) >= count:
            return
        if symbol_key(candidate.ticker) in blocked:
            continue
        asset = _add_if_valid(session, candidate.ticker, sources)
        if asset is None:
            continue
        added.append(
            ChangedStock(
                ticker=asset.ticker, name=asset.name or asset.ticker, reason=candidate.reason
            )
        )


def _add_if_valid(session: Session, ticker: str, sources: UpdateSources) -> Asset | None:
    try:
        asset = add_asset(
            session,
            ticker,
            sources.market_data,
            sources.broker,
            allowed_categories={AssetCategory.STOCK},
            asset_list=AssetList.WATCHLIST,
            fundamentals=sources.fundamentals,
        )
    except (
        DuplicateAssetError,
        MarketDataUnavailableError,
        UnknownTickerError,
        UnsupportedCategoryError,
        UntradeableTickerError,
    ) as exc:
        logger.info("watchlist update: %s is not added: %s", ticker, exc)
        return None
    was_stored = len(asset.lists) > 1
    if was_stored:
        current = refresh_evaluation(session, asset, sources.market_data, sources.broker)
        if not current.is_tradable:
            logger.info("watchlist update: %s is not added: not tradable", ticker)
            delete_asset(session, asset.id, AssetList.WATCHLIST)
            return None
    failed = [
        criterion["name"]
        for criterion in asset.criteria_results
        if criterion["name"] in REQUIRED_CRITERIA and not criterion["passed"]
    ]
    if failed:
        logger.info("watchlist update: %s is not added: fails %s", ticker, ", ".join(failed))
        delete_asset(session, asset.id, AssetList.WATCHLIST)
        return None
    return asset


def _mark_for_removal(
    session: Session, reasons: dict[int, str], now: datetime
) -> list[ChangedStock]:
    """Mark the stocks; one that a user deleted or moved in the meantime is left out."""
    assets = {asset.id: asset for asset in list_stocks(session, marked=False)}
    removed: list[ChangedStock] = []
    for asset_id, reason in reasons.items():
        asset = assets.get(asset_id)
        entry = entry_of(asset, AssetList.WATCHLIST) if asset else None
        if asset is None or entry is None:
            continue
        entry.removal_requested_at = now
        removed.append(
            ChangedStock(ticker=asset.ticker, name=asset.name or asset.ticker, reason=reason)
        )
    return removed
