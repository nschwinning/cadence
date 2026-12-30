"""The universes: their stocks, target sizes and states, and when an update is due."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time
from typing import Literal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from cadence.ai_portfolio.scheduling import MARKET_TIMEZONE
from cadence.assets.category import AssetCategory, AssetUniverse, UniverseKey
from cadence.assets.models import Asset, AssetListEntry
from cadence.paper_trading.constants import Benchmark
from cadence.platform_settings.service import get_universe_target
from cadence.universe.constants import CRYPTO_UNIVERSE_NAME, UNIVERSES, UPDATE_TIMEOUT
from cadence.universe.models import UniverseUpdate
from cadence.watchlist.constants import UpdateStatus

_NEWEST_FIRST = (UniverseUpdate.started_at.desc(), UniverseUpdate.id.desc())


@dataclass(frozen=True)
class UniverseState:
    """A universe's index, target and last update; no target means updates are off."""

    universe: UniverseKey
    baseline_index: str
    target_stocks: int | None
    current_stocks: int
    last_update: UniverseUpdate | None


@dataclass(frozen=True)
class StockUniverseOverview:
    """A universe with its limits and its numbers of stocks, without those being removed."""

    key: UniverseKey
    name: str
    index: str
    benchmark: Benchmark
    min_target_stocks: int
    max_target_stocks: int
    target_stocks: int | None
    current_stocks: int
    eligible_stocks: int
    last_update: UniverseUpdate | None
    kind: Literal["index"] = "index"


@dataclass(frozen=True)
class CryptoUniverseOverview:
    """The Crypto universe, which follows no index and has no target."""

    current_assets: int
    eligible_assets: int
    key: Literal[AssetUniverse.CRYPTO] = AssetUniverse.CRYPTO
    name: str = CRYPTO_UNIVERSE_NAME
    kind: Literal["crypto"] = "crypto"


UniverseOverview = StockUniverseOverview | CryptoUniverseOverview


def list_universes(session: Session, *, now: datetime | None = None) -> list[UniverseOverview]:
    """Every universe in display order: the stock universes, then Crypto."""
    overviews: list[UniverseOverview] = []
    for universe in UNIVERSES.values():
        state = get_state(session, universe.key, now=now)
        overviews.append(
            StockUniverseOverview(
                key=universe.key,
                name=universe.name,
                index=universe.index,
                benchmark=universe.benchmark,
                min_target_stocks=universe.min_target,
                max_target_stocks=universe.max_target,
                target_stocks=state.target_stocks,
                current_stocks=state.current_stocks,
                eligible_stocks=sum(
                    stock.is_eligible for stock in list_stocks(session, universe.key)
                ),
                last_update=state.last_update,
            )
        )
    coins = session.scalars(
        select(Asset)
        .join(AssetListEntry)
        .where(AssetListEntry.list == AssetUniverse.CRYPTO.value)
    ).all()
    overviews.append(
        CryptoUniverseOverview(
            current_assets=len(coins), eligible_assets=sum(coin.is_eligible for coin in coins)
        )
    )
    return overviews


def list_stocks(session: Session, universe: UniverseKey) -> list[Asset]:
    """The universe's stocks by ticker, without those being removed."""
    return list(
        session.scalars(
            select(Asset)
            .join(AssetListEntry)
            .where(
                AssetListEntry.list == universe.value,
                Asset.category == AssetCategory.STOCK.value,
                AssetListEntry.removal_requested_at.is_(None),
            )
            .order_by(Asset.ticker)
        )
    )


def get_state(
    session: Session, universe: UniverseKey, *, now: datetime | None = None
) -> UniverseState:
    fail_stuck_updates(session, now=now or datetime.now(UTC))
    target = get_universe_target(session, universe)
    last_update = session.scalars(
        select(UniverseUpdate)
        .where(UniverseUpdate.universe == universe.value)
        .order_by(*_NEWEST_FIRST)
        .limit(1)
    ).first()
    return UniverseState(
        universe=universe,
        baseline_index=UNIVERSES[universe].index,
        target_stocks=target.stocks if target else None,
        current_stocks=len(list_stocks(session, universe)),
        last_update=last_update,
    )


def list_updates(
    session: Session, *, limit: int, offset: int = 0
) -> tuple[list[UniverseUpdate], int]:
    """A page of the updates of all universes, newest first, and the number of all updates."""
    fail_stuck_updates(session, now=datetime.now(UTC))
    total = session.scalar(select(func.count()).select_from(UniverseUpdate)) or 0
    page = session.scalars(
        select(UniverseUpdate).order_by(*_NEWEST_FIRST).limit(limit).offset(offset)
    )
    return list(page), total


def get_update(session: Session, update_id: int) -> UniverseUpdate | None:
    fail_stuck_updates(session, now=datetime.now(UTC))
    return session.get(UniverseUpdate, update_id)


def latest_index_symbols(session: Session) -> list[str]:
    """Symbols of the watchlist's reference index, the S&P 500, at its last successful update."""
    return (
        session.scalar(
            select(UniverseUpdate.index_symbols)
            .where(
                UniverseUpdate.universe == UniverseKey.SP500.value,
                UniverseUpdate.status == UpdateStatus.SUCCEEDED.value,
            )
            .order_by(*_NEWEST_FIRST)
            .limit(1)
        )
        or []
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


def is_update_due(session: Session, universe: UniverseKey, *, now: datetime) -> bool:
    """Whether the universe has a target, no success this month and no attempt today."""
    if get_universe_target(session, universe) is None:
        return False
    fail_stuck_updates(session, now=now)
    today = now.astimezone(MARKET_TIMEZONE).date()
    day_start = datetime.combine(today, time(0), MARKET_TIMEZONE)
    month_start = datetime.combine(today.replace(day=1), time(0), MARKET_TIMEZONE)
    blocking = session.scalars(
        select(UniverseUpdate.id)
        .where(
            UniverseUpdate.universe == universe.value,
            (UniverseUpdate.started_at >= day_start)
            | (UniverseUpdate.status == UpdateStatus.RUNNING.value)
            | (
                (UniverseUpdate.started_at >= month_start)
                & (UniverseUpdate.status == UpdateStatus.SUCCEEDED.value)
            ),
        )
        .limit(1)
    ).first()
    return blocking is None
