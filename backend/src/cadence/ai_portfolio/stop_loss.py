"""Automatic stop-loss scan for opted-in AI sessions.

Marks each held position against a live quote and fully exits one that has breached
``avg_cost x (1 - stop_loss_pct)`` (equity exits gated on market hours, crypto 24/7),
recording the sale, realized P&L, the flat fee, a ``stop_loss`` run and a cooldown
quarantine, then firing a best-effort notification. Per-session/per-position work is
isolated so one failure never aborts the scan.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from cadence.ai_portfolio._helpers import _asset_class_map
from cadence.ai_portfolio.constants import MANAGED_STRATEGY_KEYS
from cadence.ai_portfolio.forced_exit import ExitCause, sell_position
from cadence.ai_portfolio.notifications import _notify_safely, _stop_loss_message
from cadence.assets import service as assets_service
from cadence.broker.base import Broker
from cadence.broker.models import AssetClass
from cadence.config import settings
from cadence.notify.base import Notifier
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import (
    STOP_LOSS_RUN_TRIGGER,
    STOP_LOSS_SIGNAL_TYPE,
    SessionStatus,
)
from cadence.paper_trading.models import PaperTradingSession, SessionPosition

logger = logging.getLogger(__name__)

_STOP_LOSS = ExitCause(STOP_LOSS_SIGNAL_TYPE, STOP_LOSS_RUN_TRIGGER)


@dataclass(frozen=True)
class StopLossOutcome:
    """One stopped-out position recorded by a scan (for the endpoint summary)."""

    session_id: uuid.UUID
    ticker: str
    quantity: float
    exit_price: float
    realized_pnl: float


def _trading_days_ahead(start: datetime, trading_days: int) -> datetime:
    """Return ``start`` advanced by ``trading_days`` weekday (Mon–Fri) days.

    A weekday approximation of market days (no exchange-holiday calendar): exact
    calendar precision is not required for a cooldown. ``trading_days <= 0`` returns
    ``start`` unchanged.
    """
    moment = start
    remaining = trading_days
    while remaining > 0:
        moment += timedelta(days=1)
        if moment.weekday() < 5:  # Mon–Fri
            remaining -= 1
    return moment


def scan_stop_losses(
    session: Session,
    *,
    broker: Broker,
    notifier: Notifier | None = None,
    owner_ids: set[uuid.UUID] | None = None,
) -> list[StopLossOutcome]:
    """Scan all active opted-in sessions and stop out breached positions.

    For every active AI session that opted into the automatic stop-loss, each held
    position is marked against a live quote (batched across the deduped union of held
    tickers) and fully exited when ``price ≤ avg_cost × (1 − stop_loss_pct)``. Equity
    exits are guarded by market status (only when the equities market is open); crypto
    exits run around the clock. A position whose quote is missing is left untouched for
    the next scan. Each stop-out reuses the shared recording path — a ``stop_loss``
    trade with no AI-event reference, a closed position with realized P&L, the flat
    transaction cost, a ``stop_loss`` session run, a cooldown quarantine, and a
    best-effort notification. Per-session and per-position work is wrapped so one
    failure never aborts the rest of the scan. Returns the stop-outs recorded.

    ``owner_ids`` limits the scan to those owners' sessions (``broker`` must be their
    account's broker).
    """
    sessions = paper_service.list_sessions(
        session, status=SessionStatus.ACTIVE, limit=500, owner_ids=owner_ids
    )
    targets = [
        s
        for s in sessions
        if s.strategy_key in MANAGED_STRATEGY_KEYS
        and s.stop_loss_enabled
        and s.stop_loss_pct
    ]
    if not targets:
        return []

    universe = assets_service.list_assets(session, lists=None)
    asset_classes = _asset_class_map(universe)
    market_open = broker.is_market_open()

    # Read every opted-in session's ledger once, then price the deduped union of held
    # tickers in a single batched quote request (respecting the rate limit).
    ledgers = {s.id: paper_service.list_open_positions(session, s.id) for s in targets}
    all_tickers = sorted(
        {
            entry.ticker
            for entries in ledgers.values()
            for entry in entries
            if entry.quantity
        }
    )
    quotes: dict[str, Any] = {}
    if all_tickers:
        try:
            quotes = broker.get_quotes(all_tickers)
        except Exception as exc:  # noqa: BLE001 - pricing is best-effort
            logger.warning("stop-loss: batched quote fetch failed: %s", exc)
            quotes = {}

    outcomes: list[StopLossOutcome] = []
    for session_row in targets:
        try:
            outcomes.extend(
                _scan_session_stop_losses(
                    session,
                    session_row,
                    ledger=ledgers[session_row.id],
                    quotes=quotes,
                    asset_classes=asset_classes,
                    market_open=market_open,
                    broker=broker,
                    notifier=notifier,
                )
            )
        except Exception:
            session.rollback()
            logger.exception(
                "stop-loss scan failed for session %s", session_row.id
            )

    if outcomes:
        logger.info("Stop-loss scan stopped out %s position(s)", len(outcomes))
    return outcomes


def _scan_session_stop_losses(
    session: Session,
    session_row: PaperTradingSession,
    *,
    ledger: list[SessionPosition],
    quotes: dict[str, Any],
    asset_classes: dict[str, AssetClass],
    market_open: bool,
    broker: Broker,
    notifier: Notifier | None,
) -> list[StopLossOutcome]:
    """Evaluate and stop out one session's breached positions; return the stop-outs."""
    threshold = session_row.stop_loss_pct
    if not threshold:
        return []

    outcomes: list[StopLossOutcome] = []
    for entry in ledger:
        try:
            if not entry.quantity:
                continue
            cls = asset_classes.get(entry.ticker, AssetClass.EQUITY)
            # Equity exits only when the market is open; crypto trades 24/7.
            if cls == AssetClass.EQUITY and not market_open:
                continue
            price = paper_service.quote_price(quotes.get(entry.ticker))
            if price is None:
                # Missing quote: leave the position untouched for the next scan.
                continue
            trigger = entry.avg_cost * (1 - threshold)
            if price > trigger:
                continue
            outcome = _stop_out_position(
                session,
                session_row,
                entry,
                cls,
                broker=broker,
                notifier=notifier,
            )
            if outcome is not None:
                outcomes.append(outcome)
        except Exception:
            session.rollback()
            logger.exception(
                "stop-loss failed for %s (session %s)",
                entry.ticker,
                session_row.id,
            )
    return outcomes


def _stop_out_position(
    session: Session,
    session_row: PaperTradingSession,
    entry: SessionPosition,
    cls: AssetClass,
    *,
    broker: Broker,
    notifier: Notifier | None,
) -> StopLossOutcome | None:
    """Fully exit one breached position and record it as stop-loss activity.

    On top of the shared sell step, the ticker is quarantined from the moment the sell
    was sent and a best-effort notification is fired. Returns the outcome, or ``None``
    when nothing was sent.
    """
    sale = sell_position(
        session, session_row, entry.ticker, cls, broker=broker, cause=_STOP_LOSS
    )
    if sale is None:
        return None

    # Quarantine the ticker so the next rebalance cannot immediately re-buy it.
    paper_service.add_stop_loss_quarantine(
        session,
        session_id=session_row.id,
        ticker=sale.ticker,
        excluded_until=_trading_days_ahead(
            sale.sent_at, settings.STOP_LOSS_COOLDOWN_TRADING_DAYS
        ),
    )

    if notifier is not None:
        try:
            label = session_row.portfolio_name or session_row.strategy_key
        except Exception:  # noqa: BLE001 - fall back to the strategy key for the label
            label = session_row.strategy_key
        _notify_safely(
            notifier,
            title=f"Cadence: {label} stop-loss",
            message=_stop_loss_message(
                label,
                sale.ticker,
                sale.shares,
                sale.price,
                sale.realized_pnl,
                pending=sale.is_pending,
            ),
        )

    return StopLossOutcome(
        session_id=session_row.id,
        ticker=sale.ticker,
        quantity=sale.booked_quantity or 0.0,
        exit_price=sale.price,
        realized_pnl=sale.realized_pnl,
    )
