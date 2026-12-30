"""Shared private helpers for the AI-portfolio service.

Pure/low-level building blocks reused across the build, rebalance, close, snapshot
and stop-loss code paths: executor-side-to-order-action mapping, asset-class and
fractionability maps, guardrail construction, candidate/holding assembly, trade
recording, and event finalisation. This module is a leaf — it imports only the
domain services and models, never the flows/notifications/snapshots/stop-loss
modules — so it can be imported from anywhere without a cycle.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from agents.exceptions import MaxTurnsExceeded
from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.ai_portfolio.agent import AITargetAllocation, GuardrailInstruction
from cadence.ai_portfolio.constants import RULE_VARIANTS, EventStatus
from cadence.ai_portfolio.executor import (
    ChurnControl,
    ChurnHold,
    GuardrailCaps,
    TradeResult,
    booking_quantity,
)
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.assets import service as assets_service
from cadence.assets.category import (
    AssetCategory,
    AssetList,
    AssetScope,
    UniverseKey,
    scope_categories,
)
from cadence.assets.errors import AssetError, MarketDataUnavailableError
from cadence.assets.fundamentals import FundamentalsStatus
from cadence.assets.market_data import MarketDataProvider
from cadence.assets.models import Asset, AssetFundamentals
from cadence.broker.base import Broker
from cadence.broker.models import AssetClass, OrderSide, Position
from cadence.config import settings
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.models import PaperTradingSession, SessionPosition
from cadence.portfolios.constants import RiskProfile
from cadence.technical_indicators import service as ti_service
from cadence.technical_indicators.models import TechnicalIndicator

logger = logging.getLogger(__name__)

_VALID_RISK_PROFILES = {profile.value for profile in RiskProfile}


#: Executor trade side -> broker order action stored on the paper trade. The
#: flows are long-only: "long" is a buy (open/increase), "sell" a reduce/close.
_ORDER_ACTION = {
    "long": OrderSide.BUY,
    "sell": OrderSide.SELL,
}


def _order_action(side: str) -> OrderSide:
    return _ORDER_ACTION.get(side, OrderSide.BUY)


def lists_of(portfolio: PaperTradingSession) -> tuple[AssetList, ...]:
    """The lists the portfolio may buy from; its asset scope still limits the categories.

    An AI portfolio always has the Crypto list, so that a changed scope takes effect at
    once. A rules-based portfolio trades only stocks and has no scope that is checked.
    """
    lists = [AssetList(portfolio.universe)]
    if portfolio.include_watchlist:
        lists.append(AssetList.WATCHLIST)
    if portfolio.strategy_key not in RULE_VARIANTS:
        lists.append(AssetList.CRYPTO)
    return tuple(lists)


def _asset_class_map(assets: list[Asset]) -> dict[str, AssetClass]:
    """Map each asset's ticker to its :class:`AssetClass` (crypto iff category).

    The asset record is the single source of truth: a ticker is crypto iff its
    ``category == AssetCategory.CRYPTO``. Tickers not present in the universe are
    absent from the map; callers default them to :attr:`AssetClass.EQUITY`.
    """
    return {
        asset.ticker: (
            AssetClass.CRYPTO
            if asset.category == AssetCategory.CRYPTO.value
            else AssetClass.EQUITY
        )
        for asset in assets
    }


def _fractionable_map(assets: list[Asset]) -> dict[str, bool]:
    """Map each asset's ticker to whether the brokerage lists it as fractionable.

    The asset record is the single source of truth: only a ``fractionable is True``
    row is sized fractionally. ``False`` and unknown/``NULL`` (and tickers absent
    from the universe) map to ``False`` so the executor keeps whole-share sizing —
    the fractional path is strictly opt-in per asset.
    """
    return {asset.ticker: asset.fractionable is True for asset in assets}


# Cash-like symbols an AI might use to mean "hold cash"; some are real securities
# (CASH is Pathward Financial), so AI portfolios never trade them.
CASH_PSEUDO_TICKERS = frozenset({"CASH", "USD", "$CASH", "$USD"})


def is_cash_pseudo_ticker(ticker: str) -> bool:
    return ticker.strip().upper() in CASH_PSEUDO_TICKERS


def _split_cash_targets(
    targets: list[AITargetAllocation], cash_pct: float
) -> tuple[list[AITargetAllocation], float]:
    """Drop cash pseudo-ticker targets and fold their weight into the cash fraction.

    Returns ``(tradable_targets, cash_fraction)`` with the cash fraction measured
    on the AI's own scale (targets plus declared cash), clamped to ``[0, 1]``.
    """
    kept = [t for t in targets if not is_cash_pseudo_ticker(t.ticker)]
    dropped = sum(t.allocation_pct for t in targets if is_cash_pseudo_ticker(t.ticker))
    denominator = sum(t.allocation_pct for t in targets) + cash_pct
    if denominator <= 0:
        return kept, 0.0
    return kept, min(max((cash_pct + dropped) / denominator, 0.0), 1.0)


def _is_two_class_scope(asset_scope: str | None) -> bool:
    return asset_scope in (None, AssetScope.BOTH.value)


def _scoped_class_cap(
    max_asset_class_pct: float | None, asset_scope: str | None
) -> float | None:
    """The per-class cap, or ``None`` when a single-class scope makes it moot."""
    return max_asset_class_pct if _is_two_class_scope(asset_scope) else None


def _guardrail_caps(
    *,
    enabled: bool,
    max_asset_pct: float | None,
    max_asset_class_pct: float | None,
    max_invested_pct: float | None,
    asset_scope: str = AssetScope.BOTH.value,
) -> GuardrailCaps | None:
    """Build :class:`GuardrailCaps` from a frozen guardrail config, or ``None``.

    Returns ``None`` when guardrails are disabled (or the frozen config predates
    the feature) so the executor keeps its normalize-only path. A missing cap
    (``None`` while enabled) is treated as no-op (1.0) for that dimension. The
    per-class cap only applies to a two-class ``asset_scope``.
    """
    if not enabled:
        return None
    class_cap = _scoped_class_cap(max_asset_class_pct, asset_scope)
    return GuardrailCaps(
        max_per_asset=max_asset_pct if max_asset_pct is not None else 1.0,
        max_per_class=class_cap if class_cap is not None else 1.0,
        max_invested=max_invested_pct if max_invested_pct is not None else 1.0,
    )


def _churn_control(session_row: PaperTradingSession) -> ChurnControl | None:
    """The session's churn control for a run starting now, or ``None`` when it is off."""
    if not session_row.churn_control_enabled:
        return None
    return ChurnControl(
        min_trade_usd=session_row.churn_min_trade_usd,
        drift_band=session_row.churn_drift_band_pct,
        min_holding_days=session_row.churn_min_holding_days,
        now=datetime.now(tz=UTC),
    )


def _guardrail_instruction(
    *,
    enabled: bool,
    max_asset_pct: float | None,
    max_asset_class_pct: float | None,
    min_positions: int | None,
    max_invested_pct: float | None,
    asset_scope: str = AssetScope.BOTH.value,
) -> GuardrailInstruction | None:
    """Build the advisory :class:`GuardrailInstruction` told to the AI, or ``None``.

    Returns ``None`` when guardrails are disabled so the prompt carries no
    guardrail block. Includes ``min_positions`` (which the deterministic clamp
    cannot enforce) so the AI can plan to meet the diversification floor. The
    per-class cap is omitted for a single-class ``asset_scope``.
    """
    if not enabled:
        return None
    is_two_class = _is_two_class_scope(asset_scope)
    return GuardrailInstruction(
        max_per_asset=max_asset_pct if max_asset_pct is not None else 1.0,
        max_per_class=(
            (max_asset_class_pct if max_asset_class_pct is not None else 1.0)
            if is_two_class
            else None
        ),
        min_positions=min_positions if min_positions is not None else 1,
        max_invested=max_invested_pct if max_invested_pct is not None else 1.0,
    )


def _involves_crypto(
    positions: dict[str, Position],
    target_tickers: list[str],
    asset_classes: dict[str, AssetClass],
) -> bool:
    """Whether any held position or current target ticker is crypto.

    Used to decide, while the equities market is closed, whether there is any
    tradable crypto (24/7) or the run is a true no-op. ``target_tickers`` are the
    portfolio's current end-state holdings.
    """
    tickers = set(positions) | set(target_tickers)
    return any(
        asset_classes.get(ticker, AssetClass.EQUITY) == AssetClass.CRYPTO
        for ticker in tickers
    )


def _indicator_annotation(snap: TechnicalIndicator) -> dict[str, Any]:
    """The trend-indicator values handed to the AI for a candidate or holding."""
    return {
        "trading_date": snap.trading_date.isoformat() if snap.trading_date else None,
        "close": snap.close,
        "sma_50": snap.sma_50,
        "sma_200": snap.sma_200,
        "close_sma200": snap.close_sma200,
        "sma50_sma200": snap.sma50_sma200,
        "sma200_slope": snap.sma200_slope,
        "ema_20": snap.ema_20,
        "macd_line": snap.macd_line,
        "macd_signal": snap.macd_signal,
        "macd_hist": snap.macd_hist,
        "rsi_14": snap.rsi_14,
        "roc_120": snap.roc_120,
        "obv": snap.obv,
        "obv_change_20d": snap.obv_change_20d,
        "vol_ratio_50": snap.vol_ratio_50,
        "dist_high_52w": snap.dist_high_52w,
        "drawdown_from_max": snap.drawdown_from_max,
        "hvol_20": snap.hvol_20,
        "bb_pctb": snap.bb_pctb,
        "bb_width": snap.bb_width,
        "gate_pass": snap.gate_pass,
        "regime_pass": snap.regime_pass,
        "momentum_pass": snap.momentum_pass,
        "obv_rising": snap.obv_rising,
    }


def _reversal_annotation(snap: TechnicalIndicator) -> dict[str, Any]:
    """The deterministic reversal flags handed to the AI for a holding."""
    return {
        "macd_hist_rollover": snap.rev_macd_hist_rollover,
        "rsi_rollover": snap.rev_rsi_rollover,
        "return_decel": snap.rev_return_decel,
        "obv_price_divergence": snap.rev_obv_price_divergence,
        "sma200_slope_flattening": snap.rev_sma200_slope_flattening,
    }


def _gate_failure_reason(snap: TechnicalIndicator) -> str:
    """Name the gate condition a dropped candidate failed (for the run context)."""
    if not snap.regime_pass:
        return "regime not confirmed (close>SMA200, SMA50>SMA200, SMA200 slope>=0)"
    if not snap.momentum_pass:
        return "momentum not confirmed (MACD hist>0, RSI14>50, ROC120>0)"
    return "trend gate failed"


#: The explicit marker handed to the agent for an asset with no usable
#: fundamentals (crypto, no stored record, or a non-``available`` fetch). A fresh
#: dict is copied per attach so callers never share one mutable object.
_FUNDAMENTALS_UNAVAILABLE: dict[str, Any] = {"status": "unavailable"}

#: The explicit marker handed to the agent for an asset with no usable price-ML
#: signal (none computed, or stale). A fresh dict is copied per attach so callers
#: never share one mutable object.
_PRICE_ML_UNAVAILABLE: dict[str, Any] = {"status": "unavailable"}

#: The explicit marker handed to the agent for an asset with no usable news-sentiment
#: signal (no recent news, service unconfigured/down, or scoring failed). A fresh dict
#: is copied per attach so callers never share one mutable object.
_NEWS_SENTIMENT_UNAVAILABLE: dict[str, Any] = {"status": "unavailable"}


def _derive_fundamentals_figures(figures: dict[str, Any]) -> dict[str, Any]:
    """Derive the compact per-ticker fundamentals block from a stored figures map.

    ``figures`` is ``AssetFundamentals.document["figures"]`` — each present entry a
    ``{"value": ..., ...}`` object keyed as ``revenue``, ``gross_profit``,
    ``operating_income``, ``net_income``, ``operating_cash_flow``, ``eps_basic``,
    ``eps_diluted`` (latest-annual FY/10-K values). Returns gross / operating / net
    margin (income figure ÷ revenue), diluted EPS (falling back to basic when
    diluted is absent), and the absolute revenue / net income / operating cash flow
    as scale and profitability signals. A margin whose revenue is zero or missing is
    omitted rather than reported as a misleading value; any figure the stored data
    lacks is simply absent. Pure — no DB or network access.
    """

    def _value(key: str) -> float | None:
        entry = figures.get(key)
        if not isinstance(entry, dict):
            return None
        val = entry.get("value")
        return float(val) if isinstance(val, (int, float)) else None

    revenue = _value("revenue")
    gross_profit = _value("gross_profit")
    operating_income = _value("operating_income")
    net_income = _value("net_income")
    operating_cash_flow = _value("operating_cash_flow")
    eps = _value("eps_diluted")
    if eps is None:
        eps = _value("eps_basic")

    derived: dict[str, Any] = {"status": "available"}
    # Margins only when revenue is a usable non-zero denominator (avoids div-by-zero
    # and never emits a misleading ratio).
    if revenue:
        if gross_profit is not None:
            derived["gross_margin"] = gross_profit / revenue
        if operating_income is not None:
            derived["operating_margin"] = operating_income / revenue
        if net_income is not None:
            derived["net_margin"] = net_income / revenue
    if eps is not None:
        derived["eps"] = eps
    if revenue is not None:
        derived["revenue"] = revenue
    if net_income is not None:
        derived["net_income"] = net_income
    if operating_cash_flow is not None:
        derived["operating_cash_flow"] = operating_cash_flow
    return derived


def _fundamentals_annotation(record: AssetFundamentals | None) -> dict[str, Any]:
    """The per-ticker fundamentals block handed to the agent, or an unavailable marker.

    Returns an explicit ``{"status": "unavailable"}`` marker — never invented
    figures — when the asset has no stored fundamentals record, or its most recent
    fetch did not produce usable data (``status`` other than ``available``). Crypto
    assets carry no fundamentals record, so they also degrade to the marker.
    Otherwise derives the compact figures object from the stored latest-annual data.
    """
    if record is None or record.status != FundamentalsStatus.AVAILABLE.value:
        return dict(_FUNDAMENTALS_UNAVAILABLE)
    figures = (record.document or {}).get("figures", {})
    return _derive_fundamentals_figures(figures if isinstance(figures, dict) else {})


def _candidates_from_universe(
    assets: list[Asset],
    snapshots: dict[int, TechnicalIndicator],
    *,
    apply_gate: bool,
    fundamentals: bool = False,
    price_ml_by_ticker: dict[str, dict[str, Any]] | None = None,
    news_sentiment_by_ticker: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build the candidate records the agent reasons over from the universe.

    Returns ``(candidates, dropped)``. When ``apply_gate`` is true (trend
    strategy), each in-scope asset is kept only if it has a stored snapshot whose
    uptrend gate passes; survivors are annotated with their trend indicators, and
    assets that fail the gate or lack a snapshot are dropped from the candidate set
    (never shown to the AI) and returned in ``dropped`` with the reason. When
    ``apply_gate`` is false (pre-trend prompt version), every asset is a candidate
    with no indicator annotation and nothing is dropped (original behaviour).

    When ``fundamentals`` is true (the session opted into fundamentals and is frozen
    on a fundamentals-aware prompt), each surviving candidate additionally carries a
    ``fundamentals`` block derived from its stored fundamentals (or an explicit
    unavailable marker), attached independently of ``apply_gate`` so the two
    strategies compose.

    When ``price_ml_by_ticker`` is provided (the price-ML opt-in on a price-ML-aware
    prompt), each candidate additionally carries a ``price_ml`` block from that map,
    falling back to the explicit unavailable marker for a ticker missing from it.
    Attached independently of ``apply_gate`` and ``fundamentals`` so the strategies
    compose.

    When ``news_sentiment_by_ticker`` is provided (the news-sentiment opt-in on a
    sentiment-aware prompt), each candidate additionally carries a ``news_sentiment``
    block from that map, falling back to the explicit unavailable marker for a ticker
    missing from it. Attached independently of the other signals so they all compose.
    """
    candidates: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for asset in assets:
        if is_cash_pseudo_ticker(asset.ticker):
            continue
        base: dict[str, Any] = {
            "ticker": asset.ticker,
            "company_name": asset.name or asset.ticker,
            "sector": asset.sector or "unknown",
            "category": asset.category,
            "is_eligible": asset.is_eligible,
        }
        if fundamentals:
            base["fundamentals"] = _fundamentals_annotation(asset.fundamentals)
        if price_ml_by_ticker is not None:
            base["price_ml"] = price_ml_by_ticker.get(
                asset.ticker, dict(_PRICE_ML_UNAVAILABLE)
            )
        if news_sentiment_by_ticker is not None:
            base["news_sentiment"] = news_sentiment_by_ticker.get(
                asset.ticker, dict(_NEWS_SENTIMENT_UNAVAILABLE)
            )
        if not apply_gate:
            candidates.append(base)
            continue
        snap = snapshots.get(asset.id)
        if snap is None:
            dropped.append({"ticker": asset.ticker, "reason": "no snapshot"})
            continue
        if not snap.gate_pass:
            dropped.append(
                {"ticker": asset.ticker, "reason": _gate_failure_reason(snap)}
            )
            continue
        candidates.append({**base, "indicators": _indicator_annotation(snap)})
    return candidates, dropped


def _exclude_unexecutable_candidates(
    scoped_universe: list[Asset],
    asset_classes: dict[str, AssetClass],
    broker: Broker,
) -> tuple[list[Asset], list[dict[str, Any]]]:
    """Drop universe assets the broker cannot trade from the rebalance candidates.

    An asset with a stored ``alpaca_symbol`` was already verified tradable on the
    brokerage at add-time, so it is kept without re-probing. An asset without one —
    a legacy row added before that verification, e.g. a dot-suffixed foreign
    listing like ``ASML.AS`` — is probed via :meth:`Broker.get_asset`; it is
    excluded only when the broker positively reports it missing or non-tradable. A
    broker error leaves the asset in place (fail open) so a transient outage never
    empties the candidate set. This filters only the candidates offered to the
    agent, not the held-position set a rebalance sells from, so a held but
    now-unexecutable position can still be exited.

    Returns ``(kept, excluded)`` where ``excluded`` carries ``{ticker, reason}``
    records for reporting alongside the gate's dropped candidates.
    """
    kept: list[Asset] = []
    excluded: list[dict[str, Any]] = []
    for asset in scoped_universe:
        if asset.alpaca_symbol:
            kept.append(asset)
            continue
        cls = asset_classes.get(asset.ticker, AssetClass.EQUITY)
        try:
            info = broker.get_asset(asset.ticker, cls)
        except Exception as exc:  # noqa: BLE001 - a broker outage must not prune
            logger.warning(
                "AI rebalance: tradability probe failed for %s: %s",
                asset.ticker,
                exc,
            )
            kept.append(asset)
            continue
        if info is None or not info.tradable:
            excluded.append(
                {"ticker": asset.ticker, "reason": "not tradable on brokerage"}
            )
            continue
        kept.append(asset)
    return kept, excluded


def _snapshots_by_ticker(
    session: Session, tickers: list[str]
) -> dict[str, TechnicalIndicator]:
    """Resolve the latest stored snapshot for each ticker, keyed by ticker."""
    if not tickers:
        return {}
    id_to_ticker = {
        asset.id: asset.ticker
        for asset in session.execute(
            select(Asset).where(Asset.ticker.in_(tickers))
        ).scalars()
    }
    snaps = ti_service.get_latest_snapshots(session, list(id_to_ticker))
    return {id_to_ticker[asset_id]: snap for asset_id, snap in snaps.items()}


def _gate_discovered(
    session: Session, discovered: list[str]
) -> tuple[list[str], list[dict[str, Any]]]:
    """Drop discovered tickers whose stored snapshot already fails the trend gate.

    A discovered ticker with no stored snapshot is kept — a genuinely new asset is
    still added and traded, and will be gated as a normal candidate in later runs
    once the nightly job computes its snapshot. One that already has a stored
    snapshot failing the gate is dropped from the candidate set. Returns the
    surviving tickers and the dropped records (ticker + reason).
    """
    if not discovered:
        return [], []
    snaps = _snapshots_by_ticker(session, discovered)
    survivors: list[str] = []
    dropped: list[dict[str, Any]] = []
    for ticker in discovered:
        snap = snaps.get(ticker)
        if snap is not None and not snap.gate_pass:
            dropped.append({"ticker": ticker, "reason": _gate_failure_reason(snap)})
            continue
        survivors.append(ticker)
    return survivors, dropped


def _add_discovered_assets(
    session: Session,
    discovered: list[str],
    provider: MarketDataProvider,
    broker: Broker,
    scope: str = AssetScope.BOTH.value,
    excluded_categories: frozenset[AssetCategory] = frozenset(),
    universe: UniverseKey = UniverseKey.SP500,
) -> list[str]:
    """Best-effort add of newly-proposed tickers to the fitting universe (capped).

    A stock joins the portfolio's stock ``universe``, a coin the Crypto universe.
    Adds at most :data:`settings.AI_PORTFOLIO_MAX_NEW_ASSETS` tickers. Any add that
    fails is logged and skipped. Returns the refused tickers (unknown, not tradable on
    the brokerage, on a conflicting list, or of a category outside the session's
    ``scope`` or excluded), which must not be traded. A ticker that could not be checked
    because market data or the brokerage was unavailable is not among them.
    """
    list_of_category = {
        AssetCategory.STOCK: AssetList(universe.value),
        AssetCategory.CRYPTO: AssetList.CRYPTO,
    }
    lists = {
        category: list_of_category[category]
        for category in scope_categories(scope) - excluded_categories
    }
    refused: list[str] = []
    for ticker in [t for t in discovered if not is_cash_pseudo_ticker(t)][
        : settings.AI_PORTFOLIO_MAX_NEW_ASSETS
    ]:
        try:
            assets_service.add_asset(
                session,
                ticker,
                provider,
                broker,
                lists=lists,
            )
        except Exception as exc:  # noqa: BLE001 - discovery-add is best-effort
            session.rollback()
            logger.warning("AI discovery: could not add %s: %s", ticker, exc)
            if isinstance(exc, AssetError) and not isinstance(exc, MarketDataUnavailableError):
                refused.append(ticker)
    return refused


def _normalize_tickers(tickers: list[str]) -> list[str]:
    """Upper-case, strip, drop blanks, and de-duplicate ``tickers`` in order."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in tickers:
        symbol = raw.strip().upper()
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        normalized.append(symbol)
    return normalized


def _risk_profile(value: str) -> RiskProfile | None:
    return RiskProfile(value) if value in _VALID_RISK_PROFILES else None


def _build_holdings(
    ledger: list[SessionPosition],
    broker: Broker,
    asset_classes: dict[str, AssetClass],
    snapshots: dict[str, TechnicalIndicator] | None = None,
    fundamentals_by_ticker: dict[str, dict[str, Any]] | None = None,
    price_ml_by_ticker: dict[str, dict[str, Any]] | None = None,
    news_sentiment_by_ticker: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build the agent's current-holdings context from the session's ledger.

    Quantity and cost basis come from the ledger (the source of truth); the
    current price is priced live via broker quotes. A ticker whose quote can't be
    fetched is included at a zero current price rather than aborting the run.

    When ``snapshots`` is provided (trend strategy), each holding also carries its
    full indicator set and deterministic reversal flags so the AI can decide
    sell/trim/hold — there is no hard exit. A holding without a stored snapshot
    carries ``None`` for both. When ``snapshots`` is ``None`` (pre-trend prompt
    version) no technical context is attached (original behaviour).

    When ``fundamentals_by_ticker`` is provided (the fundamentals opt-in on a
    fundamentals-aware prompt), each holding carries its ``fundamentals`` block from
    that map, falling back to the explicit unavailable marker for a ticker missing
    from it. When ``None`` no fundamentals are attached (original behaviour).

    When ``price_ml_by_ticker`` is provided (the price-ML opt-in on a price-ML-aware
    prompt), each holding carries its ``price_ml`` block from that map, falling back to
    the explicit unavailable marker for a ticker missing from it. When ``None`` no
    price-ML signal is attached (original behaviour).

    When ``news_sentiment_by_ticker`` is provided (the news-sentiment opt-in on a
    sentiment-aware prompt), each holding carries its ``news_sentiment`` block from that
    map, falling back to the explicit unavailable marker for a ticker missing from it.
    When ``None`` no news sentiment is attached (original behaviour).
    """
    holdings: list[dict[str, Any]] = []
    for entry in ledger:
        if not entry.quantity:
            continue
        cost = entry.avg_cost or 0.0
        cls = asset_classes.get(entry.ticker, AssetClass.EQUITY)
        try:
            quote = broker.get_quote(entry.ticker, cls)
            current = quote.last or quote.ask or 0.0
        except Exception as exc:  # noqa: BLE001 - pricing is best-effort context
            logger.warning("holdings context: no quote for %s: %s", entry.ticker, exc)
            current = 0.0
        holding: dict[str, Any] = {
            "ticker": entry.ticker,
            "side": "long",
            "quantity": entry.quantity,
            "avg_cost": cost,
            "current_price": current,
            "unrealized_pnl": (current - cost) * entry.quantity,
            "pnl_pct": (current / cost - 1) if cost > 0 else 0.0,
        }
        if snapshots is not None:
            snap = snapshots.get(entry.ticker)
            holding["indicators"] = _indicator_annotation(snap) if snap else None
            holding["reversal_flags"] = _reversal_annotation(snap) if snap else None
        if fundamentals_by_ticker is not None:
            holding["fundamentals"] = fundamentals_by_ticker.get(
                entry.ticker, dict(_FUNDAMENTALS_UNAVAILABLE)
            )
        if price_ml_by_ticker is not None:
            holding["price_ml"] = price_ml_by_ticker.get(
                entry.ticker, dict(_PRICE_ML_UNAVAILABLE)
            )
        if news_sentiment_by_ticker is not None:
            holding["news_sentiment"] = news_sentiment_by_ticker.get(
                entry.ticker, dict(_NEWS_SENTIMENT_UNAVAILABLE)
            )
        holdings.append(holding)
    return holdings


def _record_trades(
    session: Session,
    session_id: uuid.UUID,
    trade_results: list[TradeResult],
    *,
    signal_prefix: str,
    event_id: uuid.UUID,
    asset_classes: dict[str, AssetClass],
) -> int:
    """Persist each filled trade + open its ledger entry; return the booked count.

    Build trades are opening buys, so each executed fill opens or increases the
    session's ledger entry at the filled price (the cost basis). ``asset_classes``
    maps each ticker to its class so ``record_trade`` can charge the
    asset-class-aware fee (crypto only); unknown tickers default to equity.
    """
    executed = 0
    for tr in trade_results:
        qty = booking_quantity(tr)
        if qty is None:
            continue  # unfilled: the journal reconciler books the actual fill later
        paper_service.book_fill(
            session,
            session_id=session_id,
            ticker=tr.ticker,
            side=_order_action(tr.side),
            quantity=qty,
            price=tr.filled_price or tr.price or 0.0,
            filled_price=tr.filled_price,
            signal_type=f"{signal_prefix}_{tr.side}",
            asset_class=asset_classes.get(tr.ticker, AssetClass.EQUITY),
            order_id=tr.order_id,
            order_status=tr.order_status,
            filled_quantity=tr.filled_quantity or None,
            ai_portfolio_event_id=event_id,
            client_order_id=tr.client_order_id,
        )
        executed += 1
    return executed


def _apply_rebalance_trades(
    session: Session,
    session_id: uuid.UUID,
    trade_results: list[TradeResult],
    *,
    event_id: uuid.UUID,
    asset_classes: dict[str, AssetClass],
    signal_prefix: str = "ai_rebalance",
) -> tuple[int, float]:
    """Record rebalance trades + closed positions; return (executed, realized_pnl).

    Every broker-confirmed fill updates the session's open-position ledger at its
    filled quantity; a sent but unfilled order counts as executed but is left to the
    journal reconciler. Sells (side
    ``"sell"``) that reduce or close a long record a closed position for the sold
    quantity, using the ledger entry's weighted-average cost as the entry price and
    its opened date as the entry date — read *before* the sell decrements the
    ledger. The end-state ticker list is derived from the AI targets by the caller,
    so no add/remove bookkeeping is done here. ``signal_prefix`` tags the recorded
    trades (``"ai_rebalance"`` for a rebalance, ``"ai_close"`` for a full
    liquidation). ``asset_classes`` maps each ticker to its class so
    ``record_trade`` can charge the asset-class-aware fee (crypto only); unknown
    tickers default to equity.
    """
    executed = 0
    realized_pnl_total = 0.0
    now = datetime.now(tz=UTC)

    for tr in trade_results:
        if not tr.executed:
            continue
        executed += 1
        qty = booking_quantity(tr)
        if qty is None:
            continue  # sent but unfilled: the journal reconciler books the actual fill
        # A sell that reduces/closes a long records its realised P&L from the ledger
        # basis; trade, closed position, ledger change and journal mark commit together.
        realized_pnl_total += paper_service.book_fill(
            session,
            session_id=session_id,
            ticker=tr.ticker,
            side=_order_action(tr.side),
            quantity=qty,
            price=tr.filled_price or tr.price or 0.0,
            filled_price=tr.filled_price,
            signal_type=f"{signal_prefix}_{tr.side}",
            asset_class=asset_classes.get(tr.ticker, AssetClass.EQUITY),
            order_id=tr.order_id,
            order_status=tr.order_status,
            filled_quantity=tr.filled_quantity or None,
            ai_portfolio_event_id=event_id,
            client_order_id=tr.client_order_id,
            now=now,
        )

    return executed, realized_pnl_total


def _finish_event(
    session: Session,
    event: AIPortfolioEvent,
    status: EventStatus,
    *,
    result_payload: dict[str, Any] | None,
    actions_taken: list[dict[str, Any]],
    duration_ms: int,
    research: list[dict[str, Any]] | None = None,
    trend_context: dict[str, Any] | None = None,
    run_stats: dict[str, Any] | None = None,
    model: str | None = None,
) -> None:
    event.status = status.value
    event.result_payload = result_payload
    event.actions_taken = actions_taken
    event.duration_ms = duration_ms
    if research:
        event.research = research
    if trend_context:
        event.trend_context = trend_context
    if run_stats:
        event.run_stats = run_stats
    if model:
        event.model = model
    session.commit()


def _fail_event(
    session: Session,
    event_id: uuid.UUID,
    error: str,
    duration_ms: int,
    research: list[dict[str, Any]] | None = None,
    trend_context: dict[str, Any] | None = None,
) -> None:
    """Best-effort transition of an event to ``failed`` with a reason.

    Any research/trend context captured before the failure is persisted so a failed
    run is still reviewable.
    """
    event = session.get(AIPortfolioEvent, event_id)
    if event is None:
        return
    event.status = EventStatus.FAILED.value
    event.error = error
    event.duration_ms = duration_ms
    if research:
        event.research = research
    if trend_context:
        event.trend_context = trend_context
    session.commit()


def _humanize_failure(exc: Exception) -> str:
    """Render an exception as a user-facing failure reason for the event row.

    Most exceptions carry a readable message, but the agents SDK's
    :class:`MaxTurnsExceeded` stringifies to a terse ``"Max turns (N) exceeded"``
    that means nothing to a portfolio owner. Translate it into an actionable
    sentence; everything else falls back to its message (or class name).
    """
    if isinstance(exc, MaxTurnsExceeded):
        return (
            f"The AI reached its step limit ({settings.AI_PORTFOLIO_MAX_TURNS} turns) "
            "before finishing — usually too many web searches or tool calls in one "
            "run. No changes were made. Please retry."
        )
    return str(exc) or exc.__class__.__name__


def _build_run_stats(
    *,
    trade_results: list[TradeResult],
    executed: int,
    all_executed: bool,
    realized_pnl: float | None = None,
    account_summary: dict[str, Any] | None = None,
    trend_context: dict[str, Any] | None = None,
    guardrail_observations: dict[str, Any] | None = None,
    enabled_signals: list[str] | None = None,
    churn_holds: list[ChurnHold] | None = None,
) -> dict[str, Any]:
    """Assemble the machine-readable run-outcome blob for offline learning.

    Captures order counts, full per-trade details (including ``filled_price``,
    which ``actions_taken`` drops), the run's realized P&L and account/valuation
    snapshot where applicable, trend-gate counts derived from ``trend_context``,
    and any guardrail observations (e.g. the AI returning fewer holdings than the
    configured minimum), and the effective opt-in signals the run actually attached
    (``enabled_signals``; after prompt-version and crypto-only gating, not the raw
    session toggles). Deliberately not exposed via the API/UI (see
    ``AIPortfolioEvent.run_stats``).
    """
    stats: dict[str, Any] = {
        "orders": {
            "executed": executed,
            "skipped": len(trade_results) - executed,
            "total": len(trade_results),
            "all_executed": all_executed,
        },
        "trades": [tr.to_stats_dict() for tr in trade_results],
    }
    if realized_pnl is not None:
        stats["realized_pnl"] = realized_pnl
    if account_summary is not None:
        stats["account"] = account_summary
    if trend_context is not None:
        stats["gate"] = {
            "candidates": len(trend_context.get("candidates", [])),
            "dropped": len(trend_context.get("dropped_candidates", [])),
            "holdings": len(trend_context.get("holdings", [])),
        }
    if guardrail_observations:
        stats["guardrails"] = guardrail_observations
    if enabled_signals is not None:
        stats["enabled_signals"] = enabled_signals
    if churn_holds:
        counts: dict[str, int] = {}
        for hold in churn_holds:
            counts[hold.rule] = counts.get(hold.rule, 0) + 1
        stats["churn"] = {
            "holds": [hold.to_dict() for hold in churn_holds],
            "counts": counts,
        }
    return stats


def _min_positions_observation(
    guardrails: GuardrailInstruction | None, num_positions: int
) -> dict[str, Any] | None:
    """Return a min-positions guardrail observation when the AI under-diversified.

    Min positions is not enforced by fabricating holdings (see design D3); when
    the AI returns fewer positions than the configured minimum the shortfall is
    recorded here for offline learning and the run still succeeds. Returns
    ``None`` when guardrails are off or the minimum is met.
    """
    if guardrails is None:
        return None
    if num_positions >= guardrails.min_positions:
        return None
    return {
        "min_positions": {
            "required": guardrails.min_positions,
            "returned": num_positions,
            "shortfall": guardrails.min_positions - num_positions,
        }
    }


def _elapsed_ms(t0: float) -> int:
    return int((time.monotonic() - t0) * 1000)
