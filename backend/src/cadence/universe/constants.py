"""The available universes and the constants of their monthly updates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from cadence.assets.category import AssetUniverse, UniverseKey
from cadence.assets.sector import Sector
from cadence.paper_trading.constants import Benchmark


@dataclass(frozen=True)
class MembersPage:
    """A Wikipedia page that names the members of an index with their sectors."""

    url: str


@dataclass(frozen=True)
class MemberFunds:
    """Funds that together hold every member, and a Wikipedia page only for the sectors."""

    funds: tuple[str, ...]
    sectors_url: str


@dataclass(frozen=True)
class Universe:
    """A stock universe with its index, the two public lists of it, and its limits."""

    key: UniverseKey
    name: str
    index: str
    members: MembersPage | MemberFunds
    #: The index fund whose holdings are the second list, with the weights.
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


#: All stock universes in the order they are shown and updated.
UNIVERSES: dict[UniverseKey, Universe] = {
    universe.key: universe
    for universe in (
        Universe(
            key=UniverseKey.SP500,
            name="S&P 500",
            index="S&P 500",
            members=MembersPage("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"),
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
            members=MembersPage("https://en.wikipedia.org/wiki/List_of_S%26P_400_companies"),
            fund="MDY",
            benchmark=Benchmark.SP_MIDCAP_400,
            min_target=55,
            max_target=300,
            min_index_stocks=380,
            max_index_stocks=420,
        ),
        Universe(
            key=UniverseKey.SP_SMALLCAP_600,
            name="S&P SmallCap 600",
            index="S&P SmallCap 600",
            # The index's Wikipedia page lags too far behind to name its members.
            members=MemberFunds(
                funds=("SLYG", "SLYV"),
                sectors_url="https://en.wikipedia.org/wiki/List_of_S%26P_600_companies",
            ),
            fund="SPSM",
            benchmark=Benchmark.SP_SMALLCAP_600,
            min_target=55,
            max_target=300,
            min_index_stocks=580,
            max_index_stocks=620,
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

#: The index's sector for each sector of the market data provider.
INDEX_SECTOR_OF: dict[Sector, str] = {
    Sector.TECHNOLOGY: "Information Technology",
    Sector.FINANCIAL_SERVICES: "Financials",
    Sector.HEALTHCARE: "Health Care",
    Sector.CONSUMER_CYCLICAL: "Consumer Discretionary",
    Sector.CONSUMER_DEFENSIVE: "Consumer Staples",
    Sector.INDUSTRIALS: "Industrials",
    Sector.ENERGY: "Energy",
    Sector.BASIC_MATERIALS: "Materials",
    Sector.REAL_ESTATE: "Real Estate",
    Sector.UTILITIES: "Utilities",
    Sector.COMMUNICATION_SERVICES: "Communication Services",
}

#: Every sector gets at least this many stocks.
MIN_SECTOR_STOCKS = 5

#: Share of the target an update may trim from overfull sectors (rounded up).
TRIM_LIMIT_PERCENT = 5

#: Limits both lists of an index must keep; anything else fails the update.
MAX_LIST_DIFFERENCE = 10
MAX_LIST_AGE = timedelta(days=14)

#: How many members the page with the sectors may lack; each costs one request to the provider.
MAX_STOCKS_WITHOUT_PAGE_SECTOR = 100
#: How many members may have no known sector at all.
MAX_STOCKS_WITHOUT_SECTOR = 10

#: An update still running after this time counts as failed (its process died).
UPDATE_TIMEOUT = timedelta(hours=1)
