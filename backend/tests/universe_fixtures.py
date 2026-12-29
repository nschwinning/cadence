"""A made-up index with the real sector sizes for the tests of the monthly universe update."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from cadence.universe.index import FundWeights, IndexLists, Member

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

INDEX_DATE = date(2026, 3, 2)


@dataclass
class FakeIndex:
    """Both index lists. ``IND1`` is the largest industrial stock, ``IND83`` the smallest."""

    members: dict[str, Member] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)
    as_of: date = INDEX_DATE
    error: Exception | None = None
    loads: int = 0

    def __post_init__(self) -> None:
        for sector, (prefix, count) in SECTORS.items():
            for number in range(1, count + 1):
                self.put(f"{prefix}{number}", sector, 1 / number, f"company-{prefix}{number}")

    def load(self) -> IndexLists:
        self.loads += 1
        if self.error is not None:
            raise self.error
        return IndexLists(list(self.members.values()), FundWeights(self.as_of, dict(self.weights)))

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

    def put(self, symbol: str, sector: str, weight: float, company_id: str) -> None:
        self.members[symbol] = Member(symbol, f"{symbol} Corp.", sector, company_id)
        self.weights[symbol] = weight
