"""US stock market days and hours (New York time), calculated without any request."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from cadence.backtests.constants import BacktestBarSize

MARKET_TIMEZONE = ZoneInfo("America/New_York")
MARKET_OPEN = time(9, 30)
MARKET_CLOSE = time(16, 0)

_BAR_LENGTH = {
    BacktestBarSize.FIVE_MIN: timedelta(minutes=5),
    BacktestBarSize.ONE_HOUR: timedelta(hours=1),
}

#: Closures that follow no yearly rule (days of mourning).
_SPECIAL_CLOSURES = frozenset({date(2018, 12, 5), date(2025, 1, 9)})


def _easter(year: int) -> date:
    """Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def _nth_monday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(-first.weekday()) % 7 + 7 * (nth - 1))


def _observed(day: date) -> date:
    """The weekday on which a fixed-date holiday closes the market."""
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def market_holidays(year: int) -> frozenset[date]:
    """Weekdays of ``year`` on which the US stock market is closed all day."""
    november_first = date(year, 11, 1)
    first_thursday = november_first + timedelta(days=(3 - november_first.weekday()) % 7)
    last_monday_of_may = date(year, 5, 31) - timedelta(days=date(year, 5, 31).weekday())
    holidays = {
        _nth_monday(year, 1, 3),
        _nth_monday(year, 2, 3),
        _easter(year) - timedelta(days=2),
        last_monday_of_may,
        _observed(date(year, 7, 4)),
        _nth_monday(year, 9, 1),
        first_thursday + timedelta(days=21),
        _observed(date(year, 12, 25)),
    }
    if year >= 2022:
        holidays.add(_observed(date(year, 6, 19)))
    # A New Year's Day on a Saturday is not moved to the Friday before.
    new_year = date(year, 1, 1)
    if new_year.weekday() != 5:
        holidays.add(_observed(new_year))
    return frozenset(holidays | {day for day in _SPECIAL_CLOSURES if day.year == year})


def trading_days(start: date, end: date) -> list[date]:
    """Every trading day from ``start`` to ``end``, both included."""
    holidays = {
        day for year in range(start.year, end.year + 1) for day in market_holidays(year)
    }
    days = (start + timedelta(days=offset) for offset in range((end - start).days + 1))
    return [day for day in days if day.weekday() < 5 and day not in holidays]


def market_time(day: date, at: time) -> datetime:
    """A New York wall-clock time as an aware datetime."""
    return datetime.combine(day, at, tzinfo=MARKET_TIMEZONE)


def bar_times(bar_size: BacktestBarSize, timestamp: datetime) -> tuple[datetime, datetime]:
    """When a bar starting at ``timestamp`` can first be traded, and when it ends.

    A day bar covers the regular session, whatever time of day Alpaca stamps it with.
    """
    local = timestamp.astimezone(MARKET_TIMEZONE)
    if bar_size is BacktestBarSize.ONE_DAY:
        return market_time(local.date(), MARKET_OPEN), market_time(local.date(), MARKET_CLOSE)
    end = timestamp + _BAR_LENGTH[bar_size]
    return max(timestamp, market_time(local.date(), MARKET_OPEN)), end


def in_regular_hours(bar_size: BacktestBarSize, timestamp: datetime) -> bool:
    """Whether a bar overlaps the regular session (9:30 to 16:00)."""
    if bar_size is BacktestBarSize.ONE_DAY:
        return True
    local = timestamp.astimezone(MARKET_TIMEZONE)
    return (
        local.time() < MARKET_CLOSE
        and (local + _BAR_LENGTH[bar_size]).time() > MARKET_OPEN
    )
