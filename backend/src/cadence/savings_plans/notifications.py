"""Push notifications for booked and skipped savings-plan payments."""

from __future__ import annotations

import logging

from cadence.notify.base import Notifier

logger = logging.getLogger(__name__)


def savings_plan_title(portfolio_name: str) -> str:
    return f"Cadence: {portfolio_name} savings plan"


def booked_message(portfolio_name: str, amount: float) -> str:
    return (
        f"${amount:,.2f} added to {portfolio_name}; it will be invested at the next "
        "scheduled rebalance."
    )


def skipped_message(portfolio_name: str, amount: float, available: float) -> str:
    return (
        f"${amount:,.2f} savings-plan payment for {portfolio_name} skipped — not enough "
        f"free capital in the account (available ${max(available, 0.0):,.2f})."
    )


def notify_safely(notifier: Notifier, *, title: str, message: str) -> None:
    """Send a notification; a failure never affects the booking."""
    try:
        notifier.send(message, title=title)
    except Exception:
        logger.warning("savings plan notification failed", exc_info=True)
