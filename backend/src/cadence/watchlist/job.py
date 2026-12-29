"""The scheduled watchlist job: update when due, then sell and delete removed stocks."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from cadence.ai_portfolio.background import AIPortfolioJobRunner
from cadence.ai_portfolio.stock_removal import (
    FROM_WATCHLIST,
    delete_unused_stocks,
    sell_marked_stocks,
)
from cadence.assets.fundamentals import FundamentalsProvider
from cadence.assets.market_data import MarketDataProvider
from cadence.broker.base import BrokerError
from cadence.credentials.errors import MissingKeysError
from cadence.credentials.jobs import OwnerJobs, SkippedOwner
from cadence.credentials.resolver import KeyResolver
from cadence.credentials.service import PLATFORM
from cadence.platform_settings.service import get_watchlist_target
from cadence.recommendations.agent import RecommenderAgent
from cadence.watchlist.models import WatchlistUpdate
from cadence.watchlist.notifications import notify_update
from cadence.watchlist.service import is_update_due
from cadence.watchlist.update import UpdateSources, fail_update, run_update, start_update

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobResult:
    """What one job run did; ``update`` is ``None`` when no update was tried."""

    update: WatchlistUpdate | None
    orders_sent: int
    deleted: list[str]
    skipped_owners: list[SkippedOwner]


def run_job(
    session: Session,
    *,
    now: datetime,
    resolver: KeyResolver,
    job_runner: AIPortfolioJobRunner,
    agent: RecommenderAgent,
    market_data: MarketDataProvider,
    fundamentals: FundamentalsProvider,
) -> JobResult:
    """Update the watchlist if due; stocks an earlier run could not sell are tried every time."""
    update = None
    if is_update_due(session, now=now):
        update = _update(session, now, resolver, agent, market_data, fundamentals)
    jobs = OwnerJobs(resolver)
    orders_sent = sell_marked_stocks(session, FROM_WATCHLIST, jobs, job_runner)
    return JobResult(
        update=update,
        orders_sent=orders_sent,
        deleted=delete_unused_stocks(session, FROM_WATCHLIST, job_runner),
        skipped_owners=jobs.skipped,
    )


def _update(
    session: Session,
    now: datetime,
    resolver: KeyResolver,
    agent: RecommenderAgent,
    market_data: MarketDataProvider,
    fundamentals: FundamentalsProvider,
) -> WatchlistUpdate | None:
    """Run the due update, or return ``None`` while the market is closed."""
    target = get_watchlist_target(session)
    try:
        broker = resolver.broker(PLATFORM)
        if not broker.is_market_open():
            return None
    except (MissingKeysError, BrokerError) as exc:
        logger.warning("watchlist update: %s", exc)
        update = start_update(session, now=now)
        fail_update(session, update, str(exc))
        return update

    update = start_update(session, now=now)
    run_update(session, update, UpdateSources(agent, market_data, broker, fundamentals))
    if target is not None and target.set_by is not None:
        notify_update(resolver.notifier(target.set_by), update)
    return update
