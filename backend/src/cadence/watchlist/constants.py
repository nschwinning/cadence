"""Constants of the weekly watchlist update."""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum

from cadence.assets.evaluation import CRITERION_AVG_DAILY_TURNOVER, CRITERION_PRICE


class UpdateStatus(StrEnum):
    """Status of one update. Values are part of the API contract."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


#: Allowed target size in percent of the universe.
MIN_TARGET_PERCENT = 1
MAX_TARGET_PERCENT = 50

#: Share of the target size an update may replace with better stocks (rounded up).
REPLACEMENT_LIMIT_PERCENT = 20

#: Criteria a stock must meet to stay on or join the watchlist. Market cap and history
#: are not among them, because the watchlist is for young and small companies.
REQUIRED_CRITERIA = {
    CRITERION_PRICE: "price",
    CRITERION_AVG_DAILY_TURNOVER: "average daily turnover",
}

#: How long a stock removed by an update is not added again by one.
READD_BLOCK = timedelta(days=90)

#: An update still running after this time counts as failed (its process died).
UPDATE_TIMEOUT = timedelta(hours=1)
