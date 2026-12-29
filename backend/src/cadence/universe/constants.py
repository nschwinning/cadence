"""Constants of the monthly universe update."""

from __future__ import annotations

from datetime import timedelta

#: The index the universe follows.
BASELINE_INDEX = "S&P 500"

#: The sectors of the index as its list names them.
INDEX_SECTORS = frozenset(
    {
        "Communication Services",
        "Consumer Discretionary",
        "Consumer Staples",
        "Energy",
        "Financials",
        "Health Care",
        "Industrials",
        "Information Technology",
        "Materials",
        "Real Estate",
        "Utilities",
    }
)

#: Allowed target number of universe stocks.
MIN_TARGET_STOCKS = 55
MAX_TARGET_STOCKS = 400

#: Every sector gets at least this many stocks.
MIN_SECTOR_STOCKS = 5

#: Share of the target an update may trim from overfull sectors (rounded up).
TRIM_LIMIT_PERCENT = 5

#: What a believable index list looks like; anything else fails the update.
MIN_INDEX_STOCKS = 480
MAX_INDEX_STOCKS = 520
MAX_LIST_DIFFERENCE = 10
MAX_LIST_AGE = timedelta(days=14)

#: An update still running after this time counts as failed (its process died).
UPDATE_TIMEOUT = timedelta(hours=1)
