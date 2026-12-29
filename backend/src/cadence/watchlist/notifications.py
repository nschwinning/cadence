"""Push notifications about updates of the watchlist and the universe."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from cadence.ai_portfolio.notifications import _notify_safely
from cadence.notify.base import Notifier
from cadence.watchlist.constants import UpdateStatus
from cadence.watchlist.models import ChangedStock, WatchlistUpdate


def notify_update(notifier: Notifier, update: WatchlistUpdate) -> None:
    """Name the stocks an update added and removed; silent when nothing changed."""
    notify_changes(
        notifier,
        "Cadence: watchlist updated",
        {"Added": update.added, "Removed": update.removed},
        error=update.error if update.status == UpdateStatus.FAILED.value else None,
    )


def notify_changes(
    notifier: Notifier,
    title: str,
    changes: Mapping[str, list[ChangedStock]],
    *,
    error: str | None,
) -> None:
    """Name the changed stocks per label; silent when nothing changed."""
    lines = [f"{label}: {_tickers(stocks)}" for label, stocks in changes.items() if stocks]
    if not lines:
        return
    if error is not None:
        lines.append(f"The update then failed: {error}")
    _notify_safely(notifier, title=title, message="\n".join(lines))


def _tickers(stocks: Iterable[ChangedStock]) -> str:
    return ", ".join(stock["ticker"] for stock in stocks)
