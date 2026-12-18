"""Enumerations for savings plans."""

from __future__ import annotations

from enum import StrEnum


class SavingsPlanFrequency(StrEnum):
    """How often a savings plan pays."""

    WEEKLY = "weekly"
    MONTHLY = "monthly"


class PaymentOutcome(StrEnum):
    """What happened to one due savings-plan payment."""

    BOOKED = "booked"
    SKIPPED_INSUFFICIENT_CAPITAL = "skipped_insufficient_capital"


MIN_AMOUNT = 1.0
MAX_DAY_OF_MONTH = 28
DEFAULT_PAYMENT_LIMIT = 10
MAX_PAYMENT_LIMIT = 100
