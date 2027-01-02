"""A made-up index with the real sector sizes for the tests of the monthly universe update."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from cadence.assets.category import UniverseKey
from cadence.universe.constants import Universe
from cadence.universe.index import IndexLists, Member

#: Number of stocks per sector in the S&P 500 on 2026-12-28, with the prefix of the fake symbols.
SECTORS = {
    "Industrials": ("IND", 83),
    "Financials": ("FIN", 77),
    "Information Technology": ("TEC", 76),
    "Health Care": ("HEA", 60),
    "Consumer Discretionary": ("DIS", 48),
    "Consumer Staples": ("STA", 33),
    "Utilities": ("UTI", 30),
    "Real Estate": ("REA", 29),
    "Materials": ("MAT", 23),
    "Communication Services": ("COM", 22),
    "Energy": ("ENE", 22),
}

#: The same for the S&P MidCap 400 on 2026-12-29.
MIDCAP_SECTORS = {
    "Industrials": ("MIND", 88),
    "Financials": ("MFIN", 66),
    "Consumer Discretionary": ("MDIS", 56),
    "Information Technology": ("MTEC", 48),
    "Health Care": ("MHEA", 36),
    "Real Estate": ("MREA", 29),
    "Materials": ("MMAT", 27),
    "Energy": ("MENE", 17),
    "Consumer Staples": ("MSTA", 14),
    "Utilities": ("MUTI", 14),
    "Communication Services": ("MCOM", 5),
}

#: The same for the S&P SmallCap 600 on 2026-12-30.
SMALLCAP_SECTORS = {
    "Financials": ("SFIN", 116),
    "Industrials": ("SIND", 100),
    "Consumer Discretionary": ("SDIS", 88),
    "Information Technology": ("STEC", 70),
    "Health Care": ("SHEA", 64),
    "Real Estate": ("SREA", 43),
    "Energy": ("SENE", 33),
    "Consumer Staples": ("SSTA", 29),
    "Materials": ("SMAT", 28),
    "Communication Services": ("SCOM", 19),
    "Utilities": ("SUTI", 14),
}

INDEX_DATE = date(2026, 3, 2)


@dataclass
class FakeIndex:
    """Both index lists. ``IND1`` is the largest industrial stock, ``IND83`` the smallest.

    ``others`` answer for their universes; every other universe gets these lists.
    """

    sectors: dict[str, tuple[str, int]] = field(default_factory=lambda: SECTORS)
    others: dict[UniverseKey, FakeIndex] = field(default_factory=dict)
    members: dict[str, Member] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)
    as_of: date = INDEX_DATE
    error: Exception | None = None
    loads: int = 0

    def __post_init__(self) -> None:
        for sector, (prefix, count) in self.sectors.items():
            for number in range(1, count + 1):
                self.put(f"{prefix}{number}", sector, 1 / number, f"company-{prefix}{number}")

    def load(self, universe: Universe) -> IndexLists:
        if universe.key in self.others:
            return self.others[universe.key].load(universe)
        self.loads += 1
        if self.error is not None:
            raise self.error
        fund = f"{universe.fund} fund"
        return IndexLists(
            members_name="Wikipedia",
            members=list(self.members.values()),
            weights_name=fund,
            weights=dict(self.weights),
            dates={fund: self.as_of},
        )

    def replace(
        self, old: str, new: str, *, weight: float | None = None, company_id: str | None = None
    ) -> None:
        """Put ``new`` in the place of ``old``, by default with the same weight."""
        sector = self.members[old].sector
        old_weight = self.weights[old]
        self.drop(old)
        self.put(new, sector, weight or old_weight, company_id or f"company-{new}")

    def drop(self, symbol: str) -> None:
        del self.members[symbol]
        del self.weights[symbol]

    def put(self, symbol: str, sector: str | None, weight: float, company_id: str) -> None:
        self.members[symbol] = Member(symbol, f"{symbol} Corp.", sector, company_id)
        self.weights[symbol] = weight
