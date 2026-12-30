"""The watchlist's target size, its state, and when the next update is due."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from cadence.ai_portfolio.scheduling import MARKET_TIMEZONE
from cadence.assets.category import AssetList, UniverseKey
from cadence.assets.models import Asset, AssetListEntry
from cadence.assets.service import count_assets
from cadence.platform_settings.service import get_watchlist_target
from cadence.universe.models import UniverseUpdate
from cadence.watchlist.constants import UPDATE_TIMEOUT, UpdateStatus
from cadence.watchlist.models import WatchlistUpdate


@dataclass(frozen=True)
class WatchlistState:
    """The target, the current size and the last update; no target means updates are off."""

    target_percent: int | None
    target_size: int | None
    current_size: int
    universe_size: int
    last_update: WatchlistUpdate | None


def target_size(percent: int, universe_size: int) -> int:
    """``percent`` of the S&P 500 universe, rounded half up and at least 1."""
    return max(1, (percent * universe_size + 50) // 100)


def list_stocks(session: Session, *, marked: bool) -> list[Asset]:
    """Watchlist stocks by ticker: those being removed (``marked``) or all others."""
    is_marked = AssetListEntry.removal_requested_at.is_not(None)
    return list(
        session.scalars(
            select(Asset)
            .join(AssetListEntry)
            .where(
                AssetListEntry.list == AssetList.WATCHLIST.value,
                is_marked if marked else ~is_marked,
            )
            .order_by(Asset.ticker)
        )
    )


def get_state(session: Session, *, now: datetime | None = None) -> WatchlistState:
    fail_stuck_updates(session, now=now or datetime.now(UTC))
    target = get_watchlist_target(session)
    universe_size = count_assets(session, lists=[AssetList.SP500])
    return WatchlistState(
        target_percent=target.percent if target else None,
        target_size=target_size(target.percent, universe_size) if target else None,
        current_size=len(list_stocks(session, marked=False)),
        universe_size=universe_size,
        last_update=next(iter(_newest_updates(session, limit=1)), None),
    )


def list_updates(
    session: Session, *, limit: int, offset: int = 0
) -> tuple[list[WatchlistUpdate], int]:
    """A page of the updates, newest first, and the number of all updates."""
    fail_stuck_updates(session, now=datetime.now(UTC))
    total = session.scalar(select(func.count()).select_from(WatchlistUpdate)) or 0
    return _newest_updates(session, limit=limit, offset=offset), total


def get_update(session: Session, update_id: int) -> WatchlistUpdate | None:
    fail_stuck_updates(session, now=datetime.now(UTC))
    return session.get(WatchlistUpdate, update_id)


def _newest_updates(session: Session, *, limit: int, offset: int = 0) -> list[WatchlistUpdate]:
    return list(
        session.scalars(
            select(WatchlistUpdate)
            .order_by(WatchlistUpdate.started_at.desc(), WatchlistUpdate.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )


def fail_stuck_updates(session: Session, *, now: datetime) -> None:
    """Mark updates as failed whose process died before it could record a result."""
    session.execute(
        update(WatchlistUpdate)
        .where(
            WatchlistUpdate.status == UpdateStatus.RUNNING.value,
            WatchlistUpdate.started_at < now - UPDATE_TIMEOUT,
        )
        .values(
            status=UpdateStatus.FAILED.value,
            finished_at=now,
            error="The update was interrupted before it finished.",
        )
    )
    session.commit()


def is_update_due(session: Session, *, now: datetime) -> bool:
    """Whether a target is set, the watchlist needs an update and none failed today.

    It needs one per week and one after every update of its reference universe, which takes
    stocks from the watchlist and changes the size the target refers to.
    """
    if get_watchlist_target(session) is None:
        return False
    fail_stuck_updates(session, now=now)
    today = now.astimezone(MARKET_TIMEZONE).date()
    day_start = datetime.combine(today, time(0), MARKET_TIMEZONE)
    monday = datetime.combine(
        today - timedelta(days=today.weekday()), time(0), MARKET_TIMEZONE
    )
    blocking = session.scalars(
        select(WatchlistUpdate.id)
        .where(
            (WatchlistUpdate.status == UpdateStatus.RUNNING.value)
            | (
                (WatchlistUpdate.started_at >= day_start)
                & (WatchlistUpdate.status == UpdateStatus.FAILED.value)
            )
        )
        .limit(1)
    ).first()
    if blocking is not None:
        return False
    last_success = session.scalar(
        select(func.max(WatchlistUpdate.started_at)).where(
            WatchlistUpdate.status == UpdateStatus.SUCCEEDED.value
        )
    )
    if last_success is None or last_success < monday:
        return True
    universe_updated_at = session.scalar(
        select(func.max(UniverseUpdate.finished_at)).where(
            UniverseUpdate.universe == UniverseKey.SP500.value,
            UniverseUpdate.status == UpdateStatus.SUCCEEDED.value,
        )
    )
    return universe_updated_at is not None and universe_updated_at > last_success
