"""The available universes and the constants of their monthly updates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from cadence.assets.category import AssetUniverse, UniverseKey
from cadence.paper_trading.constants import Benchmark


@dataclass(frozen=True)
class Universe:
    """A stock universe with its index, the two public lists of it, and its limits."""

    key: UniverseKey
    name: str
    index: str
    members_url: str
    weights_url: str
    #: The index fund behind the second list, also the comparison in backtests.
    fund: str
    benchmark: Benchmark
    #: Allowed target number of stocks.
    min_target: int
    max_target: int
    #: How many stocks a believable list of the index has.
    min_index_stocks: int
    max_index_stocks: int

    def allows_target(self, stocks: int) -> bool:
        return self.min_target <= stocks <= self.max_target

    @property
    def target_range_text(self) -> str:
        return (
            f"The target of the {self.name} universe must be between {self.min_target} "
            f"and {self.max_target} stocks."
        )


_FUND_FILES = "https://www.ssga.com/library-content/products/fund-data/etfs/us"

#: All stock universes in the order they are shown and updated.
UNIVERSES: dict[UniverseKey, Universe] = {
    universe.key: universe
    for universe in (
        Universe(
            key=UniverseKey.SP500,
            name="S&P 500",
            index="S&P 500",
            members_url="https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
            weights_url=f"{_FUND_FILES}/holdings-daily-us-en-spy.xlsx",
            fund="SPY",
            benchmark=Benchmark.SP500,
            min_target=55,
            max_target=400,
            min_index_stocks=480,
            max_index_stocks=520,
        ),
        Universe(
            key=UniverseKey.SP_MIDCAP_400,
            name="S&P MidCap 400",
            index="S&P MidCap 400",
            members_url="https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
            weights_url=f"{_FUND_FILES}/holdings-daily-us-en-mdy.xlsx",
            fund="MDY",
            benchmark=Benchmark.SP_MIDCAP_400,
            min_target=55,
            max_target=300,
            min_index_stocks=380,
            max_index_stocks=420,
        ),
    )
}

CRYPTO_UNIVERSE_NAME = "Crypto"


def universe_name(universe: AssetUniverse) -> str:
    """The name users see for any universe."""
    if universe is AssetUniverse.CRYPTO:
        return CRYPTO_UNIVERSE_NAME
    return UNIVERSES[UniverseKey(universe.value)].name


#: The sectors of the indexes as their lists name them.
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

#: Every sector gets at least this many stocks.
MIN_SECTOR_STOCKS = 5

#: Share of the target an update may trim from overfull sectors (rounded up).
TRIM_LIMIT_PERCENT = 5

#: Limits both lists of an index must keep; anything else fails the update.
MAX_LIST_DIFFERENCE = 10
MAX_LIST_AGE = timedelta(days=14)

#: An update still running after this time counts as failed (its process died).
UPDATE_TIMEOUT = timedelta(hours=1)
