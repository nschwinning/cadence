"""Rebalance flow: drive a queued rebalance event to a terminal status.

Guards on market hours / crypto tradability (recording a skip when there is nothing
to trade), runs the agent for desired end-state target weights, trades the deltas
via the executor (sizing against the session's live value or the crypto budget),
records trades/closed positions/a run, updates the portfolio end-state, and marks
the event terminal. Supports the weekend ``crypto_only`` mode.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from cadence.accounts.lookups import session_owner_id
from cadence.agents import llm_trace
from cadence.agents.tools import record_web_searches
from cadence.ai_portfolio._helpers import (
    _add_discovered_assets,
    _apply_rebalance_trades,
    _asset_class_map,
    _build_holdings,
    _build_run_stats,
    _candidates_from_universe,
    _churn_control,
    _elapsed_ms,
    _exclude_unexecutable_candidates,
    _fail_event,
    _finish_event,
    _fractionable_map,
    _fundamentals_annotation,
    _gate_discovered,
    _guardrail_caps,
    _guardrail_instruction,
    _humanize_failure,
    _involves_crypto,
    _min_positions_observation,
    _normalize_tickers,
    _snapshots_by_ticker,
    _split_cash_targets,
)
from cadence.ai_portfolio.agent import AIPortfolioAgent
from cadence.ai_portfolio.constants import (
    FUNDAMENTALS_PROMPT_VERSION,
    NEWS_SENTIMENT_PROMPT_VERSION,
    PRICE_ML_PROMPT_VERSION,
    RULE_VARIANTS,
    TREND_PROMPT_VERSION,
    EventStatus,
    PromptKind,
)
from cadence.ai_portfolio.events import get_event
from cadence.ai_portfolio.executor import AIPortfolioExecutor
from cadence.ai_portfolio.flows.rules_rebalance import RULES_RUN_TRIGGER, run_rules_rebalance
from cadence.ai_portfolio.notifications import (
    _notify_rebalance_skipped,
    _notify_safely,
    _rebalance_success_message,
)
from cadence.ai_portfolio.prompts import get_rebalance_prompt_by_version
from cadence.assets import service as assets_service
from cadence.assets.category import (
    AssetCategory,
    AssetMembership,
    AssetScope,
    scope_categories,
)
from cadence.assets.market_data import MarketDataProvider
from cadence.broker.base import Broker
from cadence.broker.models import AssetClass, Position
from cadence.broker.symbols import symbol_key
from cadence.config import settings
from cadence.news_sentiment import news as news_headlines
from cadence.news_sentiment import service as news_sentiment_service
from cadence.notify.base import Notifier
from cadence.orders import journal
from cadence.orders.models import OrderOwnerKind
from cadence.orders.reconcile import reconcile_orders
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import RunStatus
from cadence.platform_settings.service import get_universe_target
from cadence.portfolios import service as portfolios_service
from cadence.price_ml import service as price_ml_service
from cadence.technical_indicators import service as ti_service

logger = logging.getLogger(__name__)


def run_rebalance_event(
    session: Session,
    event_id: uuid.UUID,
    agent: AIPortfolioAgent,
    broker: Broker,
    provider: MarketDataProvider,
    notifier: Notifier | None = None,
    crypto_only: bool = False,
) -> None:
    """Drive a queued rebalance event to a terminal status.

    When the market is closed the job is a no-op: a ``skipped`` run is recorded
    (no orders) and the event is marked ``skipped``. Otherwise the agent returns
    desired end-state target weights across the full universe (with bounded
    discovery), and the executor trades the deltas toward those weights.

    ``crypto_only`` runs the weekend crypto-only mode: the session's asset scope is
    intersected with crypto, BOTH the candidate set and the considered holdings are
    restricted to crypto (so equities are never assigned a target and never sold —
    see design D3), the crypto sleeve is sized against a crypto budget (crypto
    positions' market value + the session's unallocated cash) rather than the
    allocated capital, and the session's frozen ``crypto_rebalance`` prompt is used.
    A crypto-only run for a session with no crypto held or targeted is skipped
    before the agent is consulted.

    ``notifier`` is optional: the daily cron path supplies one so an executed
    rebalance (or a failure) is pushed to the user; manual rebalances leave it
    ``None`` and stay silent. Sending is best-effort — a notifier that fails or
    raises never affects the rebalance outcome (see :func:`_notify_safely`).
    """
    t0 = time.monotonic()
    event = get_event(session, event_id)
    event.status = EventStatus.RUNNING.value
    session.commit()

    # Bound at ``with`` entry (below) so research captured before a mid-run failure
    # is still persisted on the (failed) event; stays empty on the skip path.
    research: list[dict[str, Any]] = []
    # Assembled at the candidate/holdings seam so a mid-run failure keeps it; stays
    # null on the skip path and for sessions frozen to a pre-trend prompt version.
    trend_context: dict[str, Any] | None = None
    try:
        if event.session_id is None:
            raise ValueError("rebalance event has no session")
        session_id = event.session_id
        session_row = paper_service.get_session(session, session_id)
        portfolio = portfolios_service.get_portfolio(session, session_row.portfolio_id)
        # Book any order an earlier run sent but never recorded before reading the
        # ledger, so this run plans from the session's true holdings.
        reconcile_orders(
            session, broker, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=session_row.id
        )
        # Tickers with an order still open at the broker are not traded this run.
        blocked = frozenset(
            journal.unresolved_tickers(
                session, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=session_row.id
            )
        )

        # Read the scope and risk profile persisted at build. Sessions built before
        # these fields existed default to ``both`` / ``balanced`` (unchanged
        # behaviour). ``risk_profile`` was previously written but never re-read here,
        # so every rebalance silently ran as the agent's default.
        metadata = session_row.session_metadata or {}
        asset_scope = str(metadata.get("asset_types", AssetScope.BOTH.value))
        risk_profile = str(metadata.get("risk_profile", "balanced"))
        allowed_categories = scope_categories(asset_scope)
        if crypto_only:
            # Weekend crypto-only mode: regardless of the session's own scope, only
            # the crypto sleeve is tended (D2). Intersecting here restricts the
            # candidate universe to crypto below.
            allowed_categories = allowed_categories & frozenset(
                {AssetCategory.CRYPTO}
            )

        # Crypto trades 24/7, so the market-open guard can no longer skip the
        # whole run unconditionally. Read this session's holdings from its ledger
        # (the source of truth) and the class map first, to decide whether anything
        # is tradable while the equities market is closed.
        market_open = broker.is_market_open()
        # When the session opted into watchlist inclusion (frozen at build time), the
        # candidate universe is the union of universe- and watchlist-membership assets;
        # otherwise it stays universe-only (today's default). ``membership=None`` drops
        # the membership filter so all buckets are returned; the downstream scope,
        # quarantine, trend, eligibility, and unexecutable gates then apply equally to
        # watchlist assets, so inclusion never relaxes any of them.
        candidate_membership = (
            None if session_row.include_watchlist else AssetMembership.UNIVERSE
        )
        universe = assets_service.list_assets(session, membership=candidate_membership)
        asset_classes = _asset_class_map(universe)

        full_ledger = paper_service.list_open_positions(session, session_id)
        # In crypto-only mode the considered holdings are restricted to crypto so
        # equities are never assigned a target and never sold (D3). Everywhere the
        # run reads holdings (positions passed to the executor, held-ticker set,
        # trend snapshots, agent holdings) uses this scoped view.
        if crypto_only:
            ledger = [
                entry
                for entry in full_ledger
                if asset_classes.get(entry.ticker, AssetClass.EQUITY)
                == AssetClass.CRYPTO
            ]
        else:
            ledger = full_ledger
        positions = {
            entry.ticker: Position(
                symbol=entry.ticker,
                quantity=entry.quantity,
                avg_cost=entry.avg_cost,
            )
            for entry in ledger
        }

        # Targets considered for the "is anything tradable" check are the portfolio's
        # current end-state holdings, restricted to crypto in crypto-only mode.
        candidate_targets = (
            [t for t in portfolio.stocks
             if asset_classes.get(_normalize_tickers([t])[0], AssetClass.EQUITY)
             == AssetClass.CRYPTO]
            if crypto_only
            else portfolio.stocks
        )
        any_crypto = _involves_crypto(positions, candidate_targets, asset_classes)

        # Opening allocation on a weekend crypto run: a freshly-built session is an
        # empty shell (no positions, no portfolio picks yet) because the build no
        # longer allocates inline — the opening allocation is the first scheduled
        # rebalance. Such a session holds/targets no crypto yet, so ``any_crypto``
        # above is False and the crypto-only run would skip it, stranding a
        # crypto-scoped session empty over the weekend. Since the cron only selects
        # sessions whose configured scope admits crypto, treat an empty shell as
        # crypto-involved so the weekend run can open its crypto sleeve from cash.
        # Established sessions are unaffected (they hold positions or carry picks);
        # the "no free cash to buy crypto" guard below still skips a cashless shell.
        # Rules-based sessions hold stocks only, so their empty shell stays skipped.
        rules_based = session_row.strategy_key in RULE_VARIANTS
        if (
            crypto_only
            and not rules_based
            and not any_crypto
            and not full_ledger
            and not portfolio.stocks
        ):
            any_crypto = True

        # Value the session once (marked to market) and reason off its OWN free
        # cash, not the shared broker's global buying power (D5). ``cash_value`` is
        # the session's unallocated cash; the crypto budget (crypto positions'
        # market value + that cash) sizes the crypto-only sleeve. Computed here —
        # ahead of the pre-agent skip — so a crypto-only run can test whether it has
        # any deployable cash to buy crypto before paying for an agent call.
        valuation = paper_service.compute_session_value(
            session, session_id=session_id, broker=broker
        )
        crypto_budget = (
            sum(
                p["market_value"]
                for p in valuation.positions
                if asset_classes.get(p["ticker"], AssetClass.EQUITY)
                == AssetClass.CRYPTO
            )
            + valuation.cash_value
        )

        # Nothing tradable — skip before ever consulting the agent:
        #  - crypto-only: no crypto held or targeted, OR the session holds no crypto
        #    and has no deployable cash to buy crypto (free cash, net of the reserved
        #    buffer, is <= 0) — it can neither rotate existing crypto nor deploy cash.
        #    This catches a crypto-scoped session holding only equity shares with no
        #    free capital. The buffer reserve mirrors the executor's: a crypto run
        #    reserves the greater of the percentage buffer and the crypto fee
        #    estimate (``CRYPTO_FEE_PCT`` of the budget, a conservative bound).
        #  - full run: the equities market is closed and no crypto is held/targeted.
        # ``crypto_skip_reason`` captures *which* crypto condition fired so the
        # user-facing notification states the true reason rather than asserting
        # both — a stocks-only session skips purely for "holds no crypto" and may
        # well have ample free cash, so claiming "no free cash" would be wrong.
        crypto_skip_reason: str | None = None
        if crypto_only:
            has_crypto_positions = any(
                asset_classes.get(ticker, AssetClass.EQUITY) == AssetClass.CRYPTO
                for ticker in positions
            )
            crypto_reserve = max(
                crypto_budget * settings.REBALANCE_CASH_BUFFER_PCT,
                crypto_budget * settings.CRYPTO_FEE_PCT,
            )
            crypto_deployable_cash = valuation.cash_value - crypto_reserve
            if not any_crypto:
                crypto_skip_reason = "holds no crypto to rebalance"
            elif not has_crypto_positions and crypto_deployable_cash <= 0.0:
                crypto_skip_reason = "no free cash to buy crypto"
            nothing_tradable = crypto_skip_reason is not None
        else:
            nothing_tradable = not market_open and not any_crypto

        if nothing_tradable:
            skip_reason = "no crypto" if crypto_only else "market closed"
            paper_service.record_session_run(
                session,
                session_id=session_id,
                signals_scanned=0,
                signals_actionable=0,
                orders_executed=0,
                orders_skipped=0,
                details=[{"skipped": True, "reason": skip_reason}],
                status=RunStatus.SUCCESS,
                run_trigger=RULES_RUN_TRIGGER if rules_based else "ai_rebalance",
                duration_ms=_elapsed_ms(t0),
                ai_portfolio_event_id=event.id,
            )
            _finish_event(
                session,
                event,
                EventStatus.SKIPPED,
                result_payload=None,
                actions_taken=[],
                duration_ms=_elapsed_ms(t0),
            )
            logger.info("AI rebalance %s skipped: %s", event.id, skip_reason)
            # Inform the user that the engaged run did nothing and why. A no-op when
            # no notifier is supplied (manual rebalance) — see _notify_rebalance_skipped.
            notify_reason = (
                crypto_skip_reason or "holds no crypto to rebalance"
                if crypto_only
                else "market closed with nothing to trade"
            )
            _notify_rebalance_skipped(
                notifier, portfolio.name, notify_reason, crypto_only=crypto_only
            )
            return

        if rules_based:
            run_rules_rebalance(
                session,
                event,
                session_row,
                broker,
                notifier,
                universe=universe,
                ledger=ledger,
                valuation=valuation,
                blocked=blocked,
                market_open=market_open,
                run_date=_run_date(),
                started=t0,
            )
            return

        # The trend gate and its per-run context apply only when this session opted
        # into the technical-indicator trend strategy at build time AND is frozen to
        # the trend prompt version (or later). Sessions that opted out (the default,
        # including every session built before the opt-in existed) or on an earlier
        # (pre-trend) prompt version keep their original ungated behaviour and record
        # no trend context.
        gating_enabled = (
            session_row.use_technical_indicators
            and session_row.rebalance_prompt_version >= TREND_PROMPT_VERSION
        )

        # The company-fundamentals block applies only when this session opted into
        # fundamentals at build time AND is frozen to the fundamentals-aware prompt
        # version (or later). Crypto-only (weekend) runs use the separate
        # crypto_rebalance prompt over crypto, which carries no fundamentals, so the
        # block is never attached there. Opted-out sessions and sessions on an earlier
        # prompt version receive candidates/holdings with no fundamentals attached.
        fundamentals_enabled = (
            bool(session_row.use_fundamentals)
            and not crypto_only
            and session_row.rebalance_prompt_version >= FUNDAMENTALS_PROMPT_VERSION
        )

        # The learned price-direction block applies only when this session opted into
        # price-ML at build time AND is frozen to the price-ML-aware prompt version
        # (or later). Like fundamentals, it is never attached on a crypto-only weekend
        # run (separate crypto prompt). Opted-out sessions and sessions on an earlier
        # prompt version receive candidates/holdings with no price-ML block attached.
        price_ml_enabled = (
            bool(session_row.use_price_ml)
            and not crypto_only
            and session_row.rebalance_prompt_version >= PRICE_ML_PROMPT_VERSION
        )

        # The news-sentiment block applies only when this session opted into news
        # sentiment at build time AND is frozen to the sentiment-aware prompt version
        # (or later). Like fundamentals and price-ML, it is never attached on a
        # crypto-only weekend run (separate crypto prompt). Opted-out sessions and
        # sessions on an earlier prompt version receive candidates/holdings with no
        # news-sentiment block attached.
        news_sentiment_enabled = (
            bool(session_row.use_news_sentiment)
            and not crypto_only
            and session_row.rebalance_prompt_version >= NEWS_SENTIMENT_PROMPT_VERSION
        )
        # The opt-in signals this run actually attaches (after the version and
        # crypto-only gating above), recorded on run_stats for offline attribution.
        enabled_signals = sorted(
            name
            for name, applied in (
                ("technical_indicators", gating_enabled),
                ("fundamentals", fundamentals_enabled),
                ("price_ml", price_ml_enabled),
                ("news_sentiment", news_sentiment_enabled),
            )
            if applied
        )

        # A freshly stopped-out position is quarantined for a cooldown window so the
        # agent cannot immediately re-buy it. Exclude quarantined tickers the session
        # does not currently hold (regardless of the trend opt-in); once the
        # quarantine expires the ticker becomes a candidate again. Held tickers are
        # never excluded so the agent can still decide to keep or sell them.
        held_tickers = {entry.ticker for entry in ledger if entry.quantity}
        quarantined_tickers = paper_service.list_active_quarantined_tickers(
            session, session_id
        )

        def _is_quarantined(ticker: str) -> bool:
            return ticker in quarantined_tickers and ticker not in held_tickers

        # Candidates are restricted to the session's asset scope; the full universe
        # (above) still backs the class map so held positions stay classified.
        scoped_universe = [
            asset
            for asset in universe
            if asset.category in allowed_categories
            and asset.removal_requested_at is None
            and not _is_quarantined(asset.ticker)
        ]
        # Drop tickers the brokerage cannot trade (e.g. a legacy dot-suffixed
        # foreign listing like ``ASML.AS``) so the agent stops re-targeting a name
        # that can never fill. This filters only the candidates offered to the
        # agent; held positions remain in the rebalance's trade set and can still be
        # exited.
        scoped_universe, excluded_candidates = _exclude_unexecutable_candidates(
            scoped_universe, asset_classes, broker
        )
        candidate_snapshots = (
            ti_service.get_latest_snapshots(
                session, [asset.id for asset in scoped_universe]
            )
            if gating_enabled
            else {}
        )
        # Resolve the learned price-direction block per candidate ticker from the
        # stored signals (staleness-bounded; missing/stale → an explicit "unavailable"
        # marker, never a fabricated direction). ``None`` when the session is opted out
        # so no block is attached at all. The as-of clock (market-tz "today") is the
        # service's own seam, matching how the signals are stamped at precompute.
        candidate_price_ml = (
            price_ml_service.resolve_signal_annotations(
                session,
                {asset.ticker: asset.id for asset in scoped_universe},
            )
            if price_ml_enabled
            else None
        )
        # Resolve the recency-weighted news-tone block per candidate ticker. The
        # service degrades gracefully (unconfigured/unreachable service, no recent news,
        # or scoring error → an explicit "unavailable" marker, never a fabricated tone)
        # so a rebalance never fails on sentiment. ``None`` when opted out so no block
        # is attached at all. The as-of clock is the service's own seam.
        candidate_news_sentiment = (
            news_sentiment_service.resolve_sentiment_annotations(
                [asset.ticker for asset in scoped_universe],
            )
            if news_sentiment_enabled
            else None
        )
        candidates, dropped_candidates = _candidates_from_universe(
            scoped_universe,
            candidate_snapshots,
            apply_gate=gating_enabled,
            fundamentals=fundamentals_enabled,
            price_ml_by_ticker=candidate_price_ml,
            news_sentiment_by_ticker=candidate_news_sentiment,
        )
        dropped_candidates.extend(excluded_candidates)
        holding_snapshots = (
            _snapshots_by_ticker(
                session, [entry.ticker for entry in ledger if entry.quantity]
            )
            if gating_enabled
            else None
        )
        # Fundamentals for the holdings are keyed by ticker from the (eager-loaded)
        # universe; a held ticker absent from the universe falls back to the
        # unavailable marker inside ``_build_holdings``.
        holding_fundamentals = (
            {
                asset.ticker: _fundamentals_annotation(asset.fundamentals)
                for asset in universe
            }
            if fundamentals_enabled
            else None
        )
        # Price-ML for the holdings is keyed by ticker from the (eager-loaded)
        # universe; a held ticker absent from the universe falls back to the
        # unavailable marker inside ``_build_holdings``.
        holding_price_ml = (
            price_ml_service.resolve_signal_annotations(
                session,
                {asset.ticker: asset.id for asset in universe},
            )
            if price_ml_enabled
            else None
        )
        # News sentiment for the holdings is resolved by ticker; a held ticker with no
        # recent news falls back to the unavailable marker inside ``_build_holdings``.
        holding_news_sentiment = (
            news_sentiment_service.resolve_sentiment_annotations(
                [entry.ticker for entry in ledger if entry.quantity],
            )
            if news_sentiment_enabled
            else None
        )
        holdings = _build_holdings(
            ledger,
            broker,
            asset_classes,
            holding_snapshots,
            fundamentals_by_ticker=holding_fundamentals,
            price_ml_by_ticker=holding_price_ml,
            news_sentiment_by_ticker=holding_news_sentiment,
        )
        # Newest headlines for every holding and candidate, for every session (with
        # or without news sentiment), so the agent sees what just happened. Best
        # effort: a ticker without news (or a failed fetch) simply carries none.
        run_date = _run_date()
        _attach_recent_headlines(candidates, holdings, run_date=run_date)
        if gating_enabled:
            trend_context = {
                "dropped_candidates": dropped_candidates,
                "candidates": [
                    {"ticker": c["ticker"], "indicators": c["indicators"]}
                    for c in candidates
                ],
                "holdings": [
                    {
                        "ticker": h["ticker"],
                        "indicators": h["indicators"],
                        "reversal_flags": h["reversal_flags"],
                    }
                    for h in holdings
                ],
            }
        # Record the learned price-direction picture the agent was shown this run,
        # even when the trend gate is off, so the run's offline-learning snapshot
        # captures which block (available/unavailable) accompanied each name.
        if price_ml_enabled:
            if trend_context is None:
                trend_context = {}
            trend_context["price_ml"] = {
                "candidates": [
                    {"ticker": c["ticker"], "price_ml": c["price_ml"]}
                    for c in candidates
                ],
                "holdings": [
                    {"ticker": h["ticker"], "price_ml": h["price_ml"]}
                    for h in holdings
                ],
            }
        # Record the news-sentiment picture the agent was shown this run (available/
        # unavailable per name), even when the trend gate is off, for offline learning.
        if news_sentiment_enabled:
            if trend_context is None:
                trend_context = {}
            trend_context["news_sentiment"] = {
                "candidates": [
                    {"ticker": c["ticker"], "news_sentiment": c["news_sentiment"]}
                    for c in candidates
                ],
                "holdings": [
                    {"ticker": h["ticker"], "news_sentiment": h["news_sentiment"]}
                    for h in holdings
                ],
            }
        # Record the fundamentals picture the agent was shown this run (available/
        # unavailable per name), mirroring price-ML and news, for offline learning.
        if fundamentals_enabled:
            if trend_context is None:
                trend_context = {}
            trend_context["fundamentals"] = {
                "candidates": [
                    {"ticker": c["ticker"], "fundamentals": c.get("fundamentals")}
                    for c in candidates
                ],
                "holdings": [
                    {"ticker": h["ticker"], "fundamentals": h.get("fundamentals")}
                    for h in holdings
                ],
            }
        # ``valuation`` and ``crypto_budget`` were computed above (ahead of the
        # pre-agent skip) off this session's own free cash (D5).
        account_summary = {
            "portfolio_value": valuation.total_value,
            "cash_available": valuation.cash_value,
            "total_unrealized_pnl": valuation.unrealized_pnl,
        }
        if crypto_only:
            account_summary["crypto_budget"] = crypto_budget

        # Use the prompt version frozen onto the session at build time, not
        # whatever is active now, so newer prompt versions never change an
        # already-built session's behavior. A crypto-only run uses the session's
        # frozen crypto-scoped prompt (its own kind + version).
        if crypto_only:
            prompt = get_rebalance_prompt_by_version(
                session,
                session_row.crypto_rebalance_prompt_version,
                kind=PromptKind.CRYPTO_REBALANCE,
            )
        else:
            prompt = get_rebalance_prompt_by_version(
                session, session_row.rebalance_prompt_version
            )
        rebalance_guardrails = _guardrail_instruction(
            enabled=bool(session_row.risk_guardrails_enabled),
            max_asset_pct=session_row.max_allocation_pct,
            max_asset_class_pct=session_row.max_asset_class_pct,
            min_positions=session_row.min_positions,
            max_invested_pct=session_row.max_invested_pct,
            asset_scope=asset_scope,
        )
        # Learning feedback (opt-in, frozen at build): when enabled, fetch the
        # session's most recent daily-run snapshots (bounded by its frozen window)
        # and pass them as advisory prior-outcome context. Disabled ⇒ no DB read and
        # a byte-identical prompt.
        recent_outcomes: list[dict[str, Any]] | None = None
        if session_row.learning_feedback_enabled:
            window = (
                session_row.learning_feedback_window
                or settings.LEARNING_FEEDBACK_DEFAULT_WINDOW
            )
            snapshots = paper_service.list_daily_run_snapshots(
                session, session_id=session_id, limit=window
            )
            recent_outcomes = [
                {"run_date": s.run_date.isoformat(), "document": s.document}
                for s in snapshots
            ]
        with record_web_searches() as research, llm_trace(
            str(event_id),
            session_id=str(session_id),
            portfolio_id=str(session_row.portfolio_id),
        ):
            result = agent.rebalance(
                holdings=holdings,
                account_summary=account_summary,
                candidates=candidates,
                risk_profile=risk_profile,
                instructions=prompt.instructions,
                input_template=prompt.input_template,
                guardrails=rebalance_guardrails,
                recent_outcomes=recent_outcomes,
                model=session_row.model,
                run_date=run_date,
            )
        agent_output = result.model_dump(mode="json")
        targets, cash_fraction = _split_cash_targets(
            result.target_allocations, result.cash_pct
        )
        # The holdings shown to the agent can include stocks being removed.
        being_removed = {
            symbol_key(ticker) for ticker in assets_service.list_tickers_being_removed(session)
        }
        targets = [t for t in targets if symbol_key(t.ticker) not in being_removed]

        # Best-effort add of any discovered target ticker not yet in the universe;
        # out-of-scope discoveries are rejected inside ``_add_discovered_assets``.
        universe_tickers = {a.ticker for a in universe}
        target_tickers = _normalize_tickers([t.ticker for t in targets])
        discovered = [
            t
            for t in target_tickers
            if t not in universe_tickers and not _is_quarantined(t)
        ]
        if gating_enabled:
            # A discovered ticker that already has a stored snapshot failing the
            # gate is dropped; genuinely new tickers (no snapshot) are still added.
            discovered, discovered_dropped = _gate_discovered(session, discovered)
            if trend_context is not None:
                trend_context["dropped_candidates"].extend(discovered_dropped)
        has_universe_target = get_universe_target(session) is not None
        _add_discovered_assets(
            session,
            discovered,
            provider,
            broker,
            scope=asset_scope,
            excluded_categories=(
                frozenset({AssetCategory.STOCK}) if has_universe_target else frozenset()
            ),
        )
        if has_universe_target:
            # The executor would buy a rejected discovery as an unknown equity.
            known = {
                symbol_key(asset.ticker)
                for asset in assets_service.list_assets(session, membership=None)
            } | {symbol_key(ticker) for ticker in positions}
            targets = [t for t in targets if symbol_key(t.ticker) in known]

        # Rebuild the class and fractionability maps so any discovered crypto
        # target is classified and each equity's fractionability is known. Use the
        # same membership scope as the initial candidate query so watchlist assets stay
        # classified for opted-in sessions.
        universe = assets_service.list_assets(session, membership=candidate_membership)
        asset_classes = _asset_class_map(universe)
        fractionable = _fractionable_map(universe)

        # Read the guardrail config back off the frozen session row; a disabled or
        # pre-migration session yields no caps and the executor stays normalize-only.
        caps = _guardrail_caps(
            enabled=bool(session_row.risk_guardrails_enabled),
            max_asset_pct=session_row.max_allocation_pct,
            max_asset_class_pct=session_row.max_asset_class_pct,
            max_invested_pct=session_row.max_invested_pct,
            asset_scope=asset_scope,
        )
        # Size the rebalance against the session's current marked-to-market value
        # (current positions' market value + free cash), not the frozen allocated
        # capital, so realised/unrealised gains are redeployed and losses size the
        # targets down. This is the same valuation the KPIs and snapshots use. A
        # crypto-only run sizes against the crypto budget (crypto market value +
        # unallocated cash) so the crypto weights never claim equity capital (D4).
        rebalance_base = crypto_budget if crypto_only else valuation.total_value
        executor = AIPortfolioExecutor(
            broker,
            session_row.allocated_capital,
            session_id=session_row.id,
            account_user_id=session_owner_id(session, session_row.id),
            purpose="ai_rebalance",
        )
        trade_results = executor.execute_rebalance(
            targets=targets,
            current_positions=positions,
            asset_classes=asset_classes,
            market_open=market_open,
            caps=caps,
            base_capital=rebalance_base,
            crypto_only=crypto_only,
            unallocated_cash=valuation.cash_value,
            fractionable=fractionable,
            blocked=blocked,
            cash_fraction=cash_fraction,
            churn=_churn_control(session_row),
            opened_at={entry.ticker: entry.opened_at for entry in ledger},
        )

        # The executor planned a buy-only run with no deployable cash and submitted
        # nothing (most visibly the first rebalance right after a build). Record a
        # SKIPPED run — no trades applied — and inform the user it was a no-op.
        if executor.skipped_noop:
            paper_service.record_session_run(
                session,
                session_id=session_id,
                signals_scanned=len(candidates),
                signals_actionable=0,
                orders_executed=0,
                orders_skipped=0,
                details=[{"skipped": True, "reason": "buy-only, no deployable cash"}],
                status=RunStatus.SUCCESS,
                run_trigger="ai_rebalance",
                duration_ms=_elapsed_ms(t0),
                ai_portfolio_event_id=event.id,
            )
            _finish_event(
                session,
                event,
                EventStatus.SKIPPED,
                result_payload=agent_output,
                actions_taken=[],
                duration_ms=_elapsed_ms(t0),
                research=research,
                trend_context=trend_context,
                run_stats=(
                    _build_run_stats(
                        trade_results=trade_results,
                        executed=0,
                        all_executed=True,
                        churn_holds=executor.churn_holds,
                    )
                    if executor.churn_holds
                    else None
                ),
            )
            logger.info(
                "AI rebalance %s skipped: buy-only with no deployable cash", event.id
            )
            _notify_rebalance_skipped(
                notifier,
                portfolio.name,
                "already deployed — buy-only with no free cash",
                crypto_only=crypto_only,
            )
            return

        executed, realized_pnl = _apply_rebalance_trades(
            session,
            session_id,
            trade_results,
            event_id=event.id,
            asset_classes=asset_classes,
        )

        paper_service.record_session_run(
            session,
            session_id=session_id,
            signals_scanned=len(candidates),
            signals_actionable=executed,
            orders_executed=executed,
            orders_skipped=0,
            details=[tr.to_dict() for tr in trade_results],
            status=RunStatus.SUCCESS,
            run_trigger="ai_rebalance",
            duration_ms=_elapsed_ms(t0),
            ai_portfolio_event_id=event.id,
        )
        paper_service.update_session_last_run(
            session, session_id, trades_delta=executed, pnl_delta=realized_pnl
        )

        # End-state holdings are the targets with a non-trivial weight.
        end_state = sorted(
            {
                _normalize_tickers([t.ticker])[0]
                for t in targets
                if t.allocation_pct > 0 and t.ticker.strip()
            }
        )
        if end_state and set(end_state) != set(portfolio.stocks):
            portfolios_service.update_portfolio_stocks(session, portfolio.id, end_state)

        all_executed = all(tr.executed for tr in trade_results)
        status = EventStatus.SUCCEEDED if all_executed else EventStatus.PARTIAL
        _finish_event(
            session,
            event,
            status,
            result_payload=agent_output,
            actions_taken=[tr.to_dict() for tr in trade_results],
            duration_ms=_elapsed_ms(t0),
            research=research,
            trend_context=trend_context,
            run_stats=_build_run_stats(
                trade_results=trade_results,
                executed=executed,
                all_executed=all_executed,
                realized_pnl=realized_pnl,
                account_summary=account_summary,
                trend_context=trend_context,
                enabled_signals=enabled_signals,
                churn_holds=executor.churn_holds,
                guardrail_observations=_min_positions_observation(
                    rebalance_guardrails,
                    sum(
                        1
                        for t in result.target_allocations
                        if t.allocation_pct > 0
                    ),
                ),
            ),
            model=session_row.model,
        )
        logger.info("AI rebalance %s completed: %s trades executed", event.id, executed)

        # Notify only when the daily path supplied a notifier and orders actually
        # went out; a run that executed nothing is not worth a push. A crypto-only
        # run reuses this same path, labelled so the user can tell the weekend
        # crypto cadence apart from the full weekday rebalance.
        if notifier is not None and executed > 0:
            label = "crypto rebalanced" if crypto_only else "rebalanced"
            _notify_safely(
                notifier,
                title=f"Cadence: {portfolio.name} {label}",
                message=_rebalance_success_message(
                    portfolio.name, trade_results, realized_pnl
                ),
            )
    except Exception as exc:
        session.rollback()
        logger.exception("AI rebalance %s failed", event_id)
        reason = _humanize_failure(exc)
        _fail_event(
            session,
            event_id,
            reason,
            _elapsed_ms(t0),
            research=research,
            trend_context=trend_context,
        )
        if notifier is not None:
            _notify_safely(
                notifier,
                title="Cadence: daily rebalance failed",
                message=f"Rebalance {event_id} failed: {reason}",
            )


#: The market timezone the run's date is taken in.
_MARKET_TZ = ZoneInfo("America/New_York")


def _run_date() -> date:
    """Today in the market timezone — the date the agent is told (a test seam)."""
    return datetime.now(tz=_MARKET_TZ).date()


def _attach_recent_headlines(
    candidates: list[dict[str, Any]],
    holdings: list[dict[str, Any]],
    *,
    run_date: date,
) -> None:
    """Set ``recent_headlines`` on every candidate / holding that has some (in place)."""
    rows = [*candidates, *holdings]
    headlines = news_headlines.recent_headlines(
        [row["ticker"] for row in rows], as_of=run_date
    )
    for row in rows:
        found = headlines.get(row["ticker"])
        if found:
            row["recent_headlines"] = found

