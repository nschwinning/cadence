"""The rebalance of a rules-based portfolio, from the decision to the finished event.

Called by the rebalance flow, which has already booked open orders, valued the session and
skipped runs with nothing to trade, and which records an exception as a failed run.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import date

from sqlalchemy.orm import Session

from cadence.accounts.lookups import session_owner_id
from cadence.ai_portfolio._helpers import (
    _apply_rebalance_trades,
    _asset_class_map,
    _build_run_stats,
    _churn_control,
    _elapsed_ms,
    _exclude_unexecutable_candidates,
    _finish_event,
    _fractionable_map,
    lists_of,
)
from cadence.ai_portfolio.agent import AITargetAllocation
from cadence.ai_portfolio.constants import EventStatus
from cadence.ai_portfolio.executor import AIPortfolioExecutor
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.ai_portfolio.notifications import _notify_safely, _rebalance_success_message
from cadence.ai_portfolio.rules_decision import decide_live
from cadence.assets.category import AssetCategory, AssetList
from cadence.assets.evaluation import CRITERION_HISTORY
from cadence.assets.lists import is_kept
from cadence.assets.models import Asset
from cadence.backtests.bars import HistoricalBars
from cadence.backtests.service import as_stock, eligible_stocks
from cadence.broker.base import Broker
from cadence.broker.models import Position
from cadence.credentials.resolver import KeyResolver, historical_bars_for
from cadence.notify.base import Notifier
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import RunStatus
from cadence.paper_trading.models import PaperTradingSession, SessionPosition
from cadence.paper_trading.service import SessionValuation
from cadence.portfolios import service as portfolios_service

logger = logging.getLogger(__name__)

RULES_RUN_TRIGGER = "rules_rebalance"


def _bar_source(session: Session, owner: uuid.UUID) -> HistoricalBars:
    """Past bars through the owner's Alpaca keys (a test seam)."""
    return historical_bars_for(KeyResolver(session).keys(owner))


def _is_rankable_young_company(asset: Asset) -> bool:
    """Emerging companies often lack the history; the rules need only about a year of prices."""
    return (
        asset.category == AssetCategory.STOCK
        and bool(asset.criteria_results)
        and all(
            result["passed"] or result["name"] == CRITERION_HISTORY
            for result in asset.criteria_results
        )
    )


def run_rules_rebalance(
    session: Session,
    event: AIPortfolioEvent,
    session_row: PaperTradingSession,
    broker: Broker,
    notifier: Notifier | None,
    *,
    assets: list[Asset],
    ledger: Sequence[SessionPosition],
    valuation: SessionValuation,
    blocked: frozenset[str],
    market_open: bool,
    run_date: date,
    started: float,
) -> None:
    owner = session_owner_id(session, session_row.id)
    own_lists = lists_of(session_row)
    asset_classes = _asset_class_map(assets)
    stocks = eligible_stocks(session, [AssetList(session_row.universe)])
    eligible = {stock.ticker for stock in stocks}
    young_companies = [
        as_stock(asset)
        for asset in assets
        if session_row.include_watchlist
        and asset.ticker not in eligible
        and is_kept(asset, own_lists)
        and _is_rankable_young_company(asset)
    ]
    tickers = eligible | {stock.ticker for stock in young_companies}
    _, untradable = _exclude_unexecutable_candidates(
        [asset for asset in assets if asset.ticker in tickers], asset_classes, broker
    )
    live = decide_live(
        _bar_source(session, owner),
        session_row.strategy_key,
        stocks=stocks,
        young_companies=young_companies,
        held={entry.ticker for entry in ledger if entry.quantity},
        must_not_buy=paper_service.list_active_quarantined_tickers(session, session_row.id)
        | {entry["ticker"] for entry in untradable},
        run_date=run_date,
    )

    weights = live.decision.weights
    names = {asset.ticker: asset.name for asset in assets}
    reasons = {item.ticker: item.reason for item in live.decision.decisions}
    executor = AIPortfolioExecutor(
        broker,
        session_row.allocated_capital,
        session_id=session_row.id,
        account_user_id=owner,
        purpose=RULES_RUN_TRIGGER,
    )
    trade_results = executor.execute_rebalance(
        targets=[
            AITargetAllocation(
                ticker=ticker,
                company_name=names.get(ticker) or ticker,
                allocation_pct=weight,
                investment_thesis=reasons[ticker],
                confidence=1.0,
            )
            for ticker, weight in weights.items()
        ],
        current_positions={
            entry.ticker: Position(
                symbol=entry.ticker, quantity=entry.quantity, avg_cost=entry.avg_cost
            )
            for entry in ledger
        },
        asset_classes=asset_classes,
        market_open=market_open,
        base_capital=valuation.total_value,
        unallocated_cash=valuation.cash_value,
        fractionable=_fractionable_map(assets),
        blocked=blocked,
        cash_fraction=max(0.0, 1.0 - sum(weights.values())),
        churn=_churn_control(session_row),
        opened_at={entry.ticker: entry.opened_at for entry in ledger},
        redeploy_unfilled=False,
    )

    executed, realized_pnl = _apply_rebalance_trades(
        session,
        session_row.id,
        trade_results,
        event_id=event.id,
        asset_classes=asset_classes,
        signal_prefix=RULES_RUN_TRIGGER,
    )
    paper_service.record_session_run(
        session,
        session_id=session_row.id,
        signals_scanned=live.record.ranked_stocks,
        signals_actionable=executed,
        orders_executed=executed,
        orders_skipped=0,
        details=[result.to_dict() for result in trade_results],
        status=RunStatus.SUCCESS,
        run_trigger=RULES_RUN_TRIGGER,
        duration_ms=_elapsed_ms(started),
        ai_portfolio_event_id=event.id,
    )
    paper_service.update_session_last_run(
        session, session_row.id, trades_delta=executed, pnl_delta=realized_pnl
    )
    portfolio = portfolios_service.update_portfolio_stocks(
        session, session_row.portfolio_id, sorted(weights), allow_empty=True
    )

    all_executed = all(result.executed for result in trade_results)
    _finish_event(
        session,
        event,
        EventStatus.SUCCEEDED if all_executed else EventStatus.PARTIAL,
        result_payload=live.record.model_dump(mode="json"),
        actions_taken=[result.to_dict() for result in trade_results],
        duration_ms=_elapsed_ms(started),
        run_stats=_build_run_stats(
            trade_results=trade_results,
            executed=executed,
            all_executed=all_executed,
            realized_pnl=realized_pnl,
            account_summary={
                "portfolio_value": valuation.total_value,
                "cash_available": valuation.cash_value,
                "total_unrealized_pnl": valuation.unrealized_pnl,
            },
            churn_holds=executor.churn_holds,
        ),
    )
    logger.info("Rules rebalance %s completed: %s trades executed", event.id, executed)

    if notifier is not None and executed > 0:
        _notify_safely(
            notifier,
            title=f"Cadence: {portfolio.name} rebalanced",
            message=_rebalance_success_message(portfolio.name, trade_results, realized_pnl),
        )
