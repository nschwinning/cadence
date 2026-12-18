"""Pure savings-plan terms validation and payment-date arithmetic."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from cadence.savings_plans.constants import MAX_DAY_OF_MONTH, MIN_AMOUNT, SavingsPlanFrequency
from cadence.savings_plans.errors import InvalidSavingsPlanError

MARKET_TZ = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class SavingsPlanTerms:
    """What a plan pays and when: the user-chosen part of a plan."""

    amount: float
    frequency: SavingsPlanFrequency
    weekday: int | None = None
    day_of_month: int | None = None

    def to_payload(self) -> dict[str, Any]:
        return {
            "amount": self.amount,
            "frequency": self.frequency.value,
            "weekday": self.weekday,
            "day_of_month": self.day_of_month,
        }

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> SavingsPlanTerms:
        weekday = payload.get("weekday")
        day = payload.get("day_of_month")
        return cls(
            amount=float(payload["amount"]),
            frequency=SavingsPlanFrequency(payload["frequency"]),
            weekday=None if weekday is None else int(weekday),
            day_of_month=None if day is None else int(day),
        )


def today_et() -> date:
    """The current America/New_York calendar date."""
    return datetime.now(tz=MARKET_TZ).date()


def validate_terms(terms: SavingsPlanTerms) -> None:
    """Raise :class:`InvalidSavingsPlanError` unless ``terms`` describe a valid plan."""
    if terms.amount < MIN_AMOUNT:
        raise InvalidSavingsPlanError(f"amount must be at least ${MIN_AMOUNT:.2f}")
    if abs(terms.amount * 100 - round(terms.amount * 100)) > 1e-6:
        raise InvalidSavingsPlanError("amount must have at most two decimal places")
    if terms.frequency == SavingsPlanFrequency.WEEKLY:
        if terms.weekday is None or not 0 <= terms.weekday <= 6:
            raise InvalidSavingsPlanError("a weekly plan needs a weekday from 0 (Monday) to 6")
        if terms.day_of_month is not None:
            raise InvalidSavingsPlanError("a weekly plan has no day of the month")
    elif terms.frequency == SavingsPlanFrequency.MONTHLY:
        if terms.day_of_month is None or not 1 <= terms.day_of_month <= MAX_DAY_OF_MONTH:
            raise InvalidSavingsPlanError(
                f"a monthly plan needs a day of the month from 1 to {MAX_DAY_OF_MONTH}"
            )
        if terms.weekday is not None:
            raise InvalidSavingsPlanError("a monthly plan has no weekday")
    else:  # pragma: no cover - the enum is closed
        raise InvalidSavingsPlanError(f"unknown frequency {terms.frequency!r}")


def next_payment_date(
    frequency: SavingsPlanFrequency | str,
    weekday: int | None,
    day_of_month: int | None,
    after: date,
) -> date:
    """The first schedule date strictly after ``after``."""
    if SavingsPlanFrequency(frequency) == SavingsPlanFrequency.WEEKLY:
        assert weekday is not None
        days_ahead = (weekday - after.weekday()) % 7 or 7
        return after + timedelta(days=days_ahead)
    assert day_of_month is not None
    if after.day < day_of_month:
        return after.replace(day=day_of_month)
    if after.month == 12:
        return date(after.year + 1, 1, day_of_month)
    return date(after.year, after.month + 1, day_of_month)
