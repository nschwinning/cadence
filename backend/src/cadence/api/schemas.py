"""Pydantic v2 response/request schemas for the API."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from cadence.ai_portfolio.constants import RuleVersion
from cadence.assets.category import AssetList, AssetScope, AssetUniverse, UniverseKey
from cadence.backtests.constants import (
    DEFAULT_FEE_BPS,
    DEFAULT_INITIAL_CAPITAL,
    DEFAULT_SLIPPAGE_BPS,
    DEFAULT_TEST_SHARE,
    PORTFOLIO_DEFAULT_FEED,
    PORTFOLIO_MIN_CAPITAL,
    BacktestBarSize,
    BacktestKind,
    BacktestSegment,
    BacktestStatus,
    PortfolioSeries,
)
from cadence.backtests.documents import BacktestSettings, Coverage
from cadence.backtests.portfolio_documents import PortfolioFigures, PortfolioSettings
from cadence.backtests.portfolio_figures import Measure
from cadence.config import settings
from cadence.dashboard.constants import DashboardRange
from cadence.paper_trading.constants import (
    RETIRED_AI_MODELS,
    AIModel,
    Benchmark,
    RebalanceCadence,
    schedule_mode_to_cadence,
)
from cadence.portfolios.constants import PortfolioSource, RiskProfile
from cadence.recommendations.constants import RunTarget
from cadence.savings_plans.constants import PaymentOutcome, SavingsPlanFrequency
from cadence.savings_plans.errors import InvalidSavingsPlanError
from cadence.savings_plans.schedule import SavingsPlanTerms, validate_terms
from cadence.strategy_bots.constants import BotValueResolution, MarketDataFeed
from cadence.universe.constants import UNIVERSES
from cadence.watchlist.constants import (
    MAX_TARGET_PERCENT,
    MIN_TARGET_PERCENT,
    UpdateStatus,
)

# Churn-control bounds, shared by the build request and the post-build change.
ChurnMinTradeUsd = Annotated[float, Field(ge=0, le=1_000_000)]
ChurnDriftBand = Annotated[float, Field(ge=0, le=0.5)]
ChurnMinHoldingDays = Annotated[int, Field(ge=0, le=365)]


class ServiceStatus(str, Enum):
    """Overall service health status."""

    OK = "ok"
    DEGRADED = "degraded"


class DatabaseStatus(str, Enum):
    """Database connectivity status."""

    CONNECTED = "connected"
    DISCONNECTED = "disconnected"


class HealthResponse(BaseModel):
    """Health check payload. Always returned with HTTP 200."""

    status: ServiceStatus
    database: DatabaseStatus


class AssetCreate(BaseModel):
    """Request body for adding an asset by ticker."""

    ticker: str = Field(..., min_length=1, description="Ticker symbol, e.g. AAPL")
    universe: AssetUniverse = Field(
        default=AssetUniverse.SP500,
        description="The universe the asset joins; crypto fits only 'crypto', a stock any other",
    )


class CriterionResult(BaseModel):
    """Outcome of a single eligibility criterion."""

    name: str
    passed: bool
    value: float | None
    threshold: float


class AssetFundamentalsRead(BaseModel):
    """Company fundamentals for an asset, as fetched from SEC EDGAR.

    ``status`` is one of ``available``/``partial``/``unavailable``; ``document``
    is the raw mapped figures + company details (opaque to the API). An
    ``unavailable`` row records that a fetch was attempted but EDGAR had no
    CIK/facts or was unreachable.
    """

    model_config = ConfigDict(from_attributes=True)

    source: str
    status: str
    cik: str | None
    document: dict[str, Any]
    fetched_at: datetime


class FundamentalsRefreshRead(BaseModel):
    """Summary of a quarterly stock-fundamentals refresh run.

    ``stocks_considered`` is the number of stock assets seen; ``refreshed`` is how
    many had their fundamentals upserted without an unexpected error.
    ``available`` / ``partial`` / ``unavailable`` break the refreshed rows down by
    their resulting status.
    """

    model_config = ConfigDict(from_attributes=True)

    stocks_considered: int
    refreshed: int
    available: int
    partial: int
    unavailable: int


class PriceMlRefreshRead(BaseModel):
    """Summary of a price-ML precompute run.

    ``assets_processed`` is how many assets got a fresh stored signal;
    ``assets_failed`` is how many raised during inference (isolated, not fatal);
    ``assets_skipped`` is how many were below the minimum bar count or lacked a
    fully-defined feature row. ``trained`` reports whether this run retrained the
    pooled model (vs. reusing the cached one), and ``model_version`` is the
    version the stored signals were produced with.
    """

    model_config = ConfigDict(from_attributes=True)

    assets_processed: int
    assets_failed: int
    assets_skipped: int
    trained: bool
    model_version: str


class AssetListRead(BaseModel):
    """That an asset is in a list, with its pin and its removal mark there."""

    model_config = ConfigDict(from_attributes=True)

    list: AssetList
    # A pinned universe stock is never removed by the monthly update.
    is_pinned: bool
    # Set while an update is removing the stock from this list.
    removal_requested_at: datetime | None


class AssetRead(BaseModel):
    """Full snapshot of a stored asset, including its eligibility breakdown."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    ticker: str
    name: str | None
    alpaca_symbol: str | None = None
    category: str
    sector: str | None
    exchange: str | None
    currency: str
    # The universes and the watchlist the asset is in.
    lists: list[AssetListRead] = []
    market_cap_usd: float | None
    avg_daily_turnover_usd: float | None
    history_years: float | None
    is_eligible: bool
    criteria_results: list[CriterionResult]
    created_at: datetime
    # Company fundamentals (SEC EDGAR), fetched on creation for every stock asset
    # and refreshed quarterly. ``None`` for assets that have no fundamentals row
    # (e.g. crypto, or a stock not yet reached by a refresh).
    fundamentals: AssetFundamentalsRead | None = None


class AssetPinUpdate(BaseModel):
    """Whether a stock is pinned in a universe."""

    universe: UniverseKey = UniverseKey.SP500
    is_pinned: bool


class ChangedStockRead(BaseModel):
    """A stock an update of the universe or the watchlist changed, and why."""

    ticker: str
    name: str
    reason: str


class WatchlistUpdateRead(BaseModel):
    """One automatic update of the watchlist."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    started_at: datetime
    finished_at: datetime | None
    status: UpdateStatus
    target_size: int
    added: list[ChangedStockRead]
    removed: list[ChangedStockRead]
    error: str | None


class WatchlistUpdateListResponse(BaseModel):
    """A page of watchlist updates (newest first) plus the number of all updates."""

    items: list[WatchlistUpdateRead]
    total: int


class WatchlistStateRead(BaseModel):
    """The watchlist's target, its current size and its last automatic update.

    ``target_percent`` and ``target_size`` are ``None`` while automatic updates are
    off. ``current_size`` leaves out stocks that are being removed.
    """

    model_config = ConfigDict(from_attributes=True)

    target_percent: int | None
    target_size: int | None
    current_size: int
    universe_size: int
    last_update: WatchlistUpdateRead | None


class WatchlistTargetUpdate(BaseModel):
    """The target size in percent of the S&P 500 universe; ``None`` turns updates off."""

    percent: int | None = Field(ge=MIN_TARGET_PERCENT, le=MAX_TARGET_PERCENT)


class UniverseUpdateRead(BaseModel):
    """One automatic update of a universe's stocks."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    universe: UniverseKey
    started_at: datetime
    finished_at: datetime | None
    status: UpdateStatus
    target_stocks: int
    added: list[ChangedStockRead]
    removed: list[ChangedStockRead]
    moved: list[ChangedStockRead]
    error: str | None


class UniverseUpdateListResponse(BaseModel):
    """A page of universe updates (newest first) plus the number of all updates."""

    items: list[UniverseUpdateRead]
    total: int


class UniverseStateRead(BaseModel):
    """The baseline index, the target number of stocks and the last automatic update.

    ``target_stocks`` is ``None`` while automatic updates are off. ``current_stocks``
    leaves out stocks that are being removed.
    """

    model_config = ConfigDict(from_attributes=True)

    universe: UniverseKey
    baseline_index: str
    target_stocks: int | None
    current_stocks: int
    last_update: UniverseUpdateRead | None


class StockUniverseRead(BaseModel):
    """A universe with its index, its allowed and current target, and its size.

    ``current_stocks`` and ``eligible_stocks`` leave out stocks being removed.
    """

    model_config = ConfigDict(from_attributes=True)

    kind: Literal["index"]
    key: UniverseKey
    name: str
    index: str
    benchmark: Benchmark
    min_target_stocks: int
    max_target_stocks: int
    target_stocks: int | None
    current_stocks: int
    eligible_stocks: int
    last_update: UniverseUpdateRead | None


class CryptoUniverseRead(BaseModel):
    """The Crypto universe, which follows no index and has no target."""

    model_config = ConfigDict(from_attributes=True)

    kind: Literal["crypto"]
    key: Literal[AssetUniverse.CRYPTO]
    name: str
    current_assets: int
    eligible_assets: int


UniverseRead = Annotated[StockUniverseRead | CryptoUniverseRead, Field(discriminator="kind")]


class UniverseTargetUpdate(BaseModel):
    """The target number of stocks of a universe; ``None`` turns its updates off."""

    universe: UniverseKey = UniverseKey.SP500
    stocks: int | None

    @model_validator(mode="after")
    def _check_range(self) -> UniverseTargetUpdate:
        universe = UNIVERSES[self.universe]
        if self.stocks is not None and not universe.allows_target(self.stocks):
            raise ValueError(universe.target_range_text)
        return self


class UniverseSalePreview(ChangedStockRead):
    """A stock an update would remove or move, and how many active portfolios would sell it."""

    asset_id: int
    portfolios: int


class UniverseSectorPreview(BaseModel):
    """The stocks of one index sector now and after an update; ``share`` is the goal."""

    model_config = ConfigDict(from_attributes=True)

    sector: str
    share: int
    current: int
    planned: int


class UniversePreviewRead(BaseModel):
    """What an update with this target would change now.

    A stock in ``added`` can be replaced by the next largest one of its sector, because its
    eligibility is only checked by the update.
    """

    target_stocks: int
    current_stocks: int
    planned_stocks: int
    added: list[ChangedStockRead]
    removed: list[UniverseSalePreview]
    moved: list[UniverseSalePreview]
    sectors: list[UniverseSectorPreview]


class AssetListResponse(BaseModel):
    """A page of stored assets plus the total number matching the query.

    ``items`` is the current bounded page (newest first); ``total`` is the count
    of all assets matching the active search, so the client can drive infinite
    scroll and show progress ("Showing X of N").
    """

    items: list[AssetRead]
    total: int


class AssetUniverseEvaluationRead(BaseModel):
    """The AI evaluation of the whole asset universe, with an outdated flag.

    ``outdated`` is computed on read against the current universe fingerprint, so
    it is not an attribute of the stored row and is set explicitly by the router.
    """

    model_config = ConfigDict(from_attributes=True)

    narrative: str
    strengths: list[str]
    concerns: list[str]
    suggestions: list[str]
    generated_at: datetime
    outdated: bool


class AssetUniverseEvaluationResponse(BaseModel):
    """Envelope for the universe evaluation; ``evaluation`` is null when none.

    ``evaluation`` is ``None`` when the universe is empty (nothing to assess yet);
    otherwise it carries the current evaluation and its outdated flag.
    """

    evaluation: AssetUniverseEvaluationRead | None = None


class AssetDetailHistoryPoint(BaseModel):
    """A single point on the asset details price-history chart."""

    date: date
    close: float


class AssetDetailRead(BaseModel):
    """Asset details view: core facts plus a native-currency price history.

    The ``country``/``city``/``employees``/``website``/``volume``/``avg_volume``
    fields back the Company Information panel; each is optional and served as
    ``null`` when the provider did not supply it. ``exchange`` and ``currency``
    are also surfaced in that panel.
    """

    id: int
    lists: list[AssetListRead]
    ticker: str
    name: str | None
    category: str
    sector: str | None
    exchange: str | None
    currency: str
    current_price: float | None
    previous_close: float | None
    short_description: str | None
    country: str | None
    city: str | None
    employees: int | None
    website: str | None
    volume: int | None
    avg_volume: int | None
    price_history: list[AssetDetailHistoryPoint]
    snapshot_date: date
    # Company fundamentals (SEC EDGAR), when a row exists for the asset
    # (watchlist assets today). ``None`` when none has been fetched; surfacing
    # it never triggers a fetch.
    fundamentals: AssetFundamentalsRead | None = None


class RecommendationRunCreate(BaseModel):
    """Request body for starting an asset-recommendation run."""

    count: int = Field(
        ..., ge=1, description="How many new assets to add, upper bound"
    )
    categories: list[str] = Field(
        default_factory=list,
        description="Optional; the universe decides the category, and another one is rejected",
    )
    target: RunTarget = Field(
        default=RunTarget.UNIVERSE,
        description="Which bucket to populate: 'universe' (default) or "
        "'watchlist' (emerging companies; stock-only).",
    )
    universe: AssetUniverse = Field(
        default=AssetUniverse.SP500,
        description="The universe to populate; without effect for the watchlist",
    )
    model: AIModel | None = Field(
        default=None,
        description="AI model to run on (from the shared catalog). Omit to use "
        "the configured default recommender model. An unknown id is rejected.",
    )


class RecommendationCandidateResult(BaseModel):
    """Per-candidate outcome recorded on a run."""

    ticker: str
    outcome: str
    detail: str | None = None


class RecommendationRunRead(BaseModel):
    """A recommendation run: request, status, per-candidate results, and errors."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    status: str
    # Which bucket the run populates ('universe' default, or 'watchlist').
    target: str = RunTarget.UNIVERSE.value
    # The universe a universe run fills.
    universe: AssetUniverse = AssetUniverse.SP500
    # The AI model the run executed on (a catalog AIModel value).
    model: str
    requested_count: int
    requested_categories: list[str]
    prompt: str | None
    tool_call_count: int
    results: list[RecommendationCandidateResult]
    error: str | None


# --------------------------------------------------------------------------- #
# Portfolios
# --------------------------------------------------------------------------- #


class PortfolioCreate(BaseModel):
    """Request body for creating a portfolio."""

    name: str = Field(..., min_length=1, description="Human-readable portfolio name")
    stocks: list[str] = Field(
        ..., min_length=1, description="Tickers (normalized server-side)"
    )
    source: PortfolioSource = Field(
        default=PortfolioSource.MANUAL, description="How the portfolio was created"
    )
    description: str | None = Field(default=None, description="Optional notes")
    risk_profile: RiskProfile | None = Field(
        default=None, description="Optional risk appetite"
    )
    max_allocation_pct: float = Field(
        default=1.0,
        gt=0,
        le=1.0,
        description="Per-position allocation cap in (0, 1]",
    )
    source_run_id: str | None = Field(
        default=None, description="Provenance link (e.g. a recommendation run id)"
    )


class PortfolioStocksUpdate(BaseModel):
    """Request body for replacing a portfolio's ticker list."""

    stocks: list[str] = Field(
        ..., min_length=1, description="New tickers (normalized server-side)"
    )


class PortfolioRead(BaseModel):
    """A stored portfolio."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    stocks: list[str]
    max_allocation_pct: float
    source: str
    risk_profile: str | None
    source_run_id: str | None
    created_at: datetime
    archived_at: datetime | None
    #: The owning user's id and username (``owner`` is ``None`` for the legacy owner
    #: until its first sign-in links it).
    owner_user_id: uuid.UUID | None = None
    owner: str | None = None


class PortfolioListResponse(BaseModel):
    """A list of stored portfolios plus the total number matching the query."""

    items: list[PortfolioRead]
    total: int


# --------------------------------------------------------------------------- #
# Paper trading (read-only)
# --------------------------------------------------------------------------- #


class SavingsPlanInput(BaseModel):
    """A savings plan's terms: amount, frequency and the matching day field."""

    amount: float
    frequency: SavingsPlanFrequency
    weekday: int | None = Field(default=None, description="Monday=0 … Sunday=6 (weekly).")
    day_of_month: int | None = Field(default=None, description="1–28 (monthly).")

    @model_validator(mode="after")
    def _validate_terms(self) -> SavingsPlanInput:
        try:
            validate_terms(self.to_terms())
        except InvalidSavingsPlanError as exc:
            raise ValueError(str(exc)) from exc
        return self

    def to_terms(self) -> SavingsPlanTerms:
        return SavingsPlanTerms(
            amount=self.amount,
            frequency=self.frequency,
            weekday=self.weekday,
            day_of_month=self.day_of_month,
        )


class SavingsPlanUpdate(SavingsPlanInput):
    """Replacement terms for a savings plan, plus its active (not paused) flag."""

    active: bool = True


class SavingsPlanRead(BaseModel):
    """A session's savings plan."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    amount: float
    frequency: SavingsPlanFrequency
    weekday: int | None
    day_of_month: int | None
    active: bool
    next_payment_date: date
    created_at: datetime
    updated_at: datetime


class SavingsPlanPaymentRead(BaseModel):
    """One savings-plan payment: booked as a contribution, or skipped."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    payment_date: date
    amount: float
    outcome: PaymentOutcome
    created_at: datetime


class SavingsPlanBookResponse(BaseModel):
    """Aggregate result of the scheduled savings-plan booking."""

    payments_booked: int
    payments_skipped: int
    skipped_owners: list[SkippedOwnerRead] = Field(default_factory=list)


class PaperTradingSessionRead(BaseModel):
    """A paper-trading session and its running totals."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    portfolio_id: uuid.UUID
    portfolio_name: str | None
    strategy_key: str
    status: str
    allocated_capital: float
    # Total capital contributed to the session (original build capital plus every
    # later increase). Equal to ``allocated_capital`` — surfaced under an explicit
    # name so the UI can label the Capital tile as total contributed capital.
    contributed_capital: float = 0.0
    max_allocation_pct: float
    created_at: datetime
    updated_at: datetime
    last_run_at: datetime | None
    total_trades: int
    total_pnl: float
    session_metadata: dict[str, Any] | None
    schedule_mode: str
    # The session's rebalance cadence ('daily', 'weekly', or 'monthly'), derived
    # from ``schedule_mode`` in ``_populate_asset_types`` below. A legacy session
    # with a non-rebalancing/unknown mode reads as 'daily'.
    rebalance_cadence: str = RebalanceCadence.DAILY.value
    archived_at: datetime | None
    # The rebalance-prompt version frozen onto this session at build time.
    rebalance_prompt_version: int
    # The crypto-rebalance-prompt version frozen at build time (weekend crypto-only run).
    crypto_rebalance_prompt_version: int
    # The benchmark index this session is compared against (a catalog id).
    benchmark: str
    # The AI model this session's runs execute on (a model-catalog id); null for a
    # rules-based portfolio, which uses no AI.
    model: str | None
    # Which asset categories this session may hold: 'stocks', 'crypto', or 'both'.
    # Lives in ``session_metadata["asset_types"]`` (not an ORM column), so it is
    # populated by ``_populate_asset_types`` below; legacy sessions default to 'both'.
    asset_types: str = AssetScope.BOTH.value
    # Whether the session opted into the technical-indicator trend strategy
    # (frozen at build time). False for sessions built before this option existed.
    use_technical_indicators: bool
    # Whether the session opted into the automatic hard stop-loss (frozen at build
    # time). False for sessions built before this option existed.
    stop_loss_enabled: bool
    # The per-session stop-loss threshold (fraction, e.g. 0.15 = 15%) frozen at
    # build time; null when the stop-loss is disabled.
    stop_loss_pct: float | None
    # Whether the session opted into the deterministic risk guardrails (frozen at
    # build time). False for sessions built before this option existed.
    risk_guardrails_enabled: bool
    # The frozen guardrail parameters (fractions, e.g. 0.25 = 25%), null when the
    # guardrails are disabled. The per-asset cap reuses ``max_allocation_pct``
    # above (1.0 = no cap when guardrails off).
    max_asset_class_pct: float | None
    min_positions: int | None
    max_invested_pct: float | None
    # Whether the session opted into learning feedback (frozen at build time). False
    # for sessions built before this option existed.
    learning_feedback_enabled: bool
    # The frozen learning window (number of recent days) shown to the rebalance
    # agent; null when learning feedback is disabled.
    learning_feedback_window: int | None
    # Whether the session opted into the company-fundamentals strategy (frozen at
    # build time). False for sessions built before this option existed.
    use_fundamentals: bool
    # Whether the session opted into the learned price-direction (price-ML) strategy
    # (frozen at build time). False for sessions built before this option existed.
    use_price_ml: bool
    # Whether the session opted into the news-sentiment strategy (frozen at build
    # time). False for sessions built before this option existed.
    use_news_sentiment: bool
    # Whether the session also picks from the watchlist (frozen at build time).
    include_watchlist: bool
    # The universe the session picks its stocks from (frozen at build time).
    universe: UniverseKey
    # Churn control (editable after build). Off with defaults for older sessions.
    churn_control_enabled: bool = False
    churn_min_trade_usd: float = 100.0
    churn_drift_band_pct: float = 0.02
    churn_min_holding_days: int = 5
    # The live money triple, marked to market at request time (all-time / ``Max``
    # basis). Not ORM columns — the router computes them from current quotes via
    # ``session_pnl_triple`` and assigns them after validation, so they default to 0
    # here. ``current_value`` is the net asset value (cash plus open positions at
    # current quotes, net of cumulative fees); ``realised_pnl`` the cumulative gross
    # closed-lot realised P&L (equal to ``total_pnl``); ``unrealised_pnl`` the live
    # mark-to-market gain/loss on open positions.
    current_value: float = 0.0
    realised_pnl: float = 0.0
    unrealised_pnl: float = 0.0
    # Tickers of the open positions, in ticker order.
    holdings: list[str] = []
    # The session's savings plan, or null when it has none.
    savings_plan: SavingsPlanRead | None = None

    @model_validator(mode="after")
    def _populate_asset_types(self) -> PaperTradingSessionRead:
        """Source ``asset_types`` from ``session_metadata`` (not an ORM column).

        ``from_attributes`` cannot auto-fill it because the value lives in the JSON
        metadata dict. Legacy sessions with no recorded scope read as ``both``; an
        unrecognized stored value also falls back to ``both`` rather than erroring.
        """
        scope = (self.session_metadata or {}).get(
            "asset_types", AssetScope.BOTH.value
        )
        try:
            self.asset_types = AssetScope(scope).value
        except ValueError:
            self.asset_types = AssetScope.BOTH.value
        # ``allocated_capital`` is the running total of contributed capital; surface
        # it under the explicit ``contributed_capital`` name for the UI.
        self.contributed_capital = self.allocated_capital
        # Derive the user-facing rebalance cadence from the stored schedule mode;
        # a legacy/non-rebalancing mode reads as 'daily'.
        self.rebalance_cadence = schedule_mode_to_cadence(self.schedule_mode).value
        return self
    #: The owning user's id and username (``owner`` is ``None`` for the legacy owner
    #: until its first sign-in links it).
    owner_user_id: uuid.UUID | None = None
    owner: str | None = None


class PaperTradingSessionListResponse(BaseModel):
    """A list of paper-trading sessions plus the matching total."""

    items: list[PaperTradingSessionRead]
    total: int


class PaperTradeRead(BaseModel):
    """A single recorded paper trade (fill)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    ai_portfolio_event_id: uuid.UUID | None
    ticker: str
    side: str
    quantity: float
    price: float
    notional: float
    signal_type: str
    executed_at: datetime
    order_id: str | None
    order_status: str
    filled_price: float | None
    filled_at: datetime | None


class PaperTradeListResponse(BaseModel):
    """A list of paper trades plus the matching total."""

    items: list[PaperTradeRead]
    total: int


class PaperTradeReconcileRead(BaseModel):
    """Result of reconciling one session's non-terminal orders.

    Carries the per-run counts plus the session's refreshed trades so the client
    can render the updated statuses without a second round-trip.
    """

    trades_seen: int
    trades_reconciled: int
    trades_filled: int
    trades_basis_corrected: int
    trades: list[PaperTradeRead]


class SkippedOwnerRead(BaseModel):
    """An owner whose part of a scheduled job was not run, and why."""

    model_config = ConfigDict(from_attributes=True)

    owner_id: uuid.UUID
    reason: str


class WatchlistJobRead(BaseModel):
    """What one run of the scheduled watchlist job did.

    ``update`` is ``None`` when none was due or the market is closed. ``orders_sent``
    counts the sell orders of portfolios, ``deleted`` names the stocks now gone.
    """

    model_config = ConfigDict(from_attributes=True)

    update: WatchlistUpdateRead | None
    orders_sent: int
    deleted: list[str]
    skipped_owners: list[SkippedOwnerRead]


class UniverseJobRead(BaseModel):
    """What one run of the scheduled universe job did.

    ``update`` is ``None`` when none was due or the market is closed. ``orders_sent``
    counts the sell orders of portfolios, ``deleted`` names the stocks now gone.
    """

    model_config = ConfigDict(from_attributes=True)

    update: UniverseUpdateRead | None
    orders_sent: int
    deleted: list[str]
    skipped_owners: list[SkippedOwnerRead]


class AIDailyReconcileResponse(BaseModel):
    """Aggregate result of the scheduled cross-session reconciliation."""

    sessions_reconciled: int
    trades_reconciled: int
    #: AI order-journal records booked into their portfolio by this pass.
    orders_booked: int = 0
    #: Owners whose part of the job was not run (e.g. missing keys), with the reason.
    skipped_owners: list[SkippedOwnerRead] = Field(default_factory=list)


class SessionRunRead(BaseModel):
    """A record of a single session run."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    # The AI build/rebalance event that produced this run, when applicable
    # (null for stop-loss and scheduled/manual runs).
    ai_portfolio_event_id: uuid.UUID | None
    run_at: datetime
    signals_scanned: int
    signals_actionable: int
    orders_executed: int
    orders_skipped: int
    details: list[dict[str, Any]] | None
    status: str
    run_trigger: str
    duration_ms: int | None


class SessionRunListResponse(BaseModel):
    """A list of session runs plus the matching total."""

    items: list[SessionRunRead]
    total: int


class ClosedPositionRead(BaseModel):
    """A closed position with realized P&L."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    ai_portfolio_event_id: uuid.UUID | None
    ticker: str
    quantity: float
    entry_price: float
    exit_price: float
    entry_date: datetime
    exit_date: datetime
    realized_pnl: float
    return_pct: float
    holding_days: int


class ClosedPositionListResponse(BaseModel):
    """A list of closed positions plus the matching total."""

    items: list[ClosedPositionRead]
    total: int


class SessionValueSnapshotRead(BaseModel):
    """An end-of-day portfolio-value snapshot for a session."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    snapshot_date: date
    total_value: float
    cash_value: float
    positions_value: float
    daily_pnl: float
    daily_pnl_pct: float
    positions: list[dict[str, Any]]
    created_at: datetime
    # Rebased buy-and-hold value of the session's benchmark as of this snapshot's
    # date (allocated capital in the benchmark, rebased to the session start), or
    # ``None`` when the benchmark has no stored price on or before that date.
    benchmark_value: float | None = None


class SessionValueHistoryResponse(BaseModel):
    """A session's value snapshots (oldest first) plus the matching total."""

    items: list[SessionValueSnapshotRead]
    total: int


class SessionValueComparisonPoint(BaseModel):
    """A single (date, total value) point of a session's value history."""

    model_config = ConfigDict(from_attributes=True)

    snapshot_date: date
    total_value: float


class SessionValueComparisonSeries(BaseModel):
    """One session's value series for the multi-session comparison chart.

    ``label`` is the session's portfolio name, falling back to its strategy key.
    ``points`` is ordered oldest date first and is empty when the session has no
    snapshots yet. Return percentage is derived by the client from ``total_value``
    and ``allocated_capital``.
    """

    model_config = ConfigDict(from_attributes=True)

    session_id: uuid.UUID
    label: str
    allocated_capital: float
    points: list[SessionValueComparisonPoint]


class SessionValueComparisonResponse(BaseModel):
    """Every non-archived session's value series, for the comparison chart."""

    sessions: list[SessionValueComparisonSeries]


class SessionGroupPerformance(BaseModel):
    """Performance attribution for one sector/category group within a session.

    ``key`` is the sector or category name (or the "No sector"/"Unknown" sentinel
    bucket). ``realized_pnl`` is the group's cumulative closed-position P&L,
    ``unrealized_pnl`` the live mark-to-market on its open positions, ``total_pnl``
    their sum, and ``market_value`` the group's open-position market value.
    ``return_pct`` is ``total_pnl`` over the group's invested cost basis, or ``None``
    when that basis is zero (unavailable rather than divide-by-zero).
    """

    model_config = ConfigDict(from_attributes=True)

    key: str
    market_value: float
    realized_pnl: float
    unrealized_pnl: float
    total_pnl: float
    return_pct: float | None


class SessionSectorPerformanceRead(BaseModel):
    """A session's P&L attributed to sectors and to categories."""

    by_sector: list[SessionGroupPerformance]
    by_category: list[SessionGroupPerformance]


class PaperTradingSessionKpisRead(BaseModel):
    """A session's live performance KPIs.

    ``current_value`` is the live net asset value (net of fees);
    ``unallocated_cash`` the portion of that value currently held as cash (live value
    minus marked-to-market positions value); ``realised_pnl``
    the cumulative gross realised P&L; ``unrealised_pnl`` the live mark-to-market on
    open positions; ``total_fees`` the cumulative transaction cost;
    ``daily_avg_orders`` the number of recorded orders (trades) divided by the
    number of recorded daily value snapshots (``None`` until the session has a
    snapshot);
    ``total_return`` the absolute gain/loss versus allocated capital and
    ``total_return_pct`` the same as a fraction; ``sharpe_ratio`` is ``None`` until
    the session has accumulated enough daily history. ``benchmark`` is the session's
    benchmark id; ``benchmark_return_pct`` the benchmark's fractional return over the
    session's period and ``excess_return_pct`` the session's return minus it;
    ``excess_return`` is that excess in absolute terms (net-of-fees dollar gain minus
    the benchmark's dollar gain on the same capital). All three are ``None`` when the
    benchmark has insufficient stored prices.

    ``max_drawdown`` is the largest peak-to-trough decline of the daily NAV series as
    a non-negative fraction (``None`` without snapshots). ``win_rate`` is the fraction
    of closed positions with realised P&L > 0; ``average_win``/``average_loss`` the
    mean realised P&L of winning/losing closed positions; ``best_trade``/``worst_trade``
    the max/min realised P&L. The trade figures are ``None`` with no closed positions,
    and a win/loss average is ``None`` when that side has no members.
    """

    current_value: float
    unallocated_cash: float
    realised_pnl: float
    unrealised_pnl: float
    total_fees: float
    daily_avg_orders: float | None
    total_return: float
    total_return_pct: float
    sharpe_ratio: float | None
    benchmark: str
    benchmark_return_pct: float | None
    excess_return_pct: float | None
    excess_return: float | None
    max_drawdown: float | None
    win_rate: float | None
    average_win: float | None
    average_loss: float | None
    best_trade: float | None
    worst_trade: float | None
    #: Cumulative AI (LLM) cost in USD attributed to this session's rebalance
    #: runs, from the model proxy's spend log. ``None`` when the cost source is
    #: unconfigured or has no attributed spend for the session.
    ai_cost_usd: float | None


class AIDailySnapshotResponse(BaseModel):
    """Result of the daily snapshot fan-out: how many sessions were snapshotted."""

    sessions_snapshotted: int
    session_ids: list[uuid.UUID] = Field(default_factory=list)
    #: Owners whose part of the job was not run (e.g. missing keys), with the reason.
    skipped_owners: list[SkippedOwnerRead] = Field(default_factory=list)


class AIDailyRunSnapshotResponse(BaseModel):
    """Result of the daily-run learning-snapshot assembly: how many were recorded.

    The consolidated learning rows themselves are backend-only and never returned —
    only the count and the affected session ids are surfaced to the cron caller.
    """

    snapshots_recorded: int
    session_ids: list[uuid.UUID] = Field(default_factory=list)


class AIStopLossScanResponse(BaseModel):
    """Result of a stop-loss scan: how many positions were stopped out."""

    positions_stopped: int
    session_ids: list[uuid.UUID] = Field(default_factory=list)
    #: Owners whose part of the job was not run (e.g. missing keys), with the reason.
    skipped_owners: list[SkippedOwnerRead] = Field(default_factory=list)


class TechnicalIndicatorRunResponse(BaseModel):
    """Result of triggering the technical-indicator precompute cron.

    ``started`` is ``False`` when a run was already in flight (the existing run's
    id is returned instead of a new one), so the trigger is safe to call twice.
    """

    run_id: int
    status: str
    started: bool


class IndicatorParamRead(BaseModel):
    """One period/lookback parameter defining an indicator."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    value: int | float


class IndicatorInfoRead(BaseModel):
    """A single indicator in the computed set with its defining parameters."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    params: list[IndicatorParamRead]


class GateConditionRead(BaseModel):
    """One condition of the trend gate; ``threshold`` is null for comparisons
    between two indicators (e.g. SMA50 > SMA200)."""

    model_config = ConfigDict(from_attributes=True)

    description: str
    threshold: float | None = None


class TrendGateConfigRead(BaseModel):
    """The deterministic uptrend gate: regime + momentum conditions, the soft OBV
    bonus, and the missing-indicator rule."""

    model_config = ConfigDict(from_attributes=True)

    description: str
    regime: list[GateConditionRead]
    momentum: list[GateConditionRead]
    obv_bonus: str
    missing_indicator_rule: str


class ReversalFlagInfoRead(BaseModel):
    """One reversal flag and what sets it."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    description: str


class ReversalFlagsConfigRead(BaseModel):
    """The reversal-flag definitions plus their tunable thresholds."""

    model_config = ConfigDict(from_attributes=True)

    flags: list[ReversalFlagInfoRead]
    rsi_overbought: float
    slope_flatten_eps: float


class TechnicalIndicatorConfig(BaseModel):
    """The read-only technical-indicator configuration: the indicator set, the
    trend-gate rules + thresholds, and the reversal-flag definitions."""

    model_config = ConfigDict(from_attributes=True)

    indicators: list[IndicatorInfoRead]
    trend_gate: TrendGateConfigRead
    reversal_flags: ReversalFlagsConfigRead


class WatchlistIndicatorRead(BaseModel):
    """A watchlist asset's short-window technical profile.

    Only the momentum / mean-reversion subset is exposed; the long-window
    indicators and the uptrend trend-gate verdict are omitted because they are
    not a meaningful trading signal for emerging names. When
    ``insufficient_history`` is true the asset has too little history (below the
    minimum-bars floor, or no snapshot yet) and the indicator values are not
    meaningful.
    """

    model_config = ConfigDict(from_attributes=True)

    asset_id: int
    ticker: str
    trading_date: date | None = None
    bar_count: int | None = None
    insufficient_history: bool
    rsi_14: float | None = None
    macd_line: float | None = None
    macd_signal: float | None = None
    macd_hist: float | None = None
    ema_20: float | None = None
    bb_pctb: float | None = None
    bb_width: float | None = None
    hvol_20: float | None = None
    vol_ratio_50: float | None = None
    obv_change_20d: float | None = None
    rev_macd_hist_rollover: bool
    rev_rsi_rollover: bool
    rev_return_decel: bool
    rev_obv_price_divergence: bool


class WatchlistIndicatorsResponse(BaseModel):
    """The short-window technical profiles for every watchlist asset.

    ``min_bars`` is the minimum-history floor (so the client can say "needs ≥ N
    bars"); ``items`` is one entry per watchlist asset, ticker-ordered.
    """

    min_bars: int
    items: list[WatchlistIndicatorRead]


class AssetIndicatorResponse(BaseModel):
    """A single asset's short-window technical profile with the history floor.

    ``min_bars`` is the minimum-history floor (so the client can say "needs ≥ N
    bars"); ``indicator`` is the asset's short-window profile, or ``None`` when
    the asset has no stored snapshot at all. Serves assets of any membership —
    universe and watchlist — since the underlying snapshots are computed
    universe-wide. The long-window indicators and uptrend trend-gate verdict are
    deliberately not exposed here.
    """

    min_bars: int
    indicator: WatchlistIndicatorRead | None = None


class BenchmarkCatalogEntry(BaseModel):
    """One selectable benchmark index: its stable id and display name."""

    id: str
    name: str


class ModelCatalogEntry(BaseModel):
    """One AI model: its stable id, display name and whether it is retired."""

    id: str
    name: str
    retired: bool = False


class SessionModelChangeRequest(BaseModel):
    """Request body for changing a session's AI model."""

    model: str = Field(..., description="A non-retired model id from the catalog")


class ModelMigrateRequest(BaseModel):
    """Request body for moving every active session of the caller between models."""

    from_model: str = Field(..., description="Model the sessions currently use")
    to_model: str = Field(..., description="A non-retired catalog model to move to")


class ModelMigrateResponse(BaseModel):
    """Which sessions a bulk model migration moved."""

    migrated_session_ids: list[uuid.UUID]
    migrated_orchestrator_ids: list[uuid.UUID] = Field(default_factory=list)


class AIBenchmarkIngestResponse(BaseModel):
    """Result of the benchmark price-ingestion cron: rows upserted per benchmark.

    ``benchmarks_ingested`` counts benchmarks that stored at least one row (a
    benchmark whose fetch failed contributes 0 and is not counted);
    ``prices_upserted`` is the total rows upserted across all benchmarks; ``counts``
    breaks the total down by benchmark id. ``asset_closes_upserted`` counts the
    tracked assets' daily closes stored in the same after-close run (0 when that
    ingestion failed).
    """

    benchmarks_ingested: int
    prices_upserted: int
    counts: dict[str, int]
    asset_closes_upserted: int = 0


class SessionBenchmarkChangeRequest(BaseModel):
    """Request body for changing a session's benchmark."""

    benchmark: str = Field(..., description="A benchmark id from the catalog")


class SessionChurnControlChangeRequest(BaseModel):
    """Request body for changing a session's churn-control settings."""

    enabled: bool
    min_trade_usd: ChurnMinTradeUsd = 100.0
    drift_band_pct: ChurnDriftBand = 0.02
    min_holding_days: ChurnMinHoldingDays = 5


class SessionCapitalIncreaseRequest(BaseModel):
    """Request body for increasing a session's capital (increase-only)."""

    amount: float = Field(
        ...,
        gt=0,
        description="Positive amount of capital to add to the session.",
    )


class SessionScopeChangeRequest(BaseModel):
    """Request body for changing a session's asset scope."""

    asset_types: str = Field(
        ...,
        description="Which asset categories the session may hold: "
        "'stocks', 'crypto', or 'both'.",
    )

    @field_validator("asset_types")
    @classmethod
    def _validate_asset_types(cls, value: str) -> str:
        """Reject anything that is not a known :class:`AssetScope` (→ 422)."""
        try:
            return AssetScope(value).value
        except ValueError as exc:
            allowed = ", ".join(scope.value for scope in AssetScope)
            raise ValueError(f"asset_types must be one of: {allowed}") from exc


# --------------------------------------------------------------------------- #
# AI-managed portfolio
# --------------------------------------------------------------------------- #


class AIPortfolioBuildRequest(BaseModel):
    """Request body for building an AI-managed portfolio.

    The build allocates over the entire current asset universe (with bounded
    discovery of new assets), so no candidate ticker list or per-asset/position
    caps are accepted.
    """

    allocated_capital: float = Field(default=10000.0, ge=1000)
    risk_profile: str = Field(default="balanced")
    asset_types: str = Field(
        default=AssetScope.BOTH.value,
        description="Which asset categories the portfolio may hold: "
        "'stocks', 'crypto', or 'both' (default).",
    )
    benchmark: Benchmark | None = Field(
        default=None,
        description="Benchmark index to compare the session against (a catalog "
        "id). Defaults to the configured default benchmark (S&P 500).",
    )
    model: AIModel | None = Field(
        default=None,
        description="AI model the session's runs execute on (a model-catalog id), "
        "frozen on the session. Defaults to the configured default model. A value "
        "outside the catalog, or a retired model, is rejected (422).",
    )
    use_technical_indicators: bool = Field(
        default=False,
        description="Opt this portfolio into the technical-indicator trend "
        "strategy (frozen at build time). When enabled, both the build and daily "
        "rebalances hard-filter candidates through the trend gate and attach "
        "holdings reversal context. Defaults to off (opt-in).",
    )
    stop_loss_enabled: bool = Field(
        default=False,
        description="Opt this portfolio into the automatic hard stop-loss (frozen "
        "at build time). When enabled, a held position is fully exited once its live "
        "price falls to or below avg_cost × (1 − stop_loss_pct). Defaults to off "
        "(opt-in).",
    )
    stop_loss_pct: float | None = Field(
        default=None,
        gt=0,
        lt=1,
        description="Stop-loss threshold as a fraction of weighted-average cost "
        "(e.g. 0.15 = a 15% drop triggers a whole-position exit). Applies only when "
        "stop_loss_enabled is true; defaults to the configured default threshold "
        "when the stop-loss is enabled without an explicit value.",
    )
    risk_guardrails_enabled: bool = Field(
        default=False,
        description="Opt this portfolio into the deterministic risk guardrails "
        "(frozen at build time). When enabled, both the build and daily rebalances "
        "clamp/redistribute/scale the AI's target weights to the caps below. "
        "Defaults to off (opt-in).",
    )
    max_allocation_pct: float | None = Field(
        default=None,
        gt=0,
        le=1,
        description="Maximum fraction of the portfolio any single asset may hold. "
        "Applies only when risk_guardrails_enabled is true; defaults to the "
        "configured default when the guardrails are enabled without an explicit "
        "value.",
    )
    max_asset_class_pct: float | None = Field(
        default=None,
        gt=0,
        le=1,
        description="Maximum fraction of the portfolio any single asset class may "
        "hold. Applies only when risk_guardrails_enabled is true; defaults to the "
        "configured default when enabled without an explicit value.",
    )
    min_positions: int | None = Field(
        default=None,
        ge=1,
        description="Minimum number of positions the AI is asked to hold (a "
        "diversification floor; surfaced rather than fabricated when the AI returns "
        "fewer). Applies only when risk_guardrails_enabled is true; defaults to the "
        "configured default when enabled without an explicit value.",
    )
    max_invested_pct: float | None = Field(
        default=None,
        gt=0,
        le=1,
        description="Maximum fraction of the allocated capital that may be invested "
        "(the remainder is held as a cash buffer). Applies only when "
        "risk_guardrails_enabled is true; defaults to the configured default when "
        "enabled without an explicit value.",
    )
    learning_feedback_enabled: bool = Field(
        default=False,
        description="Opt this portfolio into learning feedback (frozen at build "
        "time). When enabled, each rebalance shows the agent an advisory, "
        "cost-forward summary of the session's own recent daily-run outcomes. "
        "Defaults to off (opt-in).",
    )
    learning_feedback_window: int | None = Field(
        default=None,
        ge=1,
        description="Number of recent daily-run snapshots the rebalance agent is "
        "shown. Applies only when learning_feedback_enabled is true; defaults to the "
        "configured default window when enabled without an explicit value.",
    )
    use_fundamentals: bool = Field(
        default=False,
        description="Opt this portfolio into the company-fundamentals strategy "
        "(frozen at build time). When enabled, each rebalance attaches a per-ticker "
        "company-fundamentals block to the agent's candidates and holdings. Defaults "
        "to off (opt-in).",
    )
    use_price_ml: bool = Field(
        default=False,
        description="Opt this portfolio into the learned price-direction (price-ML) "
        "strategy (frozen at build time). When enabled, each rebalance attaches a "
        "per-ticker learned price-direction block to the agent's candidates and "
        "holdings. Defaults to off (opt-in).",
    )
    use_news_sentiment: bool = Field(
        default=False,
        description="Opt this portfolio into the news-sentiment strategy (frozen at "
        "build time). When enabled, each rebalance attaches a per-ticker "
        "recency-weighted news-tone block to the agent's candidates and holdings. "
        "Defaults to off (opt-in).",
    )
    include_watchlist: bool = Field(
        default=False,
        description="Let the AI also pick from the watchlist, in addition to the portfolio's "
        "universe (frozen at build time). Defaults to off (opt-in).",
    )
    universe: UniverseKey = Field(
        default=UniverseKey.SP500,
        description="The universe the portfolio picks its stocks from. Fixed after the build.",
    )
    churn_control_enabled: bool = Field(
        default=False,
        description="Opt this portfolio into churn control: rebalances hold back "
        "orders below the minimum trade size, inside the drift band, or selling a "
        "position younger than the minimum holding period. Editable after build. "
        "Defaults to off (opt-in).",
    )
    churn_min_trade_usd: ChurnMinTradeUsd = 100.0
    churn_drift_band_pct: ChurnDriftBand = 0.02
    churn_min_holding_days: ChurnMinHoldingDays = 5
    rebalance_cadence: RebalanceCadence = Field(
        default=RebalanceCadence.DAILY,
        description="How often the session is automatically rebalanced: 'daily', "
        "'weekly', or 'monthly' (frozen at build time). Defaults to daily. A value "
        "outside this set is rejected (422).",
    )
    savings_plan: SavingsPlanInput | None = Field(
        default=None,
        description="Optional recurring contribution created with the session. Each "
        "payment is added as cash and invested at the next scheduled rebalance. An "
        "invalid plan rejects the build (422).",
    )

    @field_validator("asset_types")
    @classmethod
    def _validate_asset_types(cls, value: str) -> str:
        """Reject anything that is not a known :class:`AssetScope` (→ 422)."""
        try:
            return AssetScope(value).value
        except ValueError as exc:
            allowed = ", ".join(scope.value for scope in AssetScope)
            raise ValueError(f"asset_types must be one of: {allowed}") from exc

    @field_validator("model")
    @classmethod
    def _reject_retired_model(cls, value: AIModel | None) -> AIModel | None:
        """A retired model cannot be chosen for a new build (→ 422)."""
        if value is not None and value in RETIRED_AI_MODELS:
            raise ValueError(f"model {value.value!r} is retired; choose another model")
        return value

    @model_validator(mode="after")
    def _default_stop_loss_pct(self) -> AIPortfolioBuildRequest:
        """Fill the stop-loss threshold from the configured default when enabled.

        When the build opts into the stop-loss without an explicit threshold, the
        global ``STOP_LOSS_DEFAULT_PCT`` applies. When the stop-loss is off, any
        supplied threshold is dropped so a disabled session never carries one.
        """
        if self.stop_loss_enabled:
            if self.stop_loss_pct is None:
                self.stop_loss_pct = settings.STOP_LOSS_DEFAULT_PCT
        else:
            self.stop_loss_pct = None
        return self

    @model_validator(mode="after")
    def _default_guardrails(self) -> AIPortfolioBuildRequest:
        """Fill guardrail parameters from configured defaults when enabled.

        When the build opts into the guardrails without explicit parameters, the
        global ``GUARDRAIL_DEFAULT_*`` values apply. When the guardrails are off,
        any supplied parameters are dropped so a disabled session never carries them.
        """
        if self.risk_guardrails_enabled:
            if self.max_allocation_pct is None:
                self.max_allocation_pct = settings.GUARDRAIL_DEFAULT_MAX_ASSET_PCT
            if self.max_asset_class_pct is None:
                self.max_asset_class_pct = (
                    settings.GUARDRAIL_DEFAULT_MAX_ASSET_CLASS_PCT
                )
            if self.min_positions is None:
                self.min_positions = settings.GUARDRAIL_DEFAULT_MIN_POSITIONS
            if self.max_invested_pct is None:
                self.max_invested_pct = settings.GUARDRAIL_DEFAULT_MAX_INVESTED_PCT
            if self.asset_types != AssetScope.BOTH.value:
                # A single-class portfolio has nothing to cap per class.
                self.max_asset_class_pct = None
        else:
            self.max_allocation_pct = None
            self.max_asset_class_pct = None
            self.min_positions = None
            self.max_invested_pct = None
        return self

    @model_validator(mode="after")
    def _default_learning_feedback(self) -> AIPortfolioBuildRequest:
        """Fill the learning window from the configured default when enabled.

        When the build opts into learning feedback without an explicit window, the
        configured ``LEARNING_FEEDBACK_DEFAULT_WINDOW`` applies. When learning
        feedback is off, any supplied window is dropped so a disabled session never
        carries one.
        """
        if self.learning_feedback_enabled:
            if self.learning_feedback_window is None:
                self.learning_feedback_window = (
                    settings.LEARNING_FEEDBACK_DEFAULT_WINDOW
                )
        else:
            self.learning_feedback_window = None
        return self


class RulesPortfolioBuildRequest(BaseModel):
    """Request body for building a portfolio managed by the fixed rules instead of AI.

    It holds stocks only, so the scope cannot be chosen. AI options are unknown fields here
    and are rejected (422).
    """

    model_config = ConfigDict(extra="forbid")

    rule_version: RuleVersion = Field(
        default=RuleVersion.WITH_INDICATORS,
        description="'with_indicators' (default) buys and keeps ranked stocks only while "
        "their technical indicators allow it; 'without_indicators' uses the ranking alone. "
        "Fixed after the build.",
    )
    rebalance_cadence: RebalanceCadence = Field(
        default=RebalanceCadence.MONTHLY,
        description="'daily', 'weekly' or 'monthly' (default). Fixed after the build.",
    )
    allocated_capital: float = Field(
        default=DEFAULT_INITIAL_CAPITAL,
        ge=PORTFOLIO_MIN_CAPITAL,
        description=f"Capital in USD, at least {PORTFOLIO_MIN_CAPITAL:,.0f}.",
    )
    benchmark: Benchmark | None = Field(
        default=None, description="Defaults to the configured default benchmark (S&P 500)."
    )
    stop_loss_enabled: bool = Field(
        default=False, description="Not part of the backtested rules, therefore off by default."
    )
    stop_loss_pct: float | None = Field(
        default=None,
        gt=0,
        lt=1,
        description="Defaults to the configured threshold while the stop-loss is on; "
        "ignored while it is off.",
    )
    churn_control_enabled: bool = Field(
        default=True, description="The backtested rules skip small trades, therefore on by default."
    )
    churn_min_trade_usd: ChurnMinTradeUsd = 100.0
    churn_drift_band_pct: ChurnDriftBand = 0.02
    #: 0 because the backtested rules sell without a holding period.
    churn_min_holding_days: ChurnMinHoldingDays = 0
    include_watchlist: bool = Field(
        default=False,
        description="Also rank the watchlist stocks that pass every criterion except the "
        "history. Fixed after the build.",
    )
    universe: UniverseKey = Field(
        default=UniverseKey.SP500,
        description="The universe the portfolio picks its stocks from. Fixed after the build.",
    )
    savings_plan: SavingsPlanInput | None = None

    @model_validator(mode="after")
    def _default_stop_loss_pct(self) -> RulesPortfolioBuildRequest:
        if not self.stop_loss_enabled:
            self.stop_loss_pct = None
        elif self.stop_loss_pct is None:
            self.stop_loss_pct = settings.STOP_LOSS_DEFAULT_PCT
        return self


class AIPortfolioBuildResponse(BaseModel):
    """Accepted response for a queued build."""

    event_id: uuid.UUID
    status: str


class AIRebalanceResponse(BaseModel):
    """Accepted response for a queued (or already-running) rebalance."""

    event_id: uuid.UUID
    status: str
    started: bool


class AIDailyRebalanceResponse(BaseModel):
    """Result of the daily fan-out: which sessions were triggered vs skipped."""

    sessions_triggered: int
    session_ids: list[uuid.UUID] = Field(default_factory=list)
    skipped_already_running: list[uuid.UUID] = Field(default_factory=list)
    #: Freshly-built sessions deferred because their build orders have not yet
    #: filled; picked up by a later trigger once they settle.
    skipped_awaiting_build_fill: list[uuid.UUID] = Field(default_factory=list)
    #: Weekly/monthly sessions whose cadence is not yet due this run (their ISO
    #: week / calendar month has not rolled over since the last rebalance); picked
    #: up by a later trigger once their period boundary is crossed.
    skipped_not_due: list[uuid.UUID] = Field(default_factory=list)
    #: Owners whose part of the job was not run (e.g. missing keys), with the reason.
    skipped_owners: list[SkippedOwnerRead] = Field(default_factory=list)


class AIDailyCryptoRebalanceResponse(AIDailyRebalanceResponse):
    """Result of the weekend crypto-only fan-out.

    Mirrors :class:`AIDailyRebalanceResponse` and adds the crypto-specific skip
    bucket: sessions whose configured asset scope does not include crypto are
    skipped before a job is started, so they never create an AI event.
    """

    #: Sessions skipped before starting a job because their configured asset scope
    #: does not include crypto (stocks-only), regardless of current holdings.
    skipped_not_crypto_scope: list[uuid.UUID] = Field(default_factory=list)


class AIPortfolioEventRead(BaseModel):
    """An AI portfolio event: request, status, agent output, and trade actions."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID | None
    portfolio_id: uuid.UUID | None
    event_type: str
    status: str
    request_payload: dict[str, Any] | None
    result_payload: dict[str, Any] | None
    actions_taken: list[dict[str, Any]] | None
    research: list[dict[str, Any]] | None
    # Per-run trend-decision context (dropped candidates + indicator annotations
    # handed to the AI); null for runs that performed no gating.
    trend_context: dict[str, Any] | None
    # The AI model that produced this run (a model-catalog id); null for historical
    # events and runs that failed before reaching the agent.
    model: str | None = None
    # Orders churn control held back on this run (from ``run_stats``); null when none.
    churn_holds: list[dict[str, Any]] | None = None
    error: str | None
    duration_ms: int | None
    created_at: datetime
    updated_at: datetime
    #: The owning user's id and username (``owner`` is ``None`` for the legacy owner
    #: until its first sign-in links it).
    owner_user_id: uuid.UUID | None = None
    owner: str | None = None


class AIPortfolioRunListResponse(BaseModel):
    """A page of AI runs (build + rebalance events) plus the matching total."""

    items: list[AIPortfolioEventRead]
    total: int


class AIPortfolioEventListResponse(BaseModel):
    """A page of a session's AI-portfolio events plus the matching total."""

    items: list[AIPortfolioEventRead]
    total: int


class CloseReadinessRead(BaseModel):
    """Whether an AI session can be closed right now (equity-market guard)."""

    model_config = ConfigDict(from_attributes=True)

    market_open: bool
    holds_equities: bool
    can_close_now: bool


class AIPortfolioRunDetail(BaseModel):
    """One AI run with the trades it opened and the positions it closed.

    The event carries the run's reasoning (``result_payload``) and research
    transcript; ``trades``/``closed_positions`` are the orders it produced.
    """

    event: AIPortfolioEventRead
    trades: list[PaperTradeRead]
    closed_positions: list[ClosedPositionRead]
    # The rebalance-prompt version frozen onto the run's session, when it has one.
    # Null for an event with no session (e.g. a build that failed before creating it).
    rebalance_prompt_version: int | None = None
    # Whether fixed rules instead of AI manage the portfolio of this run.
    rules_based: bool = False


# --------------------------------------------------------------------------- #
# Dashboard                                                                    #
# --------------------------------------------------------------------------- #
    #: The owning user's id and username (``owner`` is ``None`` for the legacy owner
    #: until its first sign-in links it).
    owner_user_id: uuid.UUID | None = None
    owner: str | None = None


class DashboardBreakdownEntry(BaseModel):
    """One group of a composition breakdown: a display key and its asset count.

    ``key`` is the group value as a display string. Assets with no sector are
    surfaced under the explicit sentinel key "no sector" rather than dropped.
    """

    model_config = ConfigDict(from_attributes=True)

    key: str
    count: int


class AssetUniverseMetrics(BaseModel):
    """Asset-universe size and composition.

    ``by_category``/``by_sector`` are ordered by descending count then key;
    ``by_sector`` reports only sectors that have assets (empty on an empty
    universe). ``eligible + ineligible == total``.
    """

    model_config = ConfigDict(from_attributes=True)

    total: int
    eligible: int
    ineligible: int
    by_category: list[DashboardBreakdownEntry]
    by_sector: list[DashboardBreakdownEntry]


class PaperTradingMetrics(BaseModel):
    """Paper-trading activity: active sessions and recently executed trades."""

    model_config = ConfigDict(from_attributes=True)

    active_sessions: int
    recent_trades: int


class DashboardMetrics(BaseModel):
    """The full dashboard overview payload returned by the endpoint."""

    model_config = ConfigDict(from_attributes=True)

    assets: AssetUniverseMetrics
    portfolio_count: int
    paper_trading: PaperTradingMetrics


# --------------------------------------------------------------------------- #
# Dashboard overview (range-scoped)                                            #
# --------------------------------------------------------------------------- #


class DashboardSessionValuePoint(BaseModel):
    """One (date, value) point of a session's range-windowed value series."""

    model_config = ConfigDict(from_attributes=True)

    date: date
    value: float


class DashboardSessionContribution(BaseModel):
    """One capital contribution to a session: its amount and effective date.

    The session's opening capital plus any later capital increases; the client
    combines these with each benchmark index's prices to build the buy-and-hold
    benchmark comparison line.
    """

    model_config = ConfigDict(from_attributes=True)

    effective_date: date
    amount: float


class DashboardSessionPerformance(BaseModel):
    """A single active session's range-scoped performance data.

    ``pnl``/``fees`` are relative to the selected range; ``realised_pnl`` and
    ``unrealised_pnl`` are the range-relative realised and unrealised partners of
    ``current_value`` (summed closed-lot realised P&L within the range, and the live
    unrealised P&L minus the range-start snapshot baseline), two independent figures
    rather than an additive decomposition of ``pnl``. ``points`` is the value series
    windowed to the range (oldest first) for the client to sum and re-aggregate on
    selection changes without re-fetching. ``contributions`` is the session's opening
    capital plus later capital increases, which the client aggregates into the
    benchmark comparison line. ``benchmark_value`` is the since-inception current USD
    value of a contribution-aware buy-and-hold of those contributions in the session's
    own benchmark (``None`` when unpriceable), which the client aggregates into the
    live excess-return tile.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    allocated_capital: float
    current_value: float
    pnl: float
    realised_pnl: float
    unrealised_pnl: float
    fees: float
    points: list[DashboardSessionValuePoint]
    contributions: list[DashboardSessionContribution]
    benchmark_value: float | None = None
    # Which subsystem produced this row: an AI-driven paper-trading session
    # (``'ai'``, the default for legacy rows), a rules-based portfolio (``'rules'``)
    # or a deterministic strategy bot (``'bot'``). The client badges and routes the row by this discriminator.
    kind: Literal["ai", "rules", "bot", "orchestrator"] = "ai"


class DashboardAutomationRun(BaseModel):
    """A reference to a single AI run for the automation summary."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    status: str
    created_at: datetime
    session_id: uuid.UUID | None = None


class DashboardFailingSession(BaseModel):
    """An active AI session whose most recent rebalance run failed."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    display_name: str
    #: Null for a rules-based portfolio, which uses no AI.
    model: str | None
    model_retired: bool
    error: str | None = None
    failed_at: datetime


class DashboardRetiredModelSession(BaseModel):
    """An active AI session still configured with a retired model."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    display_name: str
    model: str
    kind: Literal["portfolio", "orchestrator"] = "portfolio"


class DashboardRetiredRecommenderModel(BaseModel):
    """The platform recommender model is retired (admins only)."""

    model_config = ConfigDict(from_attributes=True)

    model: str


class DashboardAutomationSummary(BaseModel):
    """Health of the AI rebalance automation, scoped to the selected range."""

    model_config = ConfigDict(from_attributes=True)

    latest_run: DashboardAutomationRun | None = None
    in_flight: bool
    failed_in_range: int
    next_run_approx: datetime
    next_run_is_approximate: bool
    failing_sessions: list[DashboardFailingSession] = Field(default_factory=list)
    retired_model_sessions: list[DashboardRetiredModelSession] = Field(
        default_factory=list
    )
    recommender_model_retired: DashboardRetiredRecommenderModel | None = None


class DashboardActivityEntry(BaseModel):
    """One AI run in the recent-activity feed."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID | None = None
    session_label: str | None = None
    kind: str
    status: str
    created_at: datetime


class DashboardUniverseBalance(BaseModel):
    """Current composition of one universe (range-independent).

    The sector figures are ``None`` for Crypto, which has no sectors.
    """

    model_config = ConfigDict(from_attributes=True)

    universe: AssetUniverse
    name: str
    total: int
    eligible: int
    ineligible: int
    sectors_count: int | None = None
    top_sector_key: str | None = None
    top_sector_share: float | None = None


class DashboardPerformerEntry(BaseModel):
    """One asset's market return over the range, for the performer rankings."""

    model_config = ConfigDict(from_attributes=True)

    asset_id: int
    ticker: str
    name: str | None = None
    return_pct: float


class DashboardUniversePerformers(BaseModel):
    """Best and worst tracked assets by market return over the range."""

    model_config = ConfigDict(from_attributes=True)

    best: list[DashboardPerformerEntry]
    worst: list[DashboardPerformerEntry]


class DashboardBenchmarkPricePoint(BaseModel):
    """One (date, price) point of a benchmark index's closing-price series."""

    model_config = ConfigDict(from_attributes=True)

    date: date
    price: float


class DashboardBenchmarkSeries(BaseModel):
    """One catalog benchmark's price series for the combined-equity overlay.

    ``points`` are raw index closes over the plotted era (not pre-converted to
    dollars); the client combines them with the selected sessions' contributions to
    build a buy-and-hold dollar line summed over those sessions. An index with no
    stored prices in range has an empty ``points`` list rather than being omitted.
    """

    model_config = ConfigDict(from_attributes=True)

    benchmark_id: str
    name: str
    points: list[DashboardBenchmarkPricePoint]


class DashboardFailingBot(BaseModel):
    """A bot session whose latest tick processing failed."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    display_name: str
    consecutive_failures: int
    last_failure_at: datetime | None
    last_failure_error: str | None


class DashboardLatestTick(BaseModel):
    """The most recently recorded bot tick outcome."""

    model_config = ConfigDict(from_attributes=True)

    ran_at: datetime
    market_open: bool
    processed: int
    skipped: int
    failed: int
    reconciled: int
    error: str | None


class DashboardTickHealth(BaseModel):
    """Bot tick health: latest tick, staleness (market open, no recent tick), failing bots."""

    model_config = ConfigDict(from_attributes=True)

    latest: DashboardLatestTick | None
    stale: bool
    failing_bots: list[DashboardFailingBot]


class DashboardOverview(BaseModel):
    """The full range-scoped dashboard overview payload."""

    model_config = ConfigDict(from_attributes=True)

    range: DashboardRange
    sessions: list[DashboardSessionPerformance]
    automation: DashboardAutomationSummary
    recent_activity: list[DashboardActivityEntry]
    universe_balances: list[DashboardUniverseBalance]
    universe_performers: DashboardUniversePerformers
    benchmark_series: list[DashboardBenchmarkSeries]
    market_open: bool
    tick_health: DashboardTickHealth
    broker_reachable: bool = True


# --- Dashboard AI cost per portfolio (all-time, range-independent) ------------


class DashboardPortfolioAiCostRead(BaseModel):
    """One portfolio's all-time cumulative AI cost.

    ``ai_cost_usd`` is ``None`` only when the cost source is unavailable; a
    portfolio with no recorded spend reads as ``0.0``.
    """

    model_config = ConfigDict(from_attributes=True)

    session_id: str
    label: str
    ai_cost_usd: float | None


class DashboardOrchestratorAiCostRead(BaseModel):
    """One active bot orchestrator's all-time AI cost (the sum of its runs).

    ``ai_cost_usd`` is ``None`` only when the cost source is unavailable; an
    orchestrator with no recorded spend reads as ``0.0``.
    """

    model_config = ConfigDict(from_attributes=True)

    orchestrator_id: str
    label: str
    ai_cost_usd: float | None


class DashboardAiCostsRead(BaseModel):
    """Per-portfolio and per-orchestrator AI cost breakdown with a grand total."""

    model_config = ConfigDict(from_attributes=True)

    portfolios: list[DashboardPortfolioAiCostRead]
    orchestrators: list[DashboardOrchestratorAiCostRead] = []
    total_ai_cost_usd: float | None


class DashboardOverlapPairRead(BaseModel):
    """Weight overlap (fraction 0–1) between two AI portfolios' current holdings."""

    model_config = ConfigDict(from_attributes=True)

    a_id: str
    a_label: str
    b_id: str
    b_label: str
    overlap: float
    shared_count: int
    shared_tickers: list[str]


class DashboardCommonHoldingRead(BaseModel):
    """A ticker held by at least two AI portfolios."""

    model_config = ConfigDict(from_attributes=True)

    ticker: str
    holder_count: int
    combined_market_value: float


class DashboardHoldingsOverlapRead(BaseModel):
    """Holdings overlap across the caller's active AI portfolios (current holdings)."""

    model_config = ConfigDict(from_attributes=True)

    portfolio_count: int
    invested_portfolio_count: int
    pairs: list[DashboardOverlapPairRead]
    common_holdings: list[DashboardCommonHoldingRead]


# --- System status -----------------------------------------------------------


class BackendStatusRead(BaseModel):
    """Live-probe status of a single external backend.

    Carries only booleans and non-secret identifiers — never a key, secret, or
    token value. ``reachable`` is ``None`` when no probe was performed (the
    backend is unconfigured, or the broker is in offline/stub mode); ``True`` or
    ``False`` reflect the live probe result.
    """

    model_config = ConfigDict(from_attributes=True)

    name: str
    configured: bool
    identifier: str | None = None
    reachable: bool | None = None
    latency_ms: float | None = None
    detail: str | None = None


class MeRead(BaseModel):
    """The signed-in user's Cadence account."""

    user_id: uuid.UUID
    username: str | None
    is_admin: bool


class EnvironmentRead(BaseModel):
    """This deployment's name, verified account mode and trading permission."""

    model_config = ConfigDict(from_attributes=True)

    environment: str
    configured_mode: Literal["paper", "live", "mock", "unknown"]
    account_mode: Literal["paper", "live", "mock", "unknown"]
    mismatch: bool
    trading_enabled: bool
    #: Why trading is disabled; ``None`` while it is enabled.
    reason: str | None
    #: Whether this deployment offers backtests.
    backtests_enabled: bool
    #: Whether this deployment offers building rules-based portfolios.
    rules_portfolios_offered: bool


class SystemStatusRead(BaseModel):
    """Aggregated live status of every external backend the app depends on."""

    model_config = ConfigDict(from_attributes=True)

    backends: list[BackendStatusRead]


# --- Brokerage account -------------------------------------------------------


class AccountFiguresRead(BaseModel):
    """Live broker account balances."""

    model_config = ConfigDict(from_attributes=True)

    cash: float
    #: Margin buying power as the broker reports it (up to 4× equity intraday).
    buying_power: float
    portfolio_value: float
    currency: str
    #: What can be bought without margin; null when the broker does not report it.
    cash_buying_power: float | None


class AccountCashContributorRead(BaseModel):
    """One holder of cash Cadence considers committed."""

    model_config = ConfigDict(from_attributes=True)

    kind: Literal["portfolio", "bot", "orchestrator", "returning_bot"]
    id: str
    label: str
    amount: float


class AccountCashCheckRead(BaseModel):
    """Committed cash vs the account's cash (``difference`` = account − committed)."""

    model_config = ConfigDict(from_attributes=True)

    contributors: list[AccountCashContributorRead]
    committed_total: float
    #: Free cash: the reported cash minus short-sale proceeds.
    account_cash: float
    difference: float
    shortfall: bool
    reported_cash: float
    short_proceeds: float


class AccountOpenOrderRead(BaseModel):
    """An open order in the broker account."""

    model_config = ConfigDict(from_attributes=True)

    order_id: str | None
    symbol: str
    side: str
    quantity: float
    order_type: str
    status: str
    submitted_at: datetime | None


class LikelySourceRead(BaseModel):
    """Where a discrepancy most likely comes from: an owner, correction, action or unexplained."""

    model_config = ConfigDict(from_attributes=True)

    kind: Literal[
        "owner", "correction", "untracked", "corporate_action", "fee_residue", "unexplained"
    ]
    label: str
    owner_kind: str | None = None
    owner_id: uuid.UUID | None = None


class AssignmentRead(BaseModel):
    """A manual assignment of a discrepancy to an owner (an audit record only)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    symbol: str
    kind: Literal["orphan", "shortfall", "short"]
    quantity: float
    owner_kind: Literal["ai_session", "bot", "external"]
    owner_id: uuid.UUID | None
    owner_label: str
    note: str | None
    created_by: str
    created_at: datetime
    closed_at: datetime | None
    closed_reason: Literal["cleared", "superseded", "fixed", "resolved"] | None
    changed: bool


class AccountPositionRead(BaseModel):
    """Broker vs Cadence quantity for one symbol, with its orphan classification."""

    model_config = ConfigDict(from_attributes=True)

    symbol: str
    asset_class: str
    broker_quantity: float
    cadence_quantity: float
    orphan_quantity: float
    market_value: float | None
    status: Literal["matched", "orphan", "shortfall", "short"]
    pending_order: bool
    flattenable: bool
    restorable: bool
    restore_quantity: float
    write_off_eligible: bool
    write_off_quantity: float
    awaiting_booking: bool = False
    likely_source: LikelySourceRead | None = None
    assignment: AssignmentRead | None = None


class OrderEntryRead(BaseModel):
    """One journaled order: quantities, fill, broker status, display state and drift."""

    model_config = ConfigDict(from_attributes=True)

    client_order_id: str
    created_at: datetime
    ticker: str
    side: str
    purpose: str
    quantity: float
    filled_quantity: float | None
    booked_quantity: float | None
    filled_price: float | None
    broker_status: str | None
    state: Literal["pending", "booked", "closed_out"]
    drift: bool
    owner_kind: str
    owner_id: uuid.UUID | None
    owner_label: str


class OrderListResponse(BaseModel):
    """One page of journaled orders plus the total matching count."""

    items: list[OrderEntryRead]
    total: int


class AccountUnresolvedOrderRead(BaseModel):
    """A journaled order not yet booked or closed out."""

    model_config = ConfigDict(from_attributes=True)

    client_order_id: str
    owner_kind: str
    owner_label: str
    ticker: str
    side: str
    quantity: float
    state: str
    broker_status: str | None
    error: str | None
    created_at: datetime


class AccountRead(BaseModel):
    """The Account page payload; sections are empty when the broker is unavailable."""

    model_config = ConfigDict(from_attributes=True)

    broker_available: bool
    reason: str | None
    account: AccountFiguresRead | None
    cash_check: AccountCashCheckRead | None
    open_orders: list[AccountOpenOrderRead]
    positions: list[AccountPositionRead]
    unresolved_orders: list[AccountUnresolvedOrderRead]


class AccountFlattenRequest(BaseModel):
    """Which symbol to flatten or restore (``None`` = all). Quantities are never accepted."""

    model_config = ConfigDict(extra="forbid")

    symbol: str | None = None


class EvidenceRead(BaseModel):
    """One attribution evidence item; ``effect`` is in broker-minus-Cadence units."""

    model_config = ConfigDict(from_attributes=True)

    kind: Literal[
        "fill_drift",
        "pending_order",
        "correction",
        "untracked_order",
        "corporate_action",
        "fee_residue",
        "unexplained",
    ]
    at: datetime | None
    description: str
    effect: float
    owner_kind: str | None
    owner_id: uuid.UUID | None
    owner_label: str | None
    reference: str | None


class AttributionRead(BaseModel):
    """The evidence explaining one symbol's discrepancy and its likely source."""

    model_config = ConfigDict(from_attributes=True)

    symbol: str
    status: Literal["orphan", "shortfall", "short"]
    broker_quantity: float
    cadence_quantity: float
    discrepancy: float
    evidence: list[EvidenceRead]
    likely_source: LikelySourceRead | None
    broker_evidence_available: bool


class DiscrepancyRead(BaseModel):
    """A symbol's attribution (``None`` when matched), open assignment and history."""

    symbol: str
    attribution: AttributionRead | None
    assignment: AssignmentRead | None
    history: list[AssignmentRead]


class AssignmentCreate(BaseModel):
    """Assign the symbol's current discrepancy; ``owner_id`` is ignored for ``external``."""

    model_config = ConfigDict(extra="forbid")

    owner_kind: Literal["ai_session", "bot", "external"]
    owner_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=500)


class AccountFlattenOutcomeRead(BaseModel):
    """Per-symbol result of a flatten action."""

    model_config = ConfigDict(from_attributes=True)

    symbol: str
    result: Literal["sold", "bought", "written_off", "skipped", "failed"]
    quantity: float | None
    order_id: str | None
    reason: str | None


class AccountFlattenResponse(BaseModel):
    """Outcomes of a flatten or restore action, one per targeted symbol."""

    outcomes: list[AccountFlattenOutcomeRead]


class AdminSettingsRead(BaseModel):
    """Platform settings an admin can change: the effective recommender model and the catalog."""

    recommender_model: str
    recommender_model_source: Literal["setting", "env"]
    recommender_model_retired: bool
    models: list[ModelCatalogEntry]


class RecommenderModelUpdate(BaseModel):
    """Request body for changing the platform recommender model."""

    model: str = Field(..., description="A non-retired model id from the catalog")


class AccountReconcileResponse(BaseModel):
    """Outcome of an on-demand order reconciliation pass."""

    model_config = ConfigDict(from_attributes=True)

    booked: int
    closed: int
    remaining: int


# --- Strategy bots -----------------------------------------------------------


class BotStrategyCatalogEntry(BaseModel):
    """A registered bot strategy, its explanation, and its default parameter schema."""

    key: str
    display_name: str
    explanation: str
    required_history: int
    params_schema: dict[str, Any]


class BotPresetRead(BaseModel):
    """A fixed course-recipe bot preset (risk values are fractions, 0.01 = 1%)."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    display_name: str
    description: str
    course_ref: str
    strategy_key: str
    strategy_params: dict[str, Any]
    take_profit_pct: float | None
    stop_loss_pct: float | None
    drawdown_stop_pct: float
    is_default: bool


def _named_universe(value: object) -> object:
    if isinstance(value, bool):
        return UniverseKey.SP500 if value else None
    return value


class BotSessionCreateRequest(BaseModel):
    """Request to create a strategy-bot session over a set of universe equities.

    The traded set is either an explicit ``tickers`` list or, when ``whole_universe``
    names a universe, its eligible stocks at creation (``true`` stands for the S&P 500). The sizing
    fields are optional; each falls back to the configured default when omitted.

    With ``preset_key`` the session starts from that preset: ``strategy_key`` may be
    omitted (or must match the preset's strategy), and any of ``strategy_params`` /
    ``take_profit_pct`` / ``stop_loss_pct`` / ``drawdown_stop_pct`` left out of the
    request takes the preset's value; sending one (including ``null`` to turn
    take-profit / stop-loss off) overrides it.
    """

    strategy_key: str | None = None
    preset_key: str | None = None
    tickers: list[str] | None = None
    whole_universe: Annotated[UniverseKey | None, BeforeValidator(_named_universe)] = None
    initial_capital: float = Field(gt=0)
    benchmark: str
    strategy_params: dict[str, Any] | None = None
    label: str | None = None
    take_profit_pct: float | None = Field(default=None, gt=0)
    stop_loss_pct: float | None = Field(default=None, gt=0)
    drawdown_stop_pct: float | None = Field(default=None, gt=0)
    cash_buffer_pct: float | None = Field(default=None, ge=0, lt=1)
    sizing_method: str | None = None
    risk_pct: float | None = Field(default=None, gt=0, lt=1)
    atr_period: int | None = Field(default=None, gt=0)
    atr_k: float | None = Field(default=None, gt=0)
    max_position_pct: float | None = Field(default=None, gt=0, le=1)
    max_positions: int | None = Field(default=None, gt=0)


class BotSymbolRead(BaseModel):
    """One eligible universe equity in a session's tradable symbol set."""

    model_config = ConfigDict(from_attributes=True)

    # None once the asset left the universe.
    asset_id: int | None
    ticker: str
    alpaca_symbol: str


class BotPositionRead(BaseModel):
    """One open long position held by a bot session."""

    model_config = ConfigDict(from_attributes=True)

    # None once the asset left the universe.
    asset_id: int | None
    ticker: str
    alpaca_symbol: str
    quantity: float
    avg_price: float
    opened_at: datetime
    # Set when an exit was refused because the account holds less; None otherwise.
    exit_blocked_at: datetime | None = None


class BotSessionRead(BaseModel):
    """A strategy-bot session with its configuration, symbol set, and open positions."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    strategy_key: str
    label: str | None
    status: str
    benchmark: str
    initial_capital: float
    allocated_capital: float
    cash: float
    #: Live value (cash + marked-to-market positions, freshest observation). Not an ORM
    #: attribute; the router sets it per row from ``service.bot_current_value``.
    current_value: float = 0.0
    #: End-of-day value: the session's latest daily snapshot total value, or ``None``
    #: until a snapshot exists. Not an ORM attribute; set per row by the router from
    #: ``service.bot_eod_value``.
    eod_value: float | None = None
    sizing_method: str
    risk_pct: float
    atr_period: int
    atr_k: float
    max_position_pct: float
    max_positions: int
    strategy_params: dict[str, Any]
    take_profit_pct: float | None
    stop_loss_pct: float | None
    drawdown_stop_pct: float
    cash_buffer_pct: float
    peak_value: float
    preset_key: str | None
    preset_customized: bool
    origin: str
    #: The name the bot is shown under (label, else preset/strategy name · traded set).
    #: Not an ORM attribute; set by the router.
    display_name: str = ""
    #: The bot orchestrator that deployed the session (null for manual sessions).
    orchestrator_id: uuid.UUID | None
    #: That orchestrator's label. Not an ORM attribute; set by the router.
    orchestrator_label: str | None = None
    symbols: list[BotSymbolRead]
    positions: list[BotPositionRead]
    total_trades: int
    realised_pnl: float
    total_fees: float
    created_at: datetime
    updated_at: datetime
    last_tick_at: datetime | None
    archived_at: datetime | None
    #: Tick failure state (cleared by the next successful tick).
    last_failure_at: datetime | None = None
    last_failure_error: str | None = None
    consecutive_failures: int = 0
    #: The owning user's id and username (``owner`` is ``None`` for the legacy owner
    #: until its first sign-in links it).
    owner_user_id: uuid.UUID | None = None
    owner: str | None = None


class BotSessionListResponse(BaseModel):
    """A list of strategy-bot sessions plus the matching total."""

    items: list[BotSessionRead]
    total: int


class TradeExtremeRead(BaseModel):
    """A single closed round-trip trade: its ticker, realized P&L, and exact fills."""

    model_config = ConfigDict(from_attributes=True)

    ticker: str
    realised_pnl: float
    quantity: float
    entry_price: float
    entry_at: datetime
    exit_price: float
    exit_at: datetime


class BotKpisRead(BaseModel):
    """Performance KPIs for a bot session, from its own ledger + snapshots."""

    model_config = ConfigDict(from_attributes=True)

    current_value: float
    #: Available (free, uninvested) cash — the balance not deployed in open positions.
    cash: float
    allocated_capital: float
    total_return: float
    total_return_pct: float
    realised_pnl: float
    unrealised_pnl: float
    total_fees: float
    total_trades: int
    max_drawdown: float
    sharpe_ratio: float | None
    #: Best and worst closed round-trip by realized P&L; ``None`` until a position
    #: has been closed (no completed exit yet).
    best_trade: TradeExtremeRead | None = None
    worst_trade: TradeExtremeRead | None = None
    #: The session's benchmark id, its since-inception buy-and-hold return fraction,
    #: and the session's excess return fraction (total return minus the benchmark's).
    #: The two fractions are ``None`` until the session has a snapshot and the benchmark
    #: has usable stored closes.
    benchmark: str
    benchmark_return_pct: float | None = None
    excess_return_pct: float | None = None
    #: End-of-day value: the session's latest daily snapshot total value, or ``None``
    #: until a snapshot exists. Distinct from ``current_value``, which tracks the
    #: freshest observation (an intraday value point when newer than the snapshot).
    eod_value: float | None = None
    #: When the current value was captured (an intraday value point or a daily
    #: snapshot), or ``None`` before any observation.
    value_as_of: datetime | None = None
    #: True when the current value came from an intraday value point.
    value_is_intraday: bool = False


class SessionSummaryStatsRead(BaseModel):
    """The curated stats block of a stopped session's summary."""

    model_config = ConfigDict(from_attributes=True)

    #: Why/when the session stopped; ``None`` for sessions stopped before stop
    #: metadata was recorded.
    stop_reason: str | None = None
    stopped_at: datetime | None = None
    started_at: datetime
    lifespan_days: int
    final_value: float
    allocated_capital: float
    total_return: float
    total_return_pct: float
    realised_pnl: float
    peak_value: float
    max_drawdown: float
    trade_count: int
    #: Share of closed round-trips with positive realized P&L; ``None`` with no
    #: closed trades.
    win_rate: float | None = None
    best_trade: TradeExtremeRead | None = None
    worst_trade: TradeExtremeRead | None = None
    benchmark: str
    benchmark_return_pct: float | None = None
    excess_return_pct: float | None = None


class BotSessionSummaryRead(BaseModel):
    """A stopped session's summary: its stats block plus the cached AI narrative."""

    model_config = ConfigDict(from_attributes=True)

    stats: SessionSummaryStatsRead
    #: The cached AI narrative (markdown); ``None`` when not yet generated or the
    #: agent failed on this view (the stats still render).
    narrative: str | None = None
    model: str | None = None
    generated_at: datetime | None = None


class BotTradeRead(BaseModel):
    """A single fill recorded by the bot engine."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bot_session_id: uuid.UUID
    side: str
    ticker: str
    quantity: float
    filled_price: float | None
    fees: float
    reason: str | None
    order_id: str | None
    status: str
    created_at: datetime


class BotTradeListResponse(BaseModel):
    """A list of bot trades plus the matching total."""

    items: list[BotTradeRead]
    total: int


class BotTickDecisionItemRead(BaseModel):
    """What one tick decided for one symbol or position, and why."""

    ticker: str
    phase: str
    outcome: str
    reason: str


class BotTickDecisionRead(BaseModel):
    """One tick's decisions for a bot session."""

    ticked_at: datetime
    skipped: bool
    outcome_counts: dict[str, int]
    decisions: list[BotTickDecisionItemRead]


class BotTickDecisionListResponse(BaseModel):
    """A page of tick decisions plus the tick count and outcome totals over all ticks."""

    items: list[BotTickDecisionRead]
    total: int
    outcome_totals: dict[str, int]


class BotValuePointRead(BaseModel):
    """One timestamped portfolio-value point of a bot session's value history.

    Resolution-agnostic: intraday points carry their capture time, daily/monthly
    points carry an end-of-day timestamp derived from the snapshot date.
    """

    model_config = ConfigDict(from_attributes=True)

    timestamp: datetime
    total_value: float
    realised_pnl: float
    unrealised_pnl: float


class BotValueHistoryResponse(BaseModel):
    """A bot session's value history at a resolution, plus the matching total."""

    items: list[BotValuePointRead]
    total: int
    resolution: BotValueResolution


class BotTickResponse(BaseModel):
    """Outcome of one cron-triggered bot tick."""

    market_open: bool
    processed: int
    skipped: int
    #: Positions of stopped / archived sessions sold to flatten them this tick.
    flattened: int = 0
    #: Sessions whose processing failed this tick (rolled back alone).
    failed: int = 0
    #: Previously unrecorded orders booked by the tick's reconciliation pass.
    reconciled: int = 0
    #: Owners whose part of the job was not run (e.g. missing keys), with the reason.
    skipped_owners: list[SkippedOwnerRead] = Field(default_factory=list)


class BotSnapshotResponse(BaseModel):
    """Outcome of one cron-triggered daily bot-snapshot run."""

    snapshots: int
    #: Unrecorded bot orders booked by the reconciliation pass that opens the run.
    reconciled: int = 0
    #: Active orchestrators snapshotted (and sent their daily push) after the bots.
    orchestrator_snapshots: int = 0
    #: Owners whose part of the job was not run (e.g. missing keys), with the reason.
    skipped_owners: list[SkippedOwnerRead] = Field(default_factory=list)


# --- Bot orchestrator --------------------------------------------------------------


class BotOrchestratorCreateRequest(BaseModel):
    """Request to deploy a bot orchestrator. Ranges are validated by the service."""

    label: str
    capital: float = Field(gt=0)
    max_parallel_bots: int = 3
    max_bot_share: float = 0.5
    max_tickers_per_bot: int = 5
    #: Whole days without a trade after which a flat bot is retired; 0 = never.
    idle_retire_days: int = Field(default=14, ge=0, le=365)
    cadence: str = "daily"
    model: str | None = None
    benchmark: str = "SP500"


class OrchestratorBotRead(BaseModel):
    """One bot an orchestrator deployed, with its live figures."""

    id: uuid.UUID
    display_name: str
    label: str | None
    preset_key: str | None
    preset_name: str | None
    strategy_key: str
    tickers: list[str]
    status: str
    stop_reason: str | None
    initial_capital: float
    current_value: float
    total_return_pct: float
    open_positions: int
    created_at: datetime
    stopped_at: datetime | None
    capital_returned_at: datetime | None


class OrchestratorRunSummaryRead(BaseModel):
    """A decision run as listed in an orchestrator's run history."""

    id: uuid.UUID
    trigger: str
    status: str
    model: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    error: str | None
    market_summary: str | None
    applied: list[dict[str, Any]]
    rejected: list[dict[str, Any]]
    #: Token usage ({requests, input_tokens, output_tokens, total_tokens}); null when
    #: the run ended before the AI answered.
    usage: dict[str, int] | None = None
    #: The run's AI cost in USD; null when the cost source is unavailable.
    ai_cost_usd: float | None = None


class OrchestratorRunRead(OrchestratorRunSummaryRead):
    """A decision run in full: briefing, AI decision and web research included."""

    orchestrator_id: uuid.UUID
    prompt_version: int | None
    briefing: dict[str, Any] | None
    decision: dict[str, Any] | None
    research: list[dict[str, Any]]


class BotOrchestratorRead(BaseModel):
    """An orchestrator with its computed capital figures and latest run."""

    id: uuid.UUID
    label: str
    status: str
    capital: float
    free_capital: float
    allocated_capital: float
    value: float
    total_return_pct: float
    max_parallel_bots: int
    max_bot_share: float
    max_tickers_per_bot: int
    idle_retire_days: int
    cadence: str
    model: str
    benchmark: str
    active_bots: int
    liquidating_bots: int
    created_at: datetime
    stopped_at: datetime | None
    archived_at: datetime | None
    last_run: OrchestratorRunSummaryRead | None
    #: All-time AI cost in USD (sum of its runs); null when the source is unavailable.
    ai_cost_usd: float | None = None
    #: The owning user's id and username (``owner`` is ``None`` for the legacy owner
    #: until its first sign-in links it).
    owner_user_id: uuid.UUID | None = None
    owner: str | None = None


class BotOrchestratorDetailRead(BotOrchestratorRead):
    """An orchestrator plus every bot it deployed."""

    bots: list[OrchestratorBotRead]


class BotOrchestratorListResponse(BaseModel):
    """Orchestrators (newest first) plus the total."""

    items: list[BotOrchestratorRead]
    total: int


class OrchestratorRunListResponse(BaseModel):
    """A page of an orchestrator's decision runs (newest first) plus the total."""

    items: list[OrchestratorRunSummaryRead]
    total: int


class OrchestratorRunDueResponse(BaseModel):
    """Outcome of the scheduled run trigger."""

    started: int
    not_due: int
    already_running: int
    #: Owners whose part of the job was not run (e.g. missing keys), with the reason.
    skipped_owners: list[SkippedOwnerRead] = Field(default_factory=list)


# --- Stored provider keys -----------------------------------------------------------


class CredentialEntryRead(BaseModel):
    """What may be shown about one provider's stored keys: never a key itself."""

    model_config = ConfigDict(from_attributes=True)

    provider: str
    is_set: bool
    #: Last four characters of the main key (key id, API key or Pushover user key).
    hint: str | None = None
    #: Web search only: ``serper`` or ``serpapi``.
    search_provider: str | None = None
    #: ``verified`` (the provider accepted it when saved) or ``unverified`` (no free check).
    verify_status: str | None = None
    verified_at: datetime | None = None
    updated_at: datetime | None = None


class CredentialSaveRequest(BaseModel):
    """The fields of one provider's keys; which ones are needed depends on the provider.

    Alpaca: ``key_id`` + ``secret``; OpenAI / Anthropic: ``api_key``; web search:
    ``search_provider`` + ``api_key``; Pushover: ``user`` + ``token``.
    """

    model_config = ConfigDict(extra="forbid")

    key_id: str | None = None
    secret: str | None = None
    api_key: str | None = None
    search_provider: str | None = None
    user: str | None = None
    token: str | None = None


# --- Backtests ----------------------------------------------------------------------
# Returns, drawdowns and shares are fractions (0.01 = 1%).


class BacktestCreateRequest(BaseModel):
    """What to simulate. The service checks presets, stocks, period and size (422)."""

    model_config = ConfigDict(extra="forbid")

    preset_keys: list[str] = Field(min_length=1)
    bar_sizes: list[BacktestBarSize] = Field(min_length=1)
    #: ``null`` = every stock of ``universe`` that is eligible now.
    tickers: list[str] | None
    universe: UniverseKey = UniverseKey.SP500
    start: date
    end: date
    initial_capital: float = Field(default=DEFAULT_INITIAL_CAPITAL, gt=0, le=1_000_000_000)
    test_share: float = Field(default=DEFAULT_TEST_SHARE, gt=0, lt=1)
    fee_bps: float = Field(default=DEFAULT_FEE_BPS, ge=0, le=1_000)
    slippage_bps: float = Field(default=DEFAULT_SLIPPAGE_BPS, ge=0, le=1_000)
    feed: MarketDataFeed = MarketDataFeed.IEX


class PortfolioBacktestCreateRequest(BaseModel):
    """A portfolio backtest. The service checks period, capital and stocks (422)."""

    model_config = ConfigDict(extra="forbid")

    universe: UniverseKey = UniverseKey.SP500
    #: ``null`` = the earliest start the feed allows.
    start: date | None = None
    #: ``null`` = the last completed trading day.
    end: date | None = None
    initial_capital: float = Field(default=DEFAULT_INITIAL_CAPITAL, gt=0, le=1_000_000_000)
    fee_bps: float = Field(default=DEFAULT_FEE_BPS, ge=0, le=1_000)
    slippage_bps: float = Field(default=DEFAULT_SLIPPAGE_BPS, ge=0, le=1_000)
    feed: MarketDataFeed = PORTFOLIO_DEFAULT_FEED


class PortfolioBacktestOptionsRead(BaseModel):
    """Defaults and limits for the start form of a portfolio backtest."""

    #: The first allowed start and the default one, by price feed.
    earliest_starts: dict[MarketDataFeed, date]
    end: date
    initial_capital: float
    min_initial_capital: float
    fee_bps: float
    slippage_bps: float
    feed: MarketDataFeed


class BacktestOptionsRead(BaseModel):
    """Defaults and limits for the start forms."""

    start: date
    end: date
    initial_capital: float
    test_share: float
    fee_bps: float
    slippage_bps: float
    feed: MarketDataFeed
    earliest_start: date
    max_bar_evaluations: int
    #: Regular-hours bars per stock and trading day, by bar size.
    bars_per_day: dict[BacktestBarSize, int]
    portfolio: PortfolioBacktestOptionsRead


class BacktestFiguresRead(BaseModel):
    """One combination's figures in one segment; ``null`` = cannot be computed."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    total_return: float
    max_drawdown: float
    closed_trades: int
    winner_share: float | None
    average_trade_bps: float | None
    profit_factor: float | None
    median_holding_seconds: float | None
    time_invested_share: float | None
    total_cost: float
    open_positions: int
    drawdown_stopped_at: datetime | None


class BacktestCombinationRead(BaseModel):
    """One preset on one bar size. ``*_excess``: difference to holding the same stocks."""

    model_config = ConfigDict(from_attributes=True)

    preset_key: str
    preset_name: str
    bar_size: BacktestBarSize
    selection: BacktestFiguresRead | None
    test: BacktestFiguresRead | None
    selection_excess: float | None
    test_excess: float | None


class BacktestRunBaseRead(BaseModel):
    """What the runs of both kinds share."""

    id: uuid.UUID
    owner_user_id: uuid.UUID
    owner: str | None
    status: BacktestStatus
    step: str | None
    combinations_done: int
    combinations_total: int
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    start: date
    end: date
    stock_count: int


class BacktestRunSummaryRead(BacktestRunBaseRead):
    """A bot run in the list, with its best combination of the selection period."""

    kind: Literal[BacktestKind.BOTS] = BacktestKind.BOTS
    bar_sizes: list[BacktestBarSize]
    preset_names: list[str]
    best: BacktestCombinationRead | None


class PortfolioBacktestSummaryRead(BacktestRunBaseRead):
    """A portfolio run in the list."""

    kind: Literal[BacktestKind.PORTFOLIO] = BacktestKind.PORTFOLIO
    universe: UniverseKey


class BacktestListResponse(BaseModel):
    """Runs of both kinds (newest first) plus the total."""

    items: list[
        Annotated[
            BacktestRunSummaryRead | PortfolioBacktestSummaryRead, Field(discriminator="kind")
        ]
    ]
    total: int


class BacktestSegmentRead(BaseModel):
    segment: BacktestSegment
    first_day: date
    last_day: date


class BacktestHoldRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_return: float
    max_drawdown: float


class BacktestComparisonRead(BaseModel):
    """Buying at the start of a segment and holding; ``null`` without any bars."""

    model_config = ConfigDict(from_attributes=True)

    bar_size: BacktestBarSize
    segment: BacktestSegment
    #: The run's stocks in equal amounts.
    equal_weight: BacktestHoldRead | None
    #: The index fund SPY.
    market: BacktestHoldRead | None


class BacktestRunRead(BacktestRunSummaryRead):
    """One run with its settings, bar coverage and ranked combinations."""

    settings: BacktestSettings
    segments: list[BacktestSegmentRead]
    coverage: list[Coverage]
    comparisons: list[BacktestComparisonRead]
    #: Best selection return first; combinations without a result last.
    combinations: list[BacktestCombinationRead]
    limits: list[str]


class PortfolioSeriesRead(BaseModel):
    """One simulated variant or comparison with its value at each close."""

    series: PortfolioSeries
    figures: PortfolioFigures
    daily_values: list[tuple[date, float]]


class ComparedFiguresRead(BaseModel):
    """The two figures a decision check compares."""

    model_config = ConfigDict(from_attributes=True)

    measure: Measure
    series: PortfolioSeries
    value: float
    reference_series: PortfolioSeries
    reference_value: float


class DecisionCheckRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int
    description: str
    passed: bool
    comparisons: list[ComparedFiguresRead]


class IndicatorEffectRead(BaseModel):
    """The main variant's figures minus those of the variant without indicators."""

    model_config = ConfigDict(from_attributes=True)

    total_return: float
    max_drawdown: float
    yearly_volatility: float
    yearly_turnover: float
    total_cost: float


class ScheduleFiguresRead(BaseModel):
    """One version of the rules, decided monthly, weekly or daily."""

    model_config = ConfigDict(from_attributes=True)

    version: RuleVersion
    schedule: RebalanceCadence
    figures: PortfolioFigures
    #: Total return at the run's higher slippage.
    higher_cost_return: float


class PortfolioBacktestResultRead(BaseModel):
    """What a succeeded portfolio run found."""

    checks: list[DecisionCheckRead]
    indicator_effect: IndicatorEffectRead
    #: The four variants (main first), the comparisons, then the two with higher costs.
    series: list[PortfolioSeriesRead]
    #: Empty for a run from before the weekly and daily simulations existed.
    schedules: list[ScheduleFiguresRead]


class PortfolioBacktestRunRead(PortfolioBacktestSummaryRead):
    """One portfolio run with its settings, bar coverage and result."""

    settings: PortfolioSettings
    coverage: list[Coverage]
    #: ``null`` unless the run has succeeded.
    result: PortfolioBacktestResultRead | None
    limits: list[str]


class BacktestStockRead(BaseModel):
    """One stock's trades within a result; ``profit`` includes a position still open."""

    model_config = ConfigDict(from_attributes=True)

    ticker: str
    closed_trades: int
    winners: int
    profit: float


class BacktestSegmentResultRead(BaseModel):
    """One combination in one segment. Value lists hold one entry per trading day."""

    segment: BacktestSegment
    first_day: date
    last_day: date
    figures: BacktestFiguresRead
    excess: float | None
    comparison: BacktestComparisonRead
    daily_values: list[tuple[date, float]]
    equal_weight_values: list[tuple[date, float]]
    market_values: list[tuple[date, float]]
    stocks: list[BacktestStockRead]


class BacktestResultRead(BaseModel):
    """One combination with both segments, as far as they have a result."""

    run_id: uuid.UUID
    preset_key: str
    preset_name: str
    bar_size: BacktestBarSize
    initial_capital: float
    segments: list[BacktestSegmentResultRead]


class BacktestTradeRead(BaseModel):
    """One simulated position; without exit fields it was still open at the end."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    ticker: str
    quantity: int
    entry_at: datetime
    entry_price: float
    entry_reason: str
    exit_at: datetime | None
    exit_price: float | None
    exit_reason: str | None
    cost: float
    profit: float


class BacktestTradeListResponse(BaseModel):
    items: list[BacktestTradeRead]
    total: int
