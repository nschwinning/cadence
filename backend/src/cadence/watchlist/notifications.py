"""Push notifications about watchlist updates and the sales they cause."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from cadence.ai_portfolio.forced_exit import ForcedExit
from cadence.ai_portfolio.notifications import _notify_safely, _signed_money
from cadence.notify.base import Notifier
from cadence.watchlist.constants import UpdateStatus
from cadence.watchlist.models import ChangedStock, WatchlistUpdate


def notify_update(notifier: Notifier, update: WatchlistUpdate) -> None:
    """Name the stocks an update added and removed; silent when nothing changed."""
    lines = [
        f"{label}: {_tickers(stocks)}"
        for label, stocks in (("Added", update.added), ("Removed", update.removed))
        if stocks
    ]
    if not lines:
        return
    if update.status == UpdateStatus.FAILED.value:
        lines.append(f"The update then failed: {update.error}")
    _notify_safely(notifier, title="Cadence: watchlist updated", message="\n".join(lines))


def notify_sales(notifier: Notifier, portfolio_name: str, sales: Sequence[ForcedExit]) -> None:
    """Tell the owner which removed stocks one portfolio sold."""
    _notify_safely(
        notifier,
        title=f"Cadence: {portfolio_name} watchlist removal",
        message="\n".join(
            [f"{portfolio_name}: selling stocks removed from the watchlist", *map(_line, sales)]
        ),
    )


def _tickers(stocks: Iterable[ChangedStock]) -> str:
    return ", ".join(stock["ticker"] for stock in stocks)


def _line(sale: ForcedExit) -> str:
    if sale.is_pending:
        return f"SELL {sale.shares:g} {sale.ticker} sent, awaiting fill (~${sale.price:,.2f})"
    return (
        f"SELL {sale.shares:g} {sale.ticker} @ ${sale.price:,.2f}, "
        f"realized P&L: {_signed_money(sale.realized_pnl)}"
    )
