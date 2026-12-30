"""Assets service/repository: business logic and data access.

Routers stay thin and delegate here. All DB access for the assets domain lives
in this module.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import InstrumentedAttribute, Session, selectinload
from sqlalchemy.sql.expression import ColumnElement, UnaryExpression

from cadence.agents import llm_trace
from cadence.assets.category import (
    SUPPORTED_CATEGORIES,
    UNIVERSE_LISTS,
    AssetCategory,
    AssetList,
    UniverseKey,
)
from cadence.assets.errors import (
    AssetBeingRemovedError,
    AssetNotFoundError,
    DuplicateAssetError,
    MarketDataUnavailableError,
    PinNotAllowedError,
    UnknownTickerError,
    UnsupportedCategoryError,
    UntradeableTickerError,
)
from cadence.assets.evaluation import AssetMetrics, EvaluationResult, evaluate
from cadence.assets.fundamentals import (
    SOURCE_SEC_EDGAR,
    Fundamentals,
    FundamentalsProvider,
    FundamentalsStatus,
)
from cadence.assets.lists import entry_of, in_lists, is_kept
from cadence.assets.market_data import HistoryBar, MarketDataProvider
from cadence.assets.metrics import derive_metrics
from cadence.assets.models import (
    Asset,
    AssetDailySnapshot,
    AssetFundamentals,
    AssetListEntry,
    AssetUniverseEvaluation,
)
from cadence.assets.universe_agent import (
    RosterEntry,
    UniverseEvaluationAgent,
    UniverseSummary,
    get_universe_evaluation_model,
)
from cadence.broker.base import Broker
from cadence.broker.models import AssetClass, BrokerAsset
from cadence.credentials.context import run_keys
from cadence.credentials.service import PLATFORM, key_set
from cadence.price_history import service as price_history_service
from cadence.universe.constants import UNIVERSES

logger = logging.getLogger(__name__)


def normalize_ticker(ticker: str) -> str:
    """Canonicalize a ticker for storage and lookup."""
    return ticker.strip().upper()


def add_asset(
    session: Session,
    ticker: str,
    provider: MarketDataProvider,
    broker: Broker,
    allowed_categories: Collection[AssetCategory] | None = None,
    asset_list: AssetList = AssetList.SP500,
    fundamentals: FundamentalsProvider | None = None,
) -> Asset:
    """Fetch, classify, convert, verify tradability, evaluate, and persist an asset.

    Tradability is authoritative: the asset is looked up on the brokerage
    (``broker``) and rejected unless the broker lists it as tradable. The broker's
    canonical symbol is stored on the row so trading never has to reconstruct it.

    ``allowed_categories`` optionally narrows which categories may be added below
    the always-enforced :data:`SUPPORTED_CATEGORIES` gate — used by the AI
    discovery path to reject an asset outside the session's chosen scope (e.g. a
    stock discovered for a crypto-only portfolio). When ``None`` (the default,
    used by manual add and the recommender) only the supported-category gate
    applies, so those callers are unchanged.

    ``asset_list`` is the universe or the watchlist a stock joins; a stock that is
    already stored because of another list joins it without a second record. Crypto
    joins no list, because it is part of every universe. Eligibility is recorded the
    same way regardless; this method never rejects an asset for being ineligible.

    ``fundamentals`` optionally supplies a :class:`FundamentalsProvider`; when
    given and the created asset is a stock, its SEC EDGAR fundamentals are fetched
    and persisted (best-effort via :func:`record_fundamentals`) as part of the
    add, so every stock-creation path that wires a provider (manual add, the
    recommendation runner) gets fundamentals immediately rather than waiting for
    the quarterly refresh. Crypto creation never fetches. A fetch failure never
    fails the add. When ``None`` (e.g. the AI discovery path), no fetch is done
    and the quarterly refresh backfills the asset later.

    Raises:
        DuplicateAssetError: if the (normalized) ticker is already in the list, is
            stored crypto, or would be on the watchlist and in the S&P 500 at once.
        UnknownTickerError: if the provider has no data for the ticker.
        MarketDataUnavailableError: on provider/FX failure (nothing persisted).
        UnsupportedCategoryError: if the instrument's category is not tradeable
            (only stock and crypto are supported) or falls outside
            ``allowed_categories``; nothing is persisted.
        UntradeableTickerError: if the brokerage does not list the asset as
            tradable (e.g. a non-US listing like ``BAYN.DE``); nothing persisted.
        broker.ConnectionError: if the brokerage is unreachable/unconfigured;
            nothing is persisted (the caller surfaces this as unavailable).
    """
    normalized = normalize_ticker(ticker)

    existing = session.execute(
        select(Asset).where(Asset.ticker == normalized)
    ).scalar_one_or_none()
    if existing is not None:
        _require_allowed(normalized, AssetCategory(existing.category), allowed_categories)
        return _join_list(session, existing, asset_list)

    # May raise UnknownTickerError / MarketDataUnavailableError before any
    # persistence, guaranteeing no partial rows.
    try:
        derived = derive_metrics(provider, normalized)
    except UnknownTickerError:
        # yfinance denotes US class/preferred shares with a dash (``BRK-B``),
        # while Alpaca and common usage write a dot (``BRK.B``). If a dotted
        # ticker isn't found, retry the dash form and canonicalize to it so the
        # stored ticker resolves on both the data provider and the brokerage.
        # Foreign listings (e.g. ``BAYN.DE``) are known to yfinance, so they do
        # not reach this fallback and stay rejected by the tradability check.
        dash_form = normalized.replace(".", "-")
        if dash_form == normalized:
            raise
        derived = derive_metrics(provider, dash_form)
        normalized = dash_form
        existing = session.execute(
            select(Asset).where(Asset.ticker == normalized)
        ).scalar_one_or_none()
        if existing is not None:
            _require_allowed(normalized, AssetCategory(existing.category), allowed_categories)
            return _join_list(session, existing, asset_list)

    # Only tradeable categories (stock, crypto) may enter the universe; reject
    # anything else before persistence so no untradeable row is ever stored.
    if derived.category not in SUPPORTED_CATEGORIES:
        raise UnsupportedCategoryError(
            f"Asset {normalized!r} has unsupported category "
            f"{derived.category.value!r}; only stock and crypto are supported"
        )

    # Optional scope narrowing (AI discovery): reject an otherwise-supported
    # category that the caller did not allow, before persistence.
    _require_allowed(normalized, derived.category, allowed_categories)

    # Authoritative tradability check: confirm the brokerage lists the asset and
    # capture its canonical symbol. A missing/untradable asset is rejected before
    # persistence so no untradeable row ever enters the universe.
    broker_asset = _tradable_listing(broker, normalized, derived.category)
    if broker_asset is None:
        raise UntradeableTickerError(
            f"Asset {normalized!r} is not tradable on Alpaca; "
            "use its US listing/ADR instead"
        )

    asset = Asset(
        ticker=normalized,
        name=derived.name,
        alpaca_symbol=broker_asset.symbol,
        fractionable=broker_asset.fractionable,
        category=derived.category.value,
        sector=derived.sector.value if derived.sector else None,
        exchange=derived.exchange,
        currency=derived.currency,
        country=derived.country,
        city=derived.city,
        employees=derived.employees,
        website=derived.website,
        lists=(
            []
            if derived.category == AssetCategory.CRYPTO
            else [AssetListEntry(list=asset_list.value)]
        ),
    )
    _store_evaluation(
        asset, derived.metrics, evaluate(derived.metrics, derived.category)
    )
    session.add(asset)
    session.commit()
    session.refresh(asset)

    # Backfill the new asset's daily close history (bounded lookback) so range
    # returns are available immediately. Best-effort: a provider failure leaves
    # the asset added with no history rather than failing the add.
    price_history_service.backfill(session, provider, asset)

    # Fetch company fundamentals on creation for stock assets when a provider is
    # supplied. Best-effort and stock-only: crypto never fetches, and a provider
    # failure (handled inside record_fundamentals) never fails the add.
    if fundamentals is not None and derived.category == AssetCategory.STOCK:
        record_fundamentals(session, asset, fundamentals)

    return asset


# The watchlist follows the S&P 500, so no stock is in both.
_EXCLUDED_LIST = {
    AssetList.SP500: AssetList.WATCHLIST,
    AssetList.WATCHLIST: AssetList.SP500,
}


def _require_allowed(
    ticker: str, category: AssetCategory, allowed_categories: Collection[AssetCategory] | None
) -> None:
    """Raise :class:`UnsupportedCategoryError` for a category the caller did not allow."""
    if allowed_categories is not None and category not in allowed_categories:
        allowed = ", ".join(sorted(c.value for c in allowed_categories))
        raise UnsupportedCategoryError(
            f"Asset {ticker!r} has category {category.value!r} "
            f"outside the allowed scope ({allowed})"
        )


def _join_list(session: Session, asset: Asset, asset_list: AssetList) -> Asset:
    """Add a stored stock to another list, or raise :class:`DuplicateAssetError`."""
    excluded = _EXCLUDED_LIST.get(asset_list)
    if (
        asset.category == AssetCategory.CRYPTO.value
        or entry_of(asset, asset_list) is not None
        or (excluded is not None and entry_of(asset, excluded) is not None)
    ):
        raise DuplicateAssetError(f"Asset {asset.ticker!r} already exists")
    asset.lists.append(AssetListEntry(list=asset_list.value))
    session.commit()
    return asset


def _tradable_listing(
    broker: Broker, ticker: str, category: AssetCategory
) -> BrokerAsset | None:
    """The brokerage's entry for ``ticker``, or ``None`` if it does not trade it."""
    asset_class = (
        AssetClass.CRYPTO if category == AssetCategory.CRYPTO else AssetClass.EQUITY
    )
    broker_asset = broker.get_asset(ticker, asset_class)
    return broker_asset if broker_asset is not None and broker_asset.tradable else None


def _store_evaluation(
    asset: Asset, metrics: AssetMetrics, result: EvaluationResult
) -> None:
    asset.market_cap_usd = metrics.market_cap_usd
    asset.avg_daily_turnover_usd = metrics.avg_daily_turnover_usd
    asset.history_years = metrics.history_years
    asset.is_eligible = result.is_eligible
    asset.criteria_results = _serialize_criteria(result)


@dataclass(frozen=True)
class RefreshedEvaluation:
    """What a stored asset looks like on current data.

    ``failed_criteria`` holds the names of the criteria whose current value is known
    and too low; a missing value is not a failure here.
    """

    is_tradable: bool
    failed_criteria: frozenset[str]


def refresh_evaluation(
    session: Session, asset: Asset, provider: MarketDataProvider, broker: Broker
) -> RefreshedEvaluation:
    """Check a stored asset again and store its new criteria results.

    The stored results stay as they are when any current metric is missing.

    Raises:
        broker.ConnectionError: if the brokerage is unreachable or unconfigured.
    """
    category = AssetCategory(asset.category)
    is_tradable = _tradable_listing(broker, asset.ticker, category) is not None
    try:
        metrics = derive_metrics(provider, asset.ticker).metrics
    except (UnknownTickerError, MarketDataUnavailableError) as exc:
        logger.warning("no current data to evaluate %s: %s", asset.ticker, exc)
        return RefreshedEvaluation(is_tradable, frozenset())
    result = evaluate(metrics, category)
    if all(criterion.value is not None for criterion in result.criteria):
        _store_evaluation(asset, metrics, result)
        session.commit()
    return RefreshedEvaluation(
        is_tradable,
        frozenset(
            criterion.name
            for criterion in result.criteria
            if criterion.value is not None and not criterion.passed
        ),
    )


def record_fundamentals(
    session: Session,
    asset: Asset,
    provider: FundamentalsProvider,
) -> AssetFundamentals:
    """Fetch and persist company fundamentals for ``asset`` (best-effort).

    Calls the :class:`FundamentalsProvider` seam, then upserts the asset's single
    :class:`AssetFundamentals` row with the result. Deliberately robust: the
    provider contract never raises, but any unexpected error here is caught and
    stored as a ``status=unavailable`` row so recording fundamentals can never
    fail its caller (add-time fetch on creation, or the quarterly refresh). A row
    always exists afterwards, recording that a fetch was attempted (``unavailable``
    when EDGAR had no CIK/facts or was unreachable); on a re-fetch the existing row
    is upserted in place and its ``fetched_at`` advanced.
    """
    try:
        fetched = provider.fetch_fundamentals(asset.ticker)
    except Exception as exc:  # noqa: BLE001 - fetching must never fail the add
        logger.warning("fundamentals fetch failed for %s: %s", asset.ticker, exc)
        fetched = Fundamentals(
            status=FundamentalsStatus.UNAVAILABLE, source=SOURCE_SEC_EDGAR
        )

    existing = session.scalars(
        select(AssetFundamentals).where(AssetFundamentals.asset_id == asset.id)
    ).first()
    if existing is None:
        record = AssetFundamentals(
            asset_id=asset.id,
            source=fetched.source,
            status=fetched.status.value,
            cik=fetched.cik,
            document=fetched.document,
        )
        session.add(record)
    else:
        existing.source = fetched.source
        existing.status = fetched.status.value
        existing.cik = fetched.cik
        existing.document = fetched.document
        # fetched_at only gets a server_default on insert; advance it explicitly on
        # update so a re-fetch (e.g. the quarterly refresh) records the new time.
        existing.fetched_at = datetime.now(UTC)
        record = existing
    session.commit()
    session.refresh(record)
    return record


@dataclass(frozen=True)
class FundamentalsRefreshSummary:
    """Outcome of a :func:`refresh_stock_fundamentals` run.

    ``stocks_considered`` is the number of stock-category assets seen; ``refreshed``
    is the number whose fundamentals row was upserted without an unexpected error.
    ``available`` / ``partial`` / ``unavailable`` break the refreshed rows down by
    their resulting fundamentals status for observability.
    """

    stocks_considered: int = 0
    refreshed: int = 0
    available: int = 0
    partial: int = 0
    unavailable: int = 0


def refresh_stock_fundamentals(
    session: Session,
    provider: FundamentalsProvider,
) -> FundamentalsRefreshSummary:
    """Re-fetch and upsert SEC EDGAR fundamentals for every stock asset.

    Selects all ``category == stock`` assets (deterministically, by ticker) and
    calls :func:`record_fundamentals` for each — reusing the single-row upsert,
    the 1:1 guarantee, and the degrade-to-unavailable behavior. Every stock is
    refreshed regardless of how recently its fundamentals were last fetched; there
    is no staleness skip. Crypto assets are excluded (SEC EDGAR covers US company
    filers only).

    Best-effort per asset: ``record_fundamentals`` never raises, but any unexpected
    error here is caught and logged so one asset cannot abort the batch; the rest
    are still refreshed. Returns a :class:`FundamentalsRefreshSummary` tallying the
    stocks considered, the number refreshed, and a breakdown by resulting status.
    """
    stocks = session.scalars(
        select(Asset)
        .where(Asset.category == AssetCategory.STOCK.value)
        .order_by(Asset.ticker)
    ).all()

    considered = len(stocks)
    refreshed = 0
    available = 0
    partial = 0
    unavailable = 0
    for asset in stocks:
        try:
            record = record_fundamentals(session, asset, provider)
        except Exception as exc:  # noqa: BLE001 - one asset must not abort the batch
            logger.warning(
                "fundamentals refresh failed for %s: %s", asset.ticker, exc
            )
            continue
        refreshed += 1
        if record.status == FundamentalsStatus.AVAILABLE.value:
            available += 1
        elif record.status == FundamentalsStatus.PARTIAL.value:
            partial += 1
        else:
            unavailable += 1

    return FundamentalsRefreshSummary(
        stocks_considered=considered,
        refreshed=refreshed,
        available=available,
        partial=partial,
        unavailable=unavailable,
    )


def backfill_fractionable(session: Session, broker: Broker) -> int:
    """Populate ``fractionable`` on assets that predate the fractional-sizing feature.

    Iterates every asset whose ``fractionable`` is still ``NULL`` (unknown), looks
    it up once on the brokerage, and stores the flag. Idempotent and fail-open: a
    per-asset lookup error (or an asset the broker no longer lists) leaves that row
    ``NULL`` so the pass can simply be re-run later; one failure never aborts the
    rest. Returns the number of rows updated.

    Kept out of the Alembic migration on purpose — the migration owns the schema,
    services own external I/O — so an unreachable brokerage can never fail a deploy.
    """
    rows = session.scalars(
        select(Asset).where(Asset.fractionable.is_(None))
    ).all()
    updated = 0
    for asset in rows:
        asset_class = (
            AssetClass.CRYPTO
            if asset.category == AssetCategory.CRYPTO.value
            else AssetClass.EQUITY
        )
        try:
            broker_asset = broker.get_asset(asset.ticker, asset_class)
        except Exception as exc:  # noqa: BLE001 - one asset must not abort the backfill
            logger.warning(
                "fractionable backfill failed for %s: %s", asset.ticker, exc
            )
            continue
        if broker_asset is None:
            continue
        asset.fractionable = broker_asset.fractionable
        updated += 1
    if updated:
        session.commit()
    return updated


def backfill_alpaca_symbols(session: Session, broker: Broker) -> int:
    """Resolve ``alpaca_symbol`` on assets that predate add-time brokerage verification.

    The ``alpaca_symbol`` column was added as nullable with no backfill, so every
    asset created before add-time verification existed still has ``NULL`` — which
    the not-tradable badge and the AI universe panel both read as "not tradable on
    Alpaca", falsely flagging genuinely-tradable legacy rows. This iterates every
    asset whose ``alpaca_symbol`` is still ``NULL``, looks it up once on the
    brokerage, and stores the brokerage's canonical symbol when the asset is listed
    as tradable (mirroring ``add_asset``'s tradability gate). A row the broker does
    not list, or lists as not tradable, is left ``NULL`` so genuinely-foreign
    listings (e.g. AIR.PA, TTE.PA) stay flagged.

    Idempotent and fail-open: it only selects ``NULL`` rows, so a re-run retries
    only the still-unresolved ones, and a per-asset lookup error is logged and
    skipped so one failure never aborts the pass. Returns the number of rows updated.

    Kept out of the Alembic migration on purpose — the migration owns the schema,
    services own external I/O — so an unreachable brokerage can never fail a deploy.
    """
    rows = session.scalars(
        select(Asset).where(Asset.alpaca_symbol.is_(None))
    ).all()
    updated = 0
    for asset in rows:
        asset_class = (
            AssetClass.CRYPTO
            if asset.category == AssetCategory.CRYPTO.value
            else AssetClass.EQUITY
        )
        try:
            broker_asset = broker.get_asset(asset.ticker, asset_class)
        except Exception as exc:  # noqa: BLE001 - one asset must not abort the backfill
            logger.warning(
                "alpaca_symbol backfill failed for %s: %s", asset.ticker, exc
            )
            continue
        if broker_asset is None or not broker_asset.tradable:
            continue
        asset.alpaca_symbol = broker_asset.symbol
        updated += 1
    if updated:
        session.commit()
    return updated


# Sortable columns exposed to the API, mapped to their model attribute.
SORT_FIELDS = ("ticker", "name")
SORT_DIRECTIONS = ("asc", "desc")


def _search_filter(search: str | None) -> ColumnElement[bool] | None:
    """Build a case-insensitive ticker/name substring filter for ``search``.

    Returns ``None`` when the query is empty/whitespace. LIKE metacharacters
    (``%``, ``_``, ``\\``) in the user input are escaped so they match
    literally rather than as wildcards.
    """
    if search is None:
        return None
    query = search.strip()
    if not query:
        return None
    escaped = (
        query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    pattern = f"%{escaped}%"
    return or_(
        Asset.ticker.ilike(pattern, escape="\\"),
        Asset.name.ilike(pattern, escape="\\"),
    )


def _filters(
    search: str | None,
    categories: list[str] | None,
    sectors: list[str] | None,
    lists: Collection[AssetList] | None,
) -> list[ColumnElement[bool]]:
    """Build the combined WHERE conditions shared by list and count.

    Composes (AND) the escaped substring ``search`` with a category membership
    filter and a sector membership filter. An empty/``None`` ``categories`` or
    ``sectors`` means "all" for that dimension. A sector filter matches only
    rows whose sector is among the selected slugs, so null-sector rows are
    excluded whenever any sector is selected (``NULL NOT IN (...)``).

    ``lists`` restricts to the assets of any of these lists (see :func:`in_lists`);
    ``None`` means every stored asset.
    """
    conditions: list[ColumnElement[bool]] = []
    search_condition = _search_filter(search)
    if search_condition is not None:
        conditions.append(search_condition)
    if categories:
        conditions.append(Asset.category.in_(categories))
    if sectors:
        conditions.append(Asset.sector.in_(sectors))
    if lists is not None:
        conditions.append(in_lists(lists))
    return conditions


def _order_by(sort: str, direction: str) -> list[UnaryExpression[Any]]:
    """Build a stable, deterministic ORDER BY for the given sort/direction.

    ``ticker`` (unique, non-null) sorts by ticker then ``id``. ``name``
    (nullable, non-unique) sorts by name with NULLS LAST in both directions,
    then falls back to ticker and ``id`` so paging stays consistent. Unknown
    sort fields fall back to the default ticker order.
    """
    descending = direction == "desc"

    def ordered(column: InstrumentedAttribute[Any]) -> UnaryExpression[Any]:
        return column.desc() if descending else column.asc()

    if sort == "name":
        return [
            ordered(Asset.name).nulls_last(),
            ordered(Asset.ticker),
            ordered(Asset.id),
        ]
    return [ordered(Asset.ticker), ordered(Asset.id)]


def list_assets(
    session: Session,
    *,
    lists: Collection[AssetList] | None,
    limit: int | None = None,
    offset: int = 0,
    search: str | None = None,
    sort: str = "ticker",
    direction: str = "asc",
    categories: list[str] | None = None,
    sectors: list[str] | None = None,
) -> list[Asset]:
    """Return stored assets in the requested order, optionally paged/filtered.

    ``search`` filters by ticker or instrument name (case-insensitive
    substring), ``categories`` restricts to the given instrument categories,
    and ``sectors`` restricts to the given economic sectors (empty/``None`` =
    all for each); all are applied across the chosen lists and compose (AND).
    ``lists`` restricts to the assets of any of these lists, each once, with all
    crypto as soon as a universe is among them. Trading candidates always name
    their lists; ``None`` returns every stored asset, for reads that must also
    find stocks an owner still holds. ``sort``
    (``ticker``/``name``) and ``direction`` (``asc``/``desc``) order the result
    deterministically (default ``ticker asc``). ``limit``/``offset`` page the
    ordered result; ``limit=None`` returns all matching rows.
    """
    # Eager-load the 1:1 fundamentals relationship so trading/analytics callers
    # (AI build + rebalance) can read ``asset.fundamentals`` across the returned
    # assets without an N+1 lazy load. One extra bulk query regardless of the
    # fundamentals opt-in state.
    stmt = (
        select(Asset)
        .options(selectinload(Asset.fundamentals), selectinload(Asset.lists))
        .order_by(*_order_by(sort, direction))
    )
    for condition in _filters(search, categories, sectors, lists):
        stmt = stmt.where(condition)
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.execute(stmt).scalars())


def count_assets(
    session: Session,
    *,
    lists: Collection[AssetList] | None,
    search: str | None = None,
    categories: list[str] | None = None,
    sectors: list[str] | None = None,
) -> int:
    """Count stored assets matching the filters (see :func:`list_assets`)."""
    stmt = select(func.count()).select_from(Asset)
    for condition in _filters(search, categories, sectors, lists):
        stmt = stmt.where(condition)
    return session.execute(stmt).scalar_one()


def list_marked_assets(session: Session) -> list[Asset]:
    """Return the stocks that are being removed from at least one list."""
    return list(
        session.scalars(
            select(Asset)
            .options(selectinload(Asset.lists))
            .where(Asset.lists.any(AssetListEntry.removal_requested_at.is_not(None)))
            .order_by(Asset.ticker)
        )
    )


def list_eligible_stocks(
    session: Session, lists: Collection[AssetList] = UNIVERSE_LISTS
) -> list[Asset]:
    """Every stock of these lists that is eligible and not being removed from all of them."""
    stocks = list_assets(
        session, lists=lists, categories=[AssetCategory.STOCK.value], limit=None
    )
    return [stock for stock in stocks if stock.is_eligible and is_kept(stock, lists)]


def list_tickers_to_sell(session: Session, lists: Collection[AssetList]) -> list[str]:
    """Tickers being removed that a portfolio with these lists must not hold any more."""
    return [asset.ticker for asset in list_marked_assets(session) if not is_kept(asset, lists)]


def set_pinned(session: Session, asset_id: int, universe: UniverseKey, is_pinned: bool) -> Asset:
    """Pin a stock in one universe so that no update of it removes the stock, or unpin it.

    Raises:
        AssetNotFoundError: if there is no such asset.
        PinNotAllowedError: if it is not a stock of this universe.
        AssetBeingRemovedError: if it is already being removed from this universe.
    """
    asset = session.get(Asset, asset_id)
    if asset is None:
        raise AssetNotFoundError(f"Asset {asset_id} not found")
    entry = entry_of(asset, AssetList(universe.value))
    if entry is None:
        raise PinNotAllowedError(
            f"Only stocks of the {UNIVERSES[universe].name} universe can be pinned in it."
        )
    if entry.removal_requested_at is not None:
        raise AssetBeingRemovedError(f"{asset.ticker} is already being removed.")
    entry.is_pinned = is_pinned
    session.commit()
    return asset


def delete_asset(session: Session, asset_id: int, asset_list: AssetList | None = None) -> bool:
    """Hard-delete an asset, or with ``asset_list`` only take it out of this list.

    A stock taken out of its last list is deleted. Returns whether there was
    something to delete.
    """
    asset = session.get(Asset, asset_id)
    if asset is None:
        return False
    if asset_list is not None:
        entry = entry_of(asset, asset_list)
        if entry is None:
            return False
        asset.lists.remove(entry)
    if asset_list is None or not asset.lists:
        session.delete(asset)
    session.commit()
    return True


@dataclass(frozen=True)
class AssetDetailResult:
    """The stored asset plus its snapshot for the requested day.

    Carries exactly what the API layer needs to build the details response,
    keeping the domain layer free of Pydantic.
    """

    asset: Asset
    snapshot: AssetDailySnapshot


def get_asset_detail(
    session: Session,
    ticker: str,
    provider: MarketDataProvider,
    today: date | None = None,
) -> AssetDetailResult:
    """Return the asset's detail snapshot for ``today``, fetching if needed.

    Serves an existing snapshot for the current calendar day without contacting
    the provider. Otherwise fetches fresh native-currency detail data, stores it
    as that day's snapshot, and returns it. Fetches at most once per calendar
    day per asset (guarded by the ``(asset_id, snapshot_date)`` unique key).

    Raises:
        AssetNotFoundError: if the (normalized) ticker is not stored.
        UnknownTickerError: propagated from the provider for unknown tickers.
        MarketDataUnavailableError: if a fresh fetch is required and fails. An
            older snapshot is never served in its place.
    """
    normalized = normalize_ticker(ticker)

    asset = session.execute(
        select(Asset).where(Asset.ticker == normalized)
    ).scalar_one_or_none()
    if asset is None:
        raise AssetNotFoundError(f"Asset {normalized!r} not found")

    reference_day = today or datetime.now(tz=UTC).date()

    existing = _select_snapshot(session, asset.id, reference_day)
    if existing is not None:
        return AssetDetailResult(asset=asset, snapshot=existing)

    # May raise UnknownTickerError / MarketDataUnavailableError before any
    # persistence; an older snapshot is deliberately not served on failure.
    detail = provider.fetch_detail(normalized)

    snapshot = AssetDailySnapshot(
        asset_id=asset.id,
        snapshot_date=reference_day,
        currency=asset.currency,
        current_price=detail.current_price,
        previous_close=detail.previous_close,
        short_description=detail.short_description,
        volume=detail.volume,
        avg_volume=detail.avg_volume,
        price_history=_serialize_history(detail.price_history),
    )
    session.add(snapshot)
    try:
        session.commit()
    except IntegrityError:
        # Concurrent request already inserted today's snapshot; adopt it.
        session.rollback()
        raced = _select_snapshot(session, asset.id, reference_day)
        if raced is None:
            raise
        return AssetDetailResult(asset=asset, snapshot=raced)

    session.refresh(snapshot)
    return AssetDetailResult(asset=asset, snapshot=snapshot)


def _select_snapshot(
    session: Session, asset_id: int, snapshot_date: date
) -> AssetDailySnapshot | None:
    return session.execute(
        select(AssetDailySnapshot).where(
            AssetDailySnapshot.asset_id == asset_id,
            AssetDailySnapshot.snapshot_date == snapshot_date,
        )
    ).scalar_one_or_none()


def _serialize_history(history: list[HistoryBar]) -> list[dict[str, Any]]:
    return [
        {"date": bar.date.isoformat(), "close": float(bar.close)}
        for bar in history
    ]


def _serialize_criteria(result: EvaluationResult) -> list[dict[str, Any]]:
    return [
        {
            "name": criterion.name,
            "passed": criterion.passed,
            "value": criterion.value,
            "threshold": criterion.threshold,
        }
        for criterion in result.criteria
    ]


# --- AI universe evaluation --------------------------------------------------

# How many of the largest sector groups to surface as "top concentrations".
_TOP_CONCENTRATIONS = 3


def _universe_summary(universe: UniverseKey, assets: list[Asset]) -> UniverseSummary:
    """Build the compact, prompt-ready summary of the universe for the agent.

    Counts by category and by sector ("none" for a null sector), the eligibility
    split, the largest sector concentrations, and the tickers with no brokerage
    symbol (foreign/unpriceable listings). Per-row prices are deliberately
    excluded — the agent assesses structure, not individual quotes.
    """
    total = len(assets)
    eligible = sum(1 for asset in assets if asset.is_eligible)
    category_counts: dict[str, int] = {}
    sector_counts: dict[str, int] = {}
    unpriceable: list[str] = []
    roster_groups: dict[str, list[RosterEntry]] = {}
    for asset in assets:
        category_counts[asset.category] = category_counts.get(asset.category, 0) + 1
        sector_key = asset.sector if asset.sector else "none"
        sector_counts[sector_key] = sector_counts.get(sector_key, 0) + 1
        if asset.alpaca_symbol is None:
            unpriceable.append(asset.ticker)
        if asset.category == AssetCategory.CRYPTO.value:
            roster_label = "Crypto"
        elif asset.sector:
            roster_label = asset.sector
        else:
            roster_label = "Unsectored"
        roster_groups.setdefault(roster_label, []).append(
            RosterEntry(
                ticker=asset.ticker,
                name=asset.name or asset.ticker,
                is_eligible=asset.is_eligible,
            )
        )
    top_concentrations = sorted(
        sector_counts.items(), key=lambda item: (-item[1], item[0])
    )[:_TOP_CONCENTRATIONS]
    # Groups ordered by descending holding count then label; tickers sorted
    # within a group — deterministic so the prompt is stable and unit-testable.
    sector_roster = tuple(
        (
            label,
            tuple(sorted(entries, key=lambda entry: entry.ticker)),
        )
        for label, entries in sorted(
            roster_groups.items(), key=lambda item: (-len(item[1]), item[0])
        )
    )
    return UniverseSummary(
        name=UNIVERSES[universe].name,
        index=UNIVERSES[universe].index,
        total=total,
        eligible_count=eligible,
        ineligible_count=total - eligible,
        category_counts=category_counts,
        sector_counts=sector_counts,
        top_concentrations=top_concentrations,
        unpriceable_listings=sorted(unpriceable),
        sector_roster=sector_roster,
    )


# The mutable asset attributes hashed into the universe fingerprint. Order is
# irrelevant (keys are sorted in the payload); price-history-derived values are
# deliberately excluded so daily price moves do not flip the fingerprint.
_FINGERPRINT_FIELDS = (
    "ticker",
    "name",
    "category",
    "sector",
    "exchange",
    "currency",
    "country",
    "is_eligible",
    "market_cap_usd",
    "avg_daily_turnover_usd",
    "history_years",
    "alpaca_symbol",
    "fractionable",
    "criteria_results",
)


def _universe_fingerprint(assets: list[Asset]) -> str:
    """Return a deterministic SHA-256 over the universe's mutable attributes.

    Serializes each asset's :data:`_FINGERPRINT_FIELDS` into a canonical,
    ticker-sorted JSON payload (sorted keys, compact separators) and hashes it.
    Equal universes hash equal regardless of row order; any add/remove or edit to
    a hashed attribute changes the hash. This realizes the "any asset change"
    staleness semantics without an ``updated_at`` column.
    """
    rows = [
        {field: getattr(asset, field) for field in _FINGERPRINT_FIELDS}
        for asset in assets
    ]
    rows.sort(key=lambda row: row["ticker"])
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def get_universe_assets(session: Session, universe: UniverseKey) -> list[Asset]:
    """The universe's stocks and crypto (ticker asc), or nothing while it has no stock.

    A universe is only evaluated when it has a stock of its own.
    """
    assets = list_assets(session, lists=[AssetList(universe.value)])
    has_stock = any(asset.category != AssetCategory.CRYPTO.value for asset in assets)
    return assets if has_stock else []


def get_evaluation(session: Session, universe: UniverseKey) -> AssetUniverseEvaluation | None:
    """Return the current evaluation of this universe, or ``None`` if none exists."""
    return session.scalars(
        select(AssetUniverseEvaluation).where(AssetUniverseEvaluation.universe == universe.value)
    ).one_or_none()


def evaluation_outdated(
    evaluation: AssetUniverseEvaluation, assets: list[Asset]
) -> bool:
    """Return whether ``evaluation`` is stale against the current ``assets``."""
    return evaluation.fingerprint != _universe_fingerprint(assets)


def generate_evaluation(
    session: Session,
    agent: UniverseEvaluationAgent,
    universe: UniverseKey,
    assets: list[Asset],
) -> AssetUniverseEvaluation | None:
    """Generate and persist the evaluation of one universe, replacing its prior record.

    Summarizes ``assets``, asks the agent for a narrative + findings, and upserts
    the universe's single evaluation row with the content, the universe fingerprint, the
    model id, and a fresh ``generated_at``. The agent call happens before any DB
    mutation, so an :class:`AssetEvaluationUnavailableError` leaves any existing
    row untouched. An empty universe returns ``None`` without calling the agent.
    """
    if not assets:
        return None

    summary = _universe_summary(universe, assets)
    # Compute the fingerprint first so it can double as the run's trace id: it is
    # persisted on the evaluation row, so a proxy usage record tagged with it
    # correlates back to this evaluation.
    fingerprint = _universe_fingerprint(assets)
    # The evaluation is a shared job: it runs on the platform key set.
    with run_keys(key_set(session, PLATFORM)), llm_trace(f"universe-evaluation-{fingerprint}"):
        output = agent.evaluate(summary)
    model = get_universe_evaluation_model()
    generated_at = datetime.now(tz=UTC)

    evaluation = get_evaluation(session, universe)
    if evaluation is None:
        evaluation = AssetUniverseEvaluation(
            universe=universe.value,
            narrative=output.narrative,
            strengths=list(output.strengths),
            concerns=list(output.concerns),
            suggestions=list(output.suggestions),
            fingerprint=fingerprint,
            model=model,
            generated_at=generated_at,
        )
        session.add(evaluation)
    else:
        evaluation.narrative = output.narrative
        evaluation.strengths = list(output.strengths)
        evaluation.concerns = list(output.concerns)
        evaluation.suggestions = list(output.suggestions)
        evaluation.fingerprint = fingerprint
        evaluation.model = model
        evaluation.generated_at = generated_at

    session.commit()
    session.refresh(evaluation)
    return evaluation
