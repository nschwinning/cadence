"""The universe's target size, its state, and when the next update is due."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from cadence.ai_portfolio.scheduling import MARKET_TIMEZONE
from cadence.assets.category import AssetCategory, AssetMembership
from cadence.assets.models import Asset
from cadence.platform_settings.service import get_universe_target
from cadence.universe.constants import BASELINE_INDEX, UPDATE_TIMEOUT
from cadence.universe.models import UniverseUpdate
from cadence.watchlist.constants import UpdateStatus


@dataclass(frozen=True)
class UniverseState:
    """The baseline index, the target and the last update; no target means updates are off."""

    baseline_index: str
    target_stocks: int | None
    current_stocks: int
    last_update: UniverseUpdate | None


def list_stocks(session: Session) -> list[Asset]:
    """Universe stocks by ticker, without crypto and without those being removed."""
    return list(
        session.scalars(
            select(Asset)
            .where(
                Asset.membership == AssetMembership.UNIVERSE.value,
                Asset.category == AssetCategory.STOCK.value,
                Asset.removal_requested_at.is_(None),
            )
            .order_by(Asset.ticker)
        )
    )


def get_state(session: Session, *, now: datetime | None = None) -> UniverseState:
    fail_stuck_updates(session, now=now or datetime.now(UTC))
    target = get_universe_target(session)
    return UniverseState(
        baseline_index=BASELINE_INDEX,
        target_stocks=target.stocks if target else None,
        current_stocks=len(list_stocks(session)),
        last_update=next(iter(_newest_updates(session, limit=1)), None),
    )


def list_updates(
    session: Session, *, limit: int, offset: int = 0
) -> tuple[list[UniverseUpdate], int]:
    """A page of the updates, newest first, and the number of all updates."""
    fail_stuck_updates(session, now=datetime.now(UTC))
    total = session.scalar(select(func.count()).select_from(UniverseUpdate)) or 0
    return _newest_updates(session, limit=limit, offset=offset), total


def get_update(session: Session, update_id: int) -> UniverseUpdate | None:
    fail_stuck_updates(session, now=datetime.now(UTC))
    return session.get(UniverseUpdate, update_id)


def latest_index_symbols(session: Session) -> list[str]:
    """Symbols of the baseline index at the last successful update."""
    return (
        session.scalar(
            select(UniverseUpdate.index_symbols)
            .where(UniverseUpdate.status == UpdateStatus.SUCCEEDED.value)
            .order_by(UniverseUpdate.started_at.desc(), UniverseUpdate.id.desc())
            .limit(1)
        )
        or []
    )


def _newest_updates(session: Session, *, limit: int, offset: int = 0) -> list[UniverseUpdate]:
    return list(
        session.scalars(
            select(UniverseUpdate)
            .order_by(UniverseUpdate.started_at.desc(), UniverseUpdate.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )


def fail_stuck_updates(session: Session, *, now: datetime) -> None:
    """Mark updates as failed whose process died before it could record a result."""
    session.execute(
        update(UniverseUpdate)
        .where(
            UniverseUpdate.status == UpdateStatus.RUNNING.value,
            UniverseUpdate.started_at < now - UPDATE_TIMEOUT,
        )
        .values(
            status=UpdateStatus.FAILED.value,
            finished_at=now,
            error="The update was interrupted before it finished.",
        )
    )
    session.commit()


def is_update_due(session: Session, *, now: datetime) -> bool:
    """Whether a target is set, no update succeeded this month and none was tried today."""
    if get_universe_target(session) is None:
        return False
    fail_stuck_updates(session, now=now)
    today = now.astimezone(MARKET_TIMEZONE).date()
    day_start = datetime.combine(today, time(0), MARKET_TIMEZONE)
    month_start = datetime.combine(today.replace(day=1), time(0), MARKET_TIMEZONE)
    blocking = session.scalars(
        select(UniverseUpdate.id)
        .where(
            (UniverseUpdate.started_at >= day_start)
            | (UniverseUpdate.status == UpdateStatus.RUNNING.value)
            | (
                (UniverseUpdate.started_at >= month_start)
                & (UniverseUpdate.status == UpdateStatus.SUCCEEDED.value)
            )
        )
        .limit(1)
    ).first()
    return blocking is None
