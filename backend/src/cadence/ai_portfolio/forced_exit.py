"""Sell one whole holding of a portfolio outside its rebalances."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from cadence.accounts.lookups import session_owner_id
from cadence.ai_portfolio._helpers import _elapsed_ms, _order_action
from cadence.ai_portfolio.executor import AIPortfolioExecutor, booking_quantity
from cadence.broker.base import Broker
from cadence.broker.models import AssetClass, Position
from cadence.orders import journal
from cadence.orders.models import OrderOwnerKind
from cadence.orders.reconcile import reconcile_orders
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import RunStatus
from cadence.paper_trading.models import PaperTradingSession

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExitCause:
    """How the trade and the run of a forced exit are recorded."""

    signal_type: str
    run_trigger: str


@dataclass(frozen=True)
class ForcedExit:
    """A sell order that was sent; ``booked_quantity`` is ``None`` while it is not filled."""

    ticker: str
    shares: float
    price: float
    booked_quantity: float | None
    realized_pnl: float
    sent_at: datetime

    @property
    def is_pending(self) -> bool:
        return self.booked_quantity is None


def sell_position(
    session: Session,
    session_row: PaperTradingSession,
    ticker: str,
    asset_class: AssetClass,
    *,
    broker: Broker,
    cause: ExitCause,
) -> ForcedExit | None:
    """Sell the whole position and record the trade and a run without an AI event.

    A sell that is not filled within the fill wait is booked later by the journal
    reconciler. Returns ``None`` when nothing was sent: the ticker still has an
    unresolved order, so selling again could sell twice, an earlier sell turned out to
    be filled, or the sell did not execute.
    """
    t0 = time.monotonic()
    # Book any order an earlier run sent but never recorded before trading again.
    reconcile_orders(
        session, broker, owner_kind=OrderOwnerKind.AI_SESSION, owner_id=session_row.id
    )
    if journal.has_unresolved(
        session,
        owner_kind=OrderOwnerKind.AI_SESSION,
        owner_id=session_row.id,
        ticker=ticker,
    ):
        logger.info(
            "%s: %s (session %s) still has an open order; skipping",
            cause.signal_type,
            ticker,
            session_row.id,
        )
        return None
    # Read only now: the reconcile may have booked an earlier sell of this holding.
    entry = paper_service.get_open_position(session, session_row.id, ticker)
    if entry is None:
        return None
    position = Position(symbol=ticker, quantity=entry.quantity, avg_cost=entry.avg_cost)
    executor = AIPortfolioExecutor(
        broker,
        session_row.allocated_capital,
        session_id=session_row.id,
        account_user_id=session_owner_id(session, session_row.id),
        purpose=cause.signal_type,
    )
    trade_results = executor.execute_close(
        {ticker: position}, asset_classes={ticker: asset_class}
    )
    result = next((tr for tr in trade_results if tr.executed), None)
    if result is None:
        logger.info(
            "%s: sell for %s (session %s) did not execute",
            cause.signal_type,
            ticker,
            session_row.id,
        )
        return None

    fill_price = result.filled_price or result.price or 0.0
    now = datetime.now(tz=UTC)
    booked_quantity = booking_quantity(result)
    realized_pnl = 0.0
    if booked_quantity is not None:
        realized_pnl = paper_service.book_fill(
            session,
            session_id=session_row.id,
            ticker=result.ticker,
            side=_order_action(result.side),
            quantity=booked_quantity,
            price=fill_price,
            filled_price=result.filled_price,
            signal_type=cause.signal_type,
            asset_class=asset_class,
            order_id=result.order_id,
            order_status=result.order_status,
            filled_quantity=result.filled_quantity or None,
            client_order_id=result.client_order_id,
            now=now,
        )
    paper_service.record_session_run(
        session,
        session_id=session_row.id,
        signals_scanned=1,
        signals_actionable=1,
        orders_executed=1,
        orders_skipped=0,
        details=[result.to_dict()],
        status=RunStatus.SUCCESS,
        run_trigger=cause.run_trigger,
        duration_ms=_elapsed_ms(t0),
    )
    paper_service.update_session_last_run(
        session, session_row.id, trades_delta=1, pnl_delta=realized_pnl
    )
    sale = ForcedExit(
        ticker=result.ticker,
        shares=result.shares,
        price=fill_price,
        booked_quantity=booked_quantity,
        realized_pnl=realized_pnl,
        sent_at=now,
    )
    logger.info(
        "%s: %s %s %s @ ~$%.2f (session %s)",
        cause.signal_type,
        "sent (awaiting fill)" if sale.is_pending else "exited",
        sale.shares,
        sale.ticker,
        sale.price,
        session_row.id,
    )
    return sale
