"""Service layer computing the dashboard's overview metrics live.

All metrics are derived from the current rows with cheap aggregate queries and by
reusing the existing domain service functions (``count_assets``,
``count_portfolios``, ``count_sessions``) rather than duplicating their SQL.
Nothing is cached or persisted; the universe is small, so a full aggregate per
request is fast.

"Report over what exists": no asset is excluded for missing an optional field.
Assets with no ``sector`` are grouped under the sentinel key ``"no sector"``
rather than being dropped from the breakdown, and every metric is well-defined on
an empty database (zeros and empty lists, never an error).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import combinations
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from cadence.ai_portfolio import service as ai_portfolio_service
from cadence.ai_portfolio.constants import RULE_VARIANTS, EventStatus, EventType
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.assets import service as assets_service
from cadence.assets.category import UNIVERSE_LISTS, AssetCategory, AssetList, UniverseKey
from cadence.assets.lists import in_lists
from cadence.assets.models import Asset
from cadence.assets.sector import Sector
from cadence.broker.base import Broker
from cadence.broker.base import ConnectionError as BrokerConnectionError
from cadence.config import settings
from cadence.dashboard.constants import (
    PERFORMERS_LIMIT,
    REBALANCE_CRON_SLOTS_ET,
    RECENT_ACTIVITY_LIMIT,
    DashboardRange,
    resolve_range_start,
)
from cadence.paper_trading import service as paper_trading_service
from cadence.paper_trading.ai_cost import session_ai_costs_usd
from cadence.paper_trading.benchmark import (
    Contribution,
    load_benchmark_series,
    rebased_benchmark_value,
)
from cadence.paper_trading.constants import (
    Benchmark,
    SessionStatus,
    benchmark_display_name,
    is_retired_model,
)
from cadence.paper_trading.models import PaperTrade, PaperTradingSession
from cadence.portfolios import service as portfolios_service
from cadence.price_history import service as price_history_service
from cadence.recommendations.composition import (
    CompositionEntry,
    UniverseComposition,
)
from cadence.universe.constants import UNIVERSES

# US/Eastern — the timezone of the fixed rebalance cron slots used to
# approximate the automation panel's next scheduled run.
logger = logging.getLogger(__name__)

_EASTERN = ZoneInfo("America/New_York")

# Upper bound on sessions pulled into the overview; comfortably above any real
# session count so the aggregate is never silently truncated by the list default.
_OVERVIEW_SESSION_LIMIT = 1000

# Sentinel bucket keys for assets whose optional grouping field is absent.
NO_SECTOR_KEY = "no sector"
UNKNOWN_COUNTRY_KEY = "unknown"

# A trade counts as "recent" when executed within this many days of now.
RECENT_TRADE_WINDOW_DAYS = 7


@dataclass(frozen=True)
class BreakdownEntry:
    """One group of a breakdown: a grouping key and its asset count."""

    key: str
    count: int


@dataclass(frozen=True)
class AssetUniverseMetrics:
    """Universe size and composition.

    ``by_category`` and ``by_sector`` are ordered by descending count then key.
    ``by_sector`` reports only sectors that actually have assets (including the
    ``"no sector"`` bucket when any asset lacks one); absent sectors are omitted.
    """

    total: int
    eligible: int
    ineligible: int
    by_category: list[BreakdownEntry] = field(default_factory=list)
    by_sector: list[BreakdownEntry] = field(default_factory=list)


@dataclass(frozen=True)
class PaperTradingMetrics:
    """Paper-trading activity: active sessions and recently executed trades."""

    active_sessions: int
    recent_trades: int


@dataclass(frozen=True)
class DashboardMetrics:
    """The full dashboard overview computed over the current data."""

    assets: AssetUniverseMetrics
    portfolio_count: int
    paper_trading: PaperTradingMetrics


def _breakdown(
    session: Session,
    column: InstrumentedAttribute[str | None],
    lists: Collection[AssetList],
    *,
    null_key: str | None = None,
) -> list[BreakdownEntry]:
    """Count the assets of ``lists`` grouped by ``column``, by descending count then key.

    When ``null_key`` is given, NULL values are coalesced to that sentinel key so
    an absent value becomes an explicit bucket instead of being omitted; when it
    is ``None``, NULL groups are skipped. The column is cast to text first so
    enum-typed columns yield plain string keys and a string sentinel can be
    coalesced in without tripping the enum's value validation.
    """
    text_column = cast(column, String)
    key_expr = (
        func.coalesce(text_column, null_key) if null_key is not None else text_column
    )
    count_expr = func.count(Asset.id)
    stmt = (
        select(key_expr, count_expr)
        .where(in_lists(lists))
        .group_by(key_expr)
        .order_by(count_expr.desc(), key_expr.asc())
    )
    return [
        BreakdownEntry(key=key, count=count)
        for key, count in session.execute(stmt).all()
        if key is not None
    ]


def get_universe_composition(session: Session, universe: UniverseKey) -> UniverseComposition:
    """Summarize how a universe is currently distributed by sector and country.

    The sector list covers *every* :class:`Sector` — those with no assets appear
    with a zero count so absent sectors are visible to the recommender — plus the
    ``"no sector"`` bucket when any asset lacks one. Countries are present-only
    (with the ``"unknown"`` bucket for assets missing one), since they are not
    drawn from a fixed set. Both are ordered by descending count, then key.
    """
    lists = [AssetList(universe.value)]
    total = assets_service.count_assets(session, lists=lists)

    present_sectors = _breakdown(session, Asset.sector, lists, null_key=NO_SECTOR_KEY)
    present_keys = {entry.key for entry in present_sectors}
    sector_entries = [
        CompositionEntry(key=entry.key, count=entry.count) for entry in present_sectors
    ]
    # Surface every enum sector, including absent ones, as an explicit zero.
    sector_entries.extend(
        CompositionEntry(key=member.value, count=0)
        for member in Sector
        if member.value not in present_keys
    )
    sector_entries.sort(key=lambda entry: (-entry.count, entry.key))

    country_entries = tuple(
        CompositionEntry(key=entry.key, count=entry.count)
        for entry in _breakdown(session, Asset.country, lists, null_key=UNKNOWN_COUNTRY_KEY)
    )

    return UniverseComposition(
        total=total,
        sectors=tuple(sector_entries),
        countries=country_entries,
    )


def _asset_universe_metrics(
    session: Session, universe: UniverseKey | None
) -> AssetUniverseMetrics:
    """Size, eligibility split and breakdowns of a universe, or of all, each asset once."""
    lists = UNIVERSE_LISTS if universe is None else [AssetList(universe.value)]
    total = assets_service.count_assets(session, lists=lists)
    eligible = _count_eligible(session, lists)
    return AssetUniverseMetrics(
        total=total,
        eligible=eligible,
        ineligible=total - eligible,
        by_category=_breakdown(session, Asset.category, lists),
        by_sector=_breakdown(session, Asset.sector, lists, null_key=NO_SECTOR_KEY),
    )


def _count_eligible(session: Session, lists: Collection[AssetList]) -> int:
    return session.execute(
        select(func.count(Asset.id)).where(in_lists(lists), Asset.is_eligible.is_(True))
    ).scalar_one()


def _paper_trading_metrics(
    session: Session, *, owner_ids: set[uuid.UUID] | None = None
) -> PaperTradingMetrics:
    """Count active sessions and trades executed within the recent window."""
    active_sessions = paper_trading_service.count_sessions(
        session, status=SessionStatus.ACTIVE, owner_ids=owner_ids
    )
    cutoff = datetime.now(tz=UTC) - timedelta(days=RECENT_TRADE_WINDOW_DAYS)
    trades_stmt = select(func.count(PaperTrade.id)).where(PaperTrade.executed_at >= cutoff)
    if owner_ids is not None:
        from cadence.portfolios.models import Portfolio

        trades_stmt = trades_stmt.where(
            PaperTrade.session_id.in_(
                select(PaperTradingSession.id).where(
                    PaperTradingSession.portfolio_id.in_(
                        select(Portfolio.id).where(Portfolio.owner_user_id.in_(owner_ids))
                    )
                )
            )
        )
    recent_trades = session.execute(trades_stmt).scalar_one()
    return PaperTradingMetrics(
        active_sessions=active_sessions,
        recent_trades=recent_trades,
    )


def get_dashboard_metrics(
    session: Session,
    *,
    owner_ids: set[uuid.UUID] | None = None,
    universe: UniverseKey | None = None,
) -> DashboardMetrics:
    """Compute the full dashboard overview over the current data.

    ``universe`` limits the asset figures to one universe.

    Succeeds on an empty database, returning zero counts and empty breakdowns.
    """
    return DashboardMetrics(
        assets=_asset_universe_metrics(session, universe),
        portfolio_count=portfolios_service.count_portfolios(session, owner_ids=owner_ids),
        paper_trading=_paper_trading_metrics(session, owner_ids=owner_ids),
    )


# --------------------------------------------------------------------------- #
# Range-scoped overview                                                        #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class SessionValuePoint:
    """One (date, value) point of a session's value series, windowed to a range."""

    date: date
    value: float


@dataclass(frozen=True)
class SessionContribution:
    """One capital contribution to a session: its amount and effective date.

    The session's opening capital (effective at its start date) plus any later
    capital-increase events. The client combines these with each benchmark index's
    prices to build a buy-and-hold benchmark line that invests each contribution in
    the index on its effective date and holds, summed across the selected sessions.
    """

    effective_date: date
    amount: float


@dataclass(frozen=True)
class SessionPerformance:
    """A single active session's range-scoped performance data.

    ``current_value`` is the live net-asset value; ``pnl`` is the value now minus
    the value at the range start (the latest snapshot on/before the start, or the
    allocated capital when the session began within the range or for ``Max``);
    ``fees`` are the per-trade transaction costs incurred within the range.
    ``realised_pnl`` and ``unrealised_pnl`` are the range-relative money triple
    partners of ``current_value``: ``realised_pnl`` is the summed closed-lot
    realised P&L for lots closed within the range (equal to the cumulative realised
    P&L for ``Max``), and ``unrealised_pnl`` is the current live unrealised P&L
    minus the unrealised P&L captured in the range-start snapshot (equal to the live
    unrealised P&L for ``Max`` or when no range-start snapshot exists). They are two
    independent figures, not an additive decomposition of ``pnl``.
    ``points`` is the value series windowed to the range (oldest first), which the
    client sums across the selected sessions and re-aggregates on selection
    changes without re-fetching. ``contributions`` is the session's opening capital
    plus later capital increases, which the client aggregates into the benchmark
    comparison line (not windowed — the full set is needed to value the buy-and-hold).
    ``benchmark_value`` is the since-inception, range-independent current USD value of
    a contribution-aware buy-and-hold of ``contributions`` in the session's own
    benchmark (``None`` when unpriceable), which the client aggregates into the live
    excess-return tile. ``kind`` discriminates an AI-driven paper-trading session
    (``'ai'``, the default), one managed by technical rules (``'rules'``), a manually
    created strategy bot (``'bot'``) and a bot orchestrator covering its own bots
    (``'orchestrator'``), so the combined overview can union the row sources while the
    client badges/routes them.
    """

    id: uuid.UUID
    label: str
    allocated_capital: float
    current_value: float
    pnl: float
    realised_pnl: float
    unrealised_pnl: float
    fees: float
    points: list[SessionValuePoint]
    contributions: list[SessionContribution]
    benchmark_value: float | None
    kind: Literal["ai", "rules", "bot", "orchestrator"] = "ai"


@dataclass(frozen=True)
class AutomationRun:
    """A reference to a single AI run for the automation summary."""

    id: uuid.UUID
    event_type: str
    status: str
    created_at: datetime
    session_id: uuid.UUID | None


@dataclass(frozen=True)
class FailingSession:
    """An active AI session whose most recent rebalance run failed."""

    id: uuid.UUID
    display_name: str
    #: Empty for a rules-based portfolio, which uses no AI.
    model: str | None
    model_retired: bool
    error: str | None
    failed_at: datetime


@dataclass(frozen=True)
class RetiredModelSession:
    """An active AI session or non-archived orchestrator still on a retired model."""

    id: uuid.UUID
    display_name: str
    model: str
    kind: str = "portfolio"


@dataclass(frozen=True)
class RetiredRecommenderModel:
    """The platform recommender model is retired (admin-only health signal)."""

    model: str


@dataclass(frozen=True)
class AutomationSummary:
    """Health of the AI rebalance automation, scoped to the selected range.

    ``next_run_approx`` is derived arithmetically from the fixed daily rebalance
    cron slots and is always flagged ``approximate`` (it ignores market holidays).
    """

    latest_run: AutomationRun | None
    in_flight: bool
    failed_in_range: int
    next_run_approx: datetime
    next_run_is_approximate: bool
    failing_sessions: list[FailingSession] = field(default_factory=list)
    retired_model_sessions: list[RetiredModelSession] = field(default_factory=list)
    recommender_model_retired: RetiredRecommenderModel | None = None


@dataclass(frozen=True)
class ActivityEntry:
    """One AI run in the recent-activity feed."""

    id: uuid.UUID
    session_id: uuid.UUID | None
    session_label: str | None
    kind: str
    status: str
    created_at: datetime


@dataclass(frozen=True)
class UniverseBalance:
    """Current composition of one universe (range-independent)."""

    universe: UniverseKey
    name: str
    total: int
    eligible: int
    ineligible: int
    sectors_count: int
    top_sector_key: str | None
    top_sector_share: float
    top_category_key: str | None
    top_category_share: float


@dataclass(frozen=True)
class PerformerEntry:
    """One asset's market return over the range, for the performer rankings."""

    asset_id: int
    ticker: str
    name: str | None
    return_pct: float


@dataclass(frozen=True)
class UniversePerformers:
    """Best and worst tracked assets by market return over the range."""

    best: list[PerformerEntry]
    worst: list[PerformerEntry]


@dataclass(frozen=True)
class BenchmarkPricePoint:
    """One (date, price) point of a benchmark index's closing-price series."""

    date: date
    price: float


@dataclass(frozen=True)
class BenchmarkOverlaySeries:
    """One catalog benchmark's price series for the combined-equity overlay.

    ``points`` carries the index's stored closes over the plotted era as raw
    (date, price) pairs — *not* pre-converted to any portfolio-relative dollars.
    The client combines these prices with the selected sessions' contributions to
    build a buy-and-hold dollar line (each session's contributed capital invested in
    the index at each contribution's effective date, held, summed over the selected
    sessions), so the line depends on the current session selection. An index with
    no stored prices in range has an empty ``points`` list rather than being omitted.
    """

    benchmark_id: str
    name: str
    points: list[BenchmarkPricePoint]


@dataclass(frozen=True)
class FailingBot:
    """A bot session whose latest tick processing failed."""

    id: uuid.UUID
    display_name: str
    consecutive_failures: int
    last_failure_at: datetime | None
    last_failure_error: str | None


@dataclass(frozen=True)
class LatestTick:
    """The most recently recorded bot tick outcome."""

    ran_at: datetime
    market_open: bool
    processed: int
    skipped: int
    failed: int
    reconciled: int
    error: str | None


@dataclass(frozen=True)
class TickHealth:
    """Strategy-bot tick health: the latest tick, staleness, and failing bots.

    ``stale`` is true while the equity market is open and no tick has been recorded for
    longer than ``settings.BOT_TICK_STALE_MINUTES`` (or none at all) — the signature of a
    tick that stopped running or crashes before recording anything useful.
    """

    latest: LatestTick | None
    stale: bool
    failing_bots: list[FailingBot]


@dataclass(frozen=True)
class DashboardOverview:
    """The full range-scoped dashboard overview payload."""

    range: DashboardRange
    sessions: list[SessionPerformance]
    automation: AutomationSummary
    recent_activity: list[ActivityEntry]
    universe_balances: list[UniverseBalance]
    universe_performers: UniversePerformers
    benchmark_series: list[BenchmarkOverlaySeries]
    market_open: bool
    tick_health: TickHealth
    broker_reachable: bool = True


def _range_start_datetime(start_date: date | None) -> datetime | None:
    """The inclusive UTC datetime at the start of ``start_date`` (``None`` = Max)."""
    if start_date is None:
        return None
    return datetime(start_date.year, start_date.month, start_date.day, tzinfo=UTC)


def _range_fees(
    session: Session, session_id: uuid.UUID, start_dt: datetime | None
) -> float:
    """Asset-class-aware transaction cost incurred by a session within the range.

    Under the asset-class-aware fee model equities are free and crypto is charged
    :data:`settings.CRYPTO_FEE_PCT` of notional, so the range fee is
    ``CRYPTO_FEE_PCT`` times the summed notional of the *crypto* trades executed
    on/after the range start (all trades for ``Max``). A trade is crypto iff its
    ticker joins to an :class:`Asset` whose category is crypto; equity trades
    contribute zero. This uses the stored ``notional`` (``quantity * price``); the
    tiny filled-vs-quoted difference is acceptable for a projection.
    """
    stmt = (
        select(func.coalesce(func.sum(PaperTrade.notional), 0.0))
        .select_from(PaperTrade)
        .join(Asset, Asset.ticker == PaperTrade.ticker)
        .where(
            PaperTrade.session_id == session_id,
            Asset.category == AssetCategory.CRYPTO.value,
        )
    )
    if start_dt is not None:
        stmt = stmt.where(PaperTrade.executed_at >= start_dt)
    crypto_notional = session.execute(stmt).scalar_one()
    return crypto_notional * settings.CRYPTO_FEE_PCT


class _UnreachableBroker:
    """Stand-in broker whose every call fails as an outage, so valuation never waits."""

    def __getattr__(self, name: str) -> Callable[..., Any]:
        def unreachable(*_args: Any, **_kwargs: Any) -> Any:
            raise BrokerConnectionError("Broker unreachable.")

        return unreachable


def _probe_broker(broker: Broker) -> tuple[bool, bool]:
    """``(reachable, market_open)`` from one clock call.

    Only a connection failure counts as unreachable; any other clock error keeps the
    valuation layer's assume-open behaviour and the broker is treated as reachable.
    """
    try:
        return True, bool(broker.is_market_open())
    except BrokerConnectionError as exc:
        logger.warning("dashboard: broker unreachable, using snapshot values: %s", exc)
        return False, True
    except Exception as exc:  # noqa: BLE001 - clock is best-effort
        logger.warning("dashboard: market-clock check failed, assuming open: %s", exc)
        return True, True


def _session_performance(
    session: Session,
    *,
    session_row: PaperTradingSession,
    broker: Broker,
    start_date: date | None,
    start_dt: datetime | None,
    today: date,
    broker_reachable: bool = True,
) -> SessionPerformance:
    """Build one active session's range-scoped performance data.

    With the brokerage unreachable the session is valued from its latest end-of-day
    snapshot (its cost basis before any snapshot) instead of live prices.
    """
    history = paper_trading_service.list_value_history(
        session, session_id=session_row.id
    )
    allocated = session_row.allocated_capital

    kpis = paper_trading_service.session_kpis(
        session,
        session_id=session_row.id,
        broker=broker if broker_reachable else _UnreachableBroker(),
    )
    current_value = kpis.current_value
    if not broker_reachable and history:
        current_value = history[-1].snapshot.total_value

    # Contributions drive the live value-band tiles and the client-side benchmark
    # overlay: the opening capital plus any later capital increases. The baseline is
    # anchored at the session's first snapshot date, or — before any snapshot exists
    # (a freshly built session, between its build and its first snapshot cron) — at the
    # dashboard's as-of date, so the session always reports its contributed capital and
    # its fresh cash is never mistaken for profit (which would otherwise inflate the
    # lifetime P&L and total-return tiles by the whole allocation). NOT windowed to the
    # range: earlier contributions are still held within it.
    contrib_start = history[0].snapshot.snapshot_date if history else today
    events = paper_trading_service.list_capital_events(
        session, session_id=session_row.id
    )
    contributions = [
        SessionContribution(effective_date=c.effective_date, amount=c.amount)
        for c in paper_trading_service.session_contributions(
            session_row, events, start_date=contrib_start
        )
    ]

    # Value series windowed to the range (oldest first). A session with no snapshot yet
    # has no stored points, so it would be invisible on the combined-equity line while
    # its contributed capital already feeds the benchmark line — leaving the two lines
    # misaligned. Anchor a single live point (current value, at the as-of date) so the
    # equity line reflects the session's current all-cash value and stays aligned with
    # the benchmark overlay until the first real snapshot lands.
    if history:
        points = [
            SessionValuePoint(
                date=point.snapshot.snapshot_date, value=point.snapshot.total_value
            )
            for point in history
            if start_date is None or point.snapshot.snapshot_date >= start_date
        ]
    else:
        points = [SessionValuePoint(date=today, value=current_value)]

    # Value at the range start: the latest snapshot on/before the start date. A
    # session with no snapshot before the start began within the range, so its
    # baseline is its allocated capital (which is also the Max baseline).
    if start_date is None:
        value_start = allocated
    else:
        prior = [
            point.snapshot.total_value
            for point in history
            if point.snapshot.snapshot_date <= start_date
        ]
        value_start = prior[-1] if prior else allocated
    pnl = current_value - value_start

    # Range-relative money triple partners of current_value: realised from the
    # closed lots whose exit falls in the range (cumulative total_pnl for Max), and
    # unrealised as the live mark-to-market minus the range-start snapshot baseline
    # (live unrealised for Max or when no range-start snapshot exists).
    realised_pnl = paper_trading_service.range_realised_pnl(
        session, session_row.id, start=start_dt
    )
    unrealised_pnl = paper_trading_service.range_unrealised_pnl(
        session,
        session_row.id,
        start_date=start_date,
        current_unrealised=kpis.unrealised_pnl,
    )

    # Since-inception, range-independent current value of a contribution-aware
    # buy-and-hold of the session's contributions in its own benchmark, for the live
    # excess-return tile. This is the money-weighted basis the combined-equity overlay
    # uses (rebased_benchmark_value) — deliberately NOT the time-weighted basis of the
    # session-detail excess KPI (benchmark_return_fraction) — so it matches the
    # money-weighted total return the client derives. None when unpriceable or there
    # are no contributions yet.
    benchmark_value: float | None = None
    if contributions:
        benchmark_value = rebased_benchmark_value(
            load_benchmark_series(session, session_row.benchmark),
            contributions=[
                Contribution(effective_date=c.effective_date, amount=c.amount)
                for c in contributions
            ],
            as_of=today,
        )

    return SessionPerformance(
        id=session_row.id,
        label=session_row.portfolio_name or session_row.strategy_key,
        allocated_capital=allocated,
        current_value=current_value,
        pnl=pnl,
        realised_pnl=realised_pnl,
        unrealised_pnl=unrealised_pnl,
        fees=_range_fees(session, session_row.id, start_dt),
        points=points,
        contributions=contributions,
        benchmark_value=benchmark_value,
        kind="rules" if session_row.strategy_key in RULE_VARIANTS else "ai",
    )


def _next_rebalance_run(now: datetime) -> datetime:
    """Approximate next rebalance run time from the fixed ET cron slots.

    Returns the next slot strictly after ``now`` in US/Eastern — later today if one
    remains, otherwise the first slot tomorrow — as a UTC datetime. Market holidays
    are ignored (the value is flagged approximate).
    """
    now_et = now.astimezone(_EASTERN)
    for hour, minute in REBALANCE_CRON_SLOTS_ET:
        candidate = now_et.replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        if candidate > now_et:
            return candidate.astimezone(UTC)
    first_hour, first_minute = REBALANCE_CRON_SLOTS_ET[0]
    tomorrow = (now_et + timedelta(days=1)).replace(
        hour=first_hour, minute=first_minute, second=0, microsecond=0
    )
    return tomorrow.astimezone(UTC)


def _automation_summary(
    session: Session,
    *,
    active_sessions: list[PaperTradingSession],
    start_dt: datetime | None,
    now: datetime,
    owner_ids: set[uuid.UUID] | None = None,
    include_recommender_health: bool = False,
) -> AutomationSummary:
    """Summarize the AI rebalance automation's health over the range."""
    latest_runs = ai_portfolio_service.list_ai_runs(
        session, event_type=EventType.REBALANCE, limit=1
    )
    latest = latest_runs[0] if latest_runs else None
    latest_run = (
        AutomationRun(
            id=latest.id,
            event_type=latest.event_type,
            status=latest.status,
            created_at=latest.created_at,
            session_id=latest.session_id,
        )
        if latest is not None
        else None
    )

    in_flight = any(
        ai_portfolio_service.get_inflight_rebalance_event(session, row.id) is not None
        for row in active_sessions
    )

    failed_stmt = select(func.count(AIPortfolioEvent.id)).where(
        AIPortfolioEvent.status == EventStatus.FAILED.value
    )
    if start_dt is not None:
        failed_stmt = failed_stmt.where(AIPortfolioEvent.created_at >= start_dt)
    if owner_ids is not None:
        failed_stmt = failed_stmt.where(AIPortfolioEvent.owner_user_id.in_(owner_ids))
    failed_in_range = session.execute(failed_stmt).scalar_one()

    return AutomationSummary(
        latest_run=latest_run,
        in_flight=in_flight,
        failed_in_range=failed_in_range,
        next_run_approx=_next_rebalance_run(now),
        next_run_is_approximate=True,
        failing_sessions=_failing_sessions(session, active_sessions),
        retired_model_sessions=[
            RetiredModelSession(
                id=row.id,
                display_name=row.portfolio_name or row.strategy_key,
                model=row.model,
            )
            for row in active_sessions
            if row.model is not None and is_retired_model(row.model)
        ]
        + _retired_model_orchestrators(session, owner_ids),
        recommender_model_retired=(
            _retired_recommender_model(session) if include_recommender_health else None
        ),
    )


def _retired_model_orchestrators(
    session: Session, owner_ids: set[uuid.UUID] | None
) -> list[RetiredModelSession]:
    """Non-archived orchestrators in scope whose model is retired."""
    from cadence.bot_orchestrator.constants import OrchestratorStatus
    from cadence.bot_orchestrator.models import BotOrchestrator

    stmt = (
        select(BotOrchestrator)
        .where(BotOrchestrator.status != OrchestratorStatus.ARCHIVED.value)
        .order_by(BotOrchestrator.created_at)
    )
    if owner_ids is not None:
        stmt = stmt.where(BotOrchestrator.owner_user_id.in_(owner_ids))
    return [
        RetiredModelSession(
            id=row.id, display_name=row.label, model=row.model, kind="orchestrator"
        )
        for row in session.execute(stmt).scalars()
        if is_retired_model(row.model)
    ]


def _retired_recommender_model(session: Session) -> RetiredRecommenderModel | None:
    from cadence.platform_settings.service import resolve_recommender_model

    resolved = resolve_recommender_model(session)
    return RetiredRecommenderModel(model=resolved.model) if resolved.retired else None


def _failing_sessions(
    session: Session, active_sessions: list[PaperTradingSession]
) -> list[FailingSession]:
    """Active sessions whose latest rebalance run failed (range-independent)."""
    if not active_sessions:
        return []
    by_id = {row.id: row for row in active_sessions}
    latest_per_session = (
        select(
            AIPortfolioEvent.session_id,
            func.max(AIPortfolioEvent.created_at).label("latest"),
        )
        .where(
            AIPortfolioEvent.event_type == EventType.REBALANCE.value,
            AIPortfolioEvent.session_id.in_(by_id),
        )
        .group_by(AIPortfolioEvent.session_id)
        .subquery()
    )
    events = (
        session.execute(
            select(AIPortfolioEvent).join(
                latest_per_session,
                (AIPortfolioEvent.session_id == latest_per_session.c.session_id)
                & (AIPortfolioEvent.created_at == latest_per_session.c.latest),
            )
            .where(AIPortfolioEvent.event_type == EventType.REBALANCE.value)
        )
        .scalars()
        .all()
    )
    failing = [
        FailingSession(
            id=row.id,
            display_name=row.portfolio_name or row.strategy_key,
            model=row.model,
            model_retired=is_retired_model(row.model),
            error=event.error,
            failed_at=event.created_at,
        )
        for event in events
        if event.status == EventStatus.FAILED.value
        and event.session_id is not None
        and (row := by_id.get(event.session_id)) is not None
    ]
    failing.sort(key=lambda f: (f.failed_at, str(f.id)), reverse=True)
    return failing


def _recent_activity(
    session: Session,
    *,
    start_dt: datetime | None,
    label_map: dict[uuid.UUID, str],
    owner_ids: set[uuid.UUID] | None = None,
) -> list[ActivityEntry]:
    """The most recent AI runs within the range, newest first, capped."""
    stmt = select(AIPortfolioEvent).order_by(
        AIPortfolioEvent.created_at.desc(), AIPortfolioEvent.id.desc()
    )
    if start_dt is not None:
        stmt = stmt.where(AIPortfolioEvent.created_at >= start_dt)
    if owner_ids is not None:
        stmt = stmt.where(AIPortfolioEvent.owner_user_id.in_(owner_ids))
    events = session.execute(stmt.limit(RECENT_ACTIVITY_LIMIT)).scalars().all()
    return [
        ActivityEntry(
            id=event.id,
            session_id=event.session_id,
            session_label=(
                label_map.get(event.session_id)
                if event.session_id is not None
                else None
            ),
            kind=event.event_type,
            status=event.status,
            created_at=event.created_at,
        )
        for event in events
    ]


def _universe_balances(session: Session) -> list[UniverseBalance]:
    """The balance of each universe that has a stock."""
    return [
        _universe_balance(session, universe)
        for universe in UNIVERSES
        if assets_service.count_assets(
            session,
            lists=[AssetList(universe.value)],
            categories=[AssetCategory.STOCK.value],
        )
    ]


def _universe_balance(session: Session, universe: UniverseKey) -> UniverseBalance:
    """Current composition of a universe (eligibility split, sector/category shares)."""
    lists = [AssetList(universe.value)]
    total = assets_service.count_assets(session, lists=lists)
    eligible = _count_eligible(session, lists)
    sectors = _breakdown(session, Asset.sector, lists, null_key=NO_SECTOR_KEY)
    categories = _breakdown(session, Asset.category, lists)
    top_sector = sectors[0] if sectors else None
    top_category = categories[0] if categories else None
    return UniverseBalance(
        universe=universe,
        name=UNIVERSES[universe].name,
        total=total,
        eligible=eligible,
        ineligible=total - eligible,
        sectors_count=len(sectors),
        top_sector_key=top_sector.key if top_sector else None,
        top_sector_share=(top_sector.count / total) if top_sector and total else 0.0,
        top_category_key=top_category.key if top_category else None,
        top_category_share=(
            top_category.count / total if top_category and total else 0.0
        ),
    )


def _universe_performers(
    session: Session, *, range_: DashboardRange, today: date
) -> UniversePerformers:
    """Rank tracked assets by market return over the range (best/worst)."""
    entries: list[PerformerEntry] = []
    for asset in assets_service.list_assets(session, lists=UNIVERSE_LISTS):
        return_pct = price_history_service.asset_return(
            session, asset_id=asset.id, range_=range_, today=today
        )
        if return_pct is None:
            continue
        entries.append(
            PerformerEntry(
                asset_id=asset.id,
                ticker=asset.ticker,
                name=asset.name,
                return_pct=return_pct,
            )
        )
    best = sorted(entries, key=lambda e: e.return_pct, reverse=True)[:PERFORMERS_LIMIT]
    worst = sorted(entries, key=lambda e: e.return_pct)[:PERFORMERS_LIMIT]
    return UniversePerformers(best=best, worst=worst)


def _benchmark_overlays(
    session: Session, *, floor: date | None
) -> list[BenchmarkOverlaySeries]:
    """Per-index price series for the combined-equity benchmark overlay.

    Returns one entry per catalog benchmark, in catalog order, each carrying the
    index's stored closes over the plotted era as raw (date, price) points. The
    series is windowed to ``floor`` — the earliest date across the sessions'
    range-windowed value series *and* their contribution effective dates — so it
    spans where the sessions are plotted yet always reaches back far enough to
    price the earliest contribution (a session that opened before the range start
    contributes earlier than its earliest windowed point). This keeps every
    contribution priceable so none is dropped from the client's benchmark line,
    while the ``Max`` range still ships no decades of pre-session history. The last
    close strictly *before* ``floor`` is prepended as a rebasing anchor so the
    client can resolve the benchmark price on or before the combined curve's start
    even when that start falls on a non-trading day. A benchmark with no stored
    prices in range yields an empty ``points`` list rather than being omitted;
    ``floor`` is ``None`` only when no session has any plotted point, in which case
    every series is empty.
    """
    overlays: list[BenchmarkOverlaySeries] = []
    for benchmark in Benchmark:
        points: list[BenchmarkPricePoint] = []
        if floor is not None:
            series = load_benchmark_series(session, benchmark.value)
            anchor: BenchmarkPricePoint | None = None
            for point_date, close in zip(series.dates, series.closes, strict=True):
                if point_date < floor:
                    # Keep only the latest pre-floor close as the rebasing anchor.
                    anchor = BenchmarkPricePoint(date=point_date, price=close)
                else:
                    points.append(BenchmarkPricePoint(date=point_date, price=close))
            if anchor is not None:
                points.insert(0, anchor)
        overlays.append(
            BenchmarkOverlaySeries(
                benchmark_id=benchmark.value,
                name=benchmark_display_name(benchmark),
                points=points,
            )
        )
    return overlays


@dataclass(frozen=True)
class PortfolioAiCost:
    """One portfolio's all-time cumulative AI cost.

    ``ai_cost_usd`` is ``None`` only when the cost source is unavailable; a
    portfolio with no recorded spend reads as ``0.0`` (distinct from unavailable).
    """

    session_id: str
    label: str
    ai_cost_usd: float | None


@dataclass(frozen=True)
class OrchestratorAiCost:
    """One active bot orchestrator's all-time AI cost (the sum of its decision runs).

    ``ai_cost_usd`` is ``None`` only when the cost source is unavailable; an
    orchestrator with no recorded spend reads as ``0.0``.
    """

    orchestrator_id: str
    label: str
    ai_cost_usd: float | None


@dataclass(frozen=True)
class DashboardAiCosts:
    """Per-portfolio and per-orchestrator AI cost breakdown with a grand total.

    ``total_ai_cost_usd`` is ``None`` when the cost source is unavailable and the
    sum of every readable portfolio and orchestrator cost when it is reachable.
    """

    portfolios: list[PortfolioAiCost]
    total_ai_cost_usd: float | None
    orchestrators: list[OrchestratorAiCost] = field(default_factory=list)


def get_dashboard_ai_costs(
    session: Session, *, owner_ids: set[uuid.UUID] | None = None
) -> DashboardAiCosts:
    """Return the all-time AI cost per active portfolio with a grand total.

    Lists active (non-archived) paper-trading sessions, reads their cumulative
    LiteLLM spend in a single batched query, and assembles per-portfolio rows
    sorted by cost descending. Range-independent — the figures are cumulative
    since each session began.

    Degradation mirrors the per-session AI cost tile: when the cost source is
    unavailable every row's cost and the total are ``None`` (the UI renders an em
    dash); when the source is reachable a session with no recorded spend reads as
    ``0.0``. Succeeds on an empty system, returning an empty list and a ``None``
    total.
    """
    active_sessions = [
        row
        for row in paper_trading_service.list_sessions(
            session,
            status=SessionStatus.ACTIVE,
            limit=_OVERVIEW_SESSION_LIMIT,
            owner_ids=owner_ids,
        )
        if row.strategy_key not in RULE_VARIANTS
    ]
    session_ids = [str(row.id) for row in active_sessions]
    cost_map = session_ai_costs_usd(session_ids)

    portfolios: list[PortfolioAiCost] = []
    for row in active_sessions:
        sid = str(row.id)
        label = row.portfolio_name or row.strategy_key
        if cost_map is None:
            cost: float | None = None
        else:
            # Absent from the grouped result => no recorded spend, read as 0.
            cost = cost_map.get(sid, 0.0)
        portfolios.append(PortfolioAiCost(session_id=sid, label=label, ai_cost_usd=cost))

    # Sort by cost descending; unavailable (None) costs sort last.
    portfolios.sort(key=lambda p: (p.ai_cost_usd is not None, p.ai_cost_usd or 0.0), reverse=True)

    orchestrators = _orchestrator_ai_costs(session, owner_ids=owner_ids)
    readable = [p.ai_cost_usd for p in portfolios] + [
        o.ai_cost_usd for o in orchestrators
    ]
    sources_unavailable = cost_map is None and all(c is None for c in readable)
    total = None if sources_unavailable else sum(c or 0.0 for c in readable)
    return DashboardAiCosts(
        portfolios=portfolios,
        total_ai_cost_usd=total,
        orchestrators=orchestrators,
    )


def _orchestrator_ai_costs(
    session: Session, *, owner_ids: set[uuid.UUID] | None = None
) -> list[OrchestratorAiCost]:
    """Active orchestrators with their all-time AI cost, most expensive first."""
    # Imported here: the orchestrator package depends on strategy_bots, which imports
    # this module, so a top-level import would be circular.
    from cadence.bot_orchestrator import costs as orchestrator_costs
    from cadence.bot_orchestrator import service as orchestrator_service

    active = [
        o
        for o in orchestrator_service.active_orchestrators(session)
        if owner_ids is None or o.owner_user_id in owner_ids
    ]
    totals = orchestrator_costs.orchestrator_ai_costs(session, active)
    rows = [
        OrchestratorAiCost(
            orchestrator_id=str(o.id),
            label=o.label,
            ai_cost_usd=totals.get(o.id) if totals is not None else None,
        )
        for o in active
    ]
    rows.sort(key=lambda r: (r.ai_cost_usd is not None, r.ai_cost_usd or 0.0), reverse=True)
    return rows


@dataclass(frozen=True)
class PortfolioHoldings:
    """One portfolio's current holdings as ``ticker -> market value``."""

    id: str
    label: str
    positions: dict[str, float]


@dataclass(frozen=True)
class OverlapPair:
    """Weight overlap between two portfolios (Σ of the smaller weight per shared ticker)."""

    a_id: str
    a_label: str
    b_id: str
    b_label: str
    overlap: float
    shared_count: int
    shared_tickers: list[str]


@dataclass(frozen=True)
class CommonHolding:
    """A ticker held by at least two portfolios."""

    ticker: str
    holder_count: int
    combined_market_value: float


@dataclass(frozen=True)
class HoldingsOverlap:
    """Pairwise overlap and most commonly held names across the active AI portfolios."""

    portfolio_count: int
    invested_portfolio_count: int
    pairs: list[OverlapPair]
    common_holdings: list[CommonHolding]


def compute_holdings_overlap(
    holdings: Sequence[PortfolioHoldings], *, top_n: int = 10
) -> HoldingsOverlap:
    """Pure overlap computation over portfolios' current holdings.

    Weights are taken over each portfolio's invested value (cash never dilutes the
    overlap); portfolios without positions are counted but excluded from pairs and
    common names. With fewer than two invested portfolios both lists are empty.
    """
    invested: list[tuple[PortfolioHoldings, dict[str, float]]] = []
    for portfolio in holdings:
        values: dict[str, float] = {}
        for ticker, value in portfolio.positions.items():
            key = assets_service.normalize_ticker(ticker)
            values[key] = values.get(key, 0.0) + value
        values = {t: v for t, v in values.items() if v > 0}
        if values:
            invested.append((portfolio, values))

    if len(invested) < 2:
        return HoldingsOverlap(
            portfolio_count=len(holdings),
            invested_portfolio_count=len(invested),
            pairs=[],
            common_holdings=[],
        )

    weights = [
        {t: v / sum(values.values()) for t, v in values.items()} for _, values in invested
    ]

    pairs: list[OverlapPair] = []
    for i, j in combinations(range(len(invested)), 2):
        (a, _), (b, _) = invested[i], invested[j]
        if (b.label, b.id) < (a.label, a.id):
            a, b, i, j = b, a, j, i
        shared = sorted(weights[i].keys() & weights[j].keys())
        overlap = sum(min(weights[i][t], weights[j][t]) for t in shared)
        pairs.append(
            OverlapPair(
                a_id=a.id,
                a_label=a.label,
                b_id=b.id,
                b_label=b.label,
                overlap=min(overlap, 1.0),
                shared_count=len(shared),
                shared_tickers=shared,
            )
        )
    pairs.sort(key=lambda p: (-p.overlap, -p.shared_count, p.a_label, p.b_label, p.a_id, p.b_id))

    holder_counts: dict[str, int] = {}
    combined: dict[str, float] = {}
    for _, values in invested:
        for ticker, value in values.items():
            holder_counts[ticker] = holder_counts.get(ticker, 0) + 1
            combined[ticker] = combined.get(ticker, 0.0) + value
    common = [
        CommonHolding(ticker=t, holder_count=n, combined_market_value=combined[t])
        for t, n in holder_counts.items()
        if n >= 2
    ]
    common.sort(key=lambda c: (-c.holder_count, -c.combined_market_value, c.ticker))

    return HoldingsOverlap(
        portfolio_count=len(holdings),
        invested_portfolio_count=len(invested),
        pairs=pairs,
        common_holdings=common[:top_n],
    )


def get_holdings_overlap(
    session: Session,
    *,
    broker: Broker,
    owner_ids: set[uuid.UUID] | None = None,
) -> HoldingsOverlap:
    """Holdings overlap across the caller's active AI portfolios, at current market value.

    Range-independent. With the brokerage unreachable, positions are valued at
    average cost so the overlap is still returned.
    """
    broker_reachable, _ = _probe_broker(broker)
    unreachable = _UnreachableBroker()
    active_sessions = paper_trading_service.list_sessions(
        session, status=SessionStatus.ACTIVE, limit=_OVERVIEW_SESSION_LIMIT, owner_ids=owner_ids
    )
    holdings: list[PortfolioHoldings] = []
    for row in active_sessions:
        valuation = paper_trading_service.compute_session_value(
            session, session_id=row.id, broker=broker if broker_reachable else unreachable
        )
        positions: dict[str, float] = {}
        for position in valuation.positions:
            ticker = str(position["ticker"])
            positions[ticker] = positions.get(ticker, 0.0) + float(position["market_value"])
        holdings.append(
            PortfolioHoldings(
                id=str(row.id), label=row.portfolio_name or row.strategy_key, positions=positions
            )
        )
    return compute_holdings_overlap(holdings)


def get_dashboard_overview(
    session: Session,
    *,
    range_: DashboardRange,
    broker: Broker,
    today: date | None = None,
    now: datetime | None = None,
    owner_ids: set[uuid.UUID] | None = None,
    include_recommender_health: bool = False,
) -> DashboardOverview:
    """Compute the range-scoped overview over the active paper-trading sessions.

    Aggregates per-session performance (series + range pnl/fees), the AI-automation
    summary, recent activity, the range-independent universe balance, and the
    best/worst performers over the range. Succeeds on an empty system, returning
    empty collections and zeroed aggregates rather than raising.
    """
    today = today or datetime.now(tz=UTC).date()
    now = now or datetime.now(tz=UTC)
    start_date = resolve_range_start(range_, today=today)
    start_dt = _range_start_datetime(start_date)
    # One clock call tells us both whether the equity market is open (the badge) and
    # whether the brokerage is reachable at all (else value from snapshots).
    broker_reachable, market_open = _probe_broker(broker)

    active_sessions = paper_trading_service.list_sessions(
        session, status=SessionStatus.ACTIVE, limit=_OVERVIEW_SESSION_LIMIT, owner_ids=owner_ids
    )
    sessions = [
        _session_performance(
            session,
            session_row=row,
            broker=broker,
            start_date=start_date,
            start_dt=start_dt,
            today=today,
            broker_reachable=broker_reachable,
        )
        for row in active_sessions
    ]

    # Union the deterministic strategy-bot rows (``kind='bot'``) into the same
    # overview. Imported lazily so the dashboard module never imports strategy_bots
    # at load time (which would close an import cycle: strategy_bots.service imports
    # the SessionPerformance dataclass from here). Their value-series and
    # contribution dates fold into the overlay floor below, exactly like AI rows.
    from cadence.strategy_bots import service as strategy_bots_service

    sessions.extend(
        strategy_bots_service.dashboard_performances(
            session, range_=range_, today=today, owner_ids=owner_ids
        )
    )
    # Bot orchestrators are one row each, covering their free capital and their bots
    # (which the bot rows above exclude). Lazy for the same import-cycle reason.
    from cadence.bot_orchestrator import dashboard as orchestrator_dashboard

    sessions.extend(
        orchestrator_dashboard.dashboard_performances(
            session, range_=range_, today=today, owner_ids=owner_ids
        )
    )

    label_map = {
        row.id: (row.portfolio_name or row.strategy_key)
        for row in paper_trading_service.list_sessions(
            session, include_archived=True, limit=_OVERVIEW_SESSION_LIMIT, owner_ids=owner_ids
        )
    }

    # Benchmark overlay spans the plotted session era, floored early enough to
    # price every session contribution: the earliest date across the sessions'
    # windowed value series AND every session's contribution effective dates
    # (``None`` when nothing is plotted, which yields empty series). A session that
    # opened before the range start has a contribution earlier than its earliest
    # windowed point; without folding contribution dates in, that contribution
    # would fall before the overlay's anchor and be dropped from the benchmark line.
    session_point_dates = [point.date for perf in sessions for point in perf.points]
    contribution_dates = [
        contribution.effective_date
        for perf in sessions
        for contribution in perf.contributions
    ]
    overlay_floor = min([*session_point_dates, *contribution_dates], default=None)

    return DashboardOverview(
        range=range_,
        sessions=sessions,
        automation=_automation_summary(
            session,
            active_sessions=active_sessions,
            start_dt=start_dt,
            now=now,
            owner_ids=owner_ids,
            include_recommender_health=include_recommender_health,
        ),
        recent_activity=_recent_activity(
            session, start_dt=start_dt, label_map=label_map, owner_ids=owner_ids
        ),
        universe_balances=_universe_balances(session),
        universe_performers=_universe_performers(
            session, range_=range_, today=today
        ),
        benchmark_series=_benchmark_overlays(session, floor=overlay_floor),
        market_open=market_open,
        tick_health=_tick_health(session, market_open=market_open, now=now),
        broker_reachable=broker_reachable,
    )


def _tick_health(session: Session, *, market_open: bool, now: datetime) -> TickHealth:
    """Latest bot tick, whether ticks are stale, and the failing bots (range-free)."""
    # Imported lazily: strategy_bots.service imports this module (see above).
    from cadence.strategy_bots import service as strategy_bots_service

    run = strategy_bots_service.latest_tick_run(session)
    latest = (
        LatestTick(
            ran_at=run.ran_at,
            market_open=run.market_open,
            processed=run.processed,
            skipped=run.skipped,
            failed=run.failed,
            reconciled=run.reconciled,
            error=run.error,
        )
        if run is not None
        else None
    )
    max_age = timedelta(minutes=settings.BOT_TICK_STALE_MINUTES)
    stale = market_open and (latest is None or now - latest.ran_at > max_age)
    failing = [
        FailingBot(
            id=bot.id,
            display_name=strategy_bots_service.bot_display_name(bot),
            consecutive_failures=bot.consecutive_failures,
            last_failure_at=bot.last_failure_at,
            last_failure_error=bot.last_failure_error,
        )
        for bot in strategy_bots_service.failing_bot_sessions(session)
    ]
    return TickHealth(latest=latest, stale=stale, failing_bots=failing)
