"""The scheduled universe job: update when due, then sell and delete removed stocks."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from cadence.ai_portfolio.background import AIPortfolioJobRunner
from cadence.ai_portfolio.stock_removal import (
    FROM_UNIVERSES,
    delete_unused_stocks,
    sell_marked_stocks,
)
from cadence.assets.category import UniverseKey
from cadence.assets.fundamentals import FundamentalsProvider
from cadence.assets.market_data import MarketDataProvider
from cadence.broker.base import BrokerError
from cadence.credentials.errors import MissingKeysError
from cadence.credentials.jobs import OwnerJobs, SkippedOwner
from cadence.credentials.resolver import KeyResolver
from cadence.credentials.service import PLATFORM
from cadence.platform_settings.service import get_universe_target
from cadence.universe.constants import UNIVERSES
from cadence.universe.index import IndexSource
from cadence.universe.models import UniverseUpdate
from cadence.universe.service import is_update_due
from cadence.universe.update import UpdateSources, fail_update, run_update, start_update
from cadence.watchlist.constants import UpdateStatus
from cadence.watchlist.notifications import notify_changes

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobResult:
    """What one job run did; ``update`` is ``None`` when no update was tried."""

    update: UniverseUpdate | None
    orders_sent: int
    deleted: list[str]
    skipped_owners: list[SkippedOwner]


def run_job(
    session: Session,
    *,
    now: datetime,
    resolver: KeyResolver,
    job_runner: AIPortfolioJobRunner,
    index: IndexSource,
    market_data: MarketDataProvider,
    fundamentals: FundamentalsProvider,
) -> JobResult:
    """Carry out the first due update, then sell and delete removed stocks of all universes.

    One update per run keeps the run within its time limit. Stocks an earlier run could not
    sell are tried every time.
    """
    update = None
    due = next((key for key in UNIVERSES if is_update_due(session, key, now=now)), None)
    if due is not None:
        update = _update(session, due, now, resolver, index, market_data, fundamentals)
    jobs = OwnerJobs(resolver)
    orders_sent = 0
    deleted: list[str] = []
    for removal in FROM_UNIVERSES.values():
        orders_sent += sell_marked_stocks(session, removal, jobs, job_runner)
        deleted += delete_unused_stocks(session, removal, job_runner)
    return JobResult(
        update=update,
        orders_sent=orders_sent,
        deleted=deleted,
        skipped_owners=jobs.skipped,
    )


def _update(
    session: Session,
    universe: UniverseKey,
    now: datetime,
    resolver: KeyResolver,
    index: IndexSource,
    market_data: MarketDataProvider,
    fundamentals: FundamentalsProvider,
) -> UniverseUpdate | None:
    """Run the due update, or return ``None`` while the market is closed."""
    target = get_universe_target(session, universe)
    try:
        broker = resolver.broker(PLATFORM)
        if not broker.is_market_open():
            return None
    except (MissingKeysError, BrokerError) as exc:
        logger.warning("%s universe update: %s", UNIVERSES[universe].name, exc)
        update = start_update(session, universe, now=now)
        fail_update(session, update, str(exc))
        return update

    update = start_update(session, universe, now=now)
    run_update(session, update, UpdateSources(index, market_data, broker, fundamentals))
    if target is not None and target.set_by is not None:
        notify_changes(
            resolver.notifier(target.set_by),
            f"Cadence: {UNIVERSES[universe].name} universe updated",
            {
                "Added": update.added,
                "Removed": update.removed,
                "Moved from the watchlist": update.moved,
            },
            error=update.error if update.status == UpdateStatus.FAILED.value else None,
        )
    return update
