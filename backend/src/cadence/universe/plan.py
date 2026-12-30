"""What an update would change: pure functions of the index and the tracked stocks."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import floor

from cadence.broker.symbols import symbol_key
from cadence.universe.constants import MIN_SECTOR_STOCKS, TRIM_LIMIT_PERCENT
from cadence.universe.index import BaselineIndex, IndexStock


@dataclass(frozen=True)
class TrackedStock:
    """A stock of the universe or the watchlist.

    ``sellers`` counts the active portfolios that would have to sell it if it left its list.
    """

    asset_id: int
    ticker: str
    name: str
    is_pinned: bool = False
    sellers: int = 0


@dataclass(frozen=True)
class PlannedChange:
    """A tracked stock to remove or move, with the reason."""

    stock: TrackedStock
    reason: str


@dataclass(frozen=True)
class SectorPlan:
    """One sector: its share, its stocks now, and what fills or trims it.

    ``candidates`` are all stocks that can fill the ``missing`` places, largest first.
    """

    sector: str
    share: int
    current: int
    moved: int
    trimmed: int
    candidates: tuple[IndexStock, ...]

    @property
    def missing(self) -> int:
        return max(0, self.share - self.current - self.moved)

    @property
    def expected_additions(self) -> tuple[IndexStock, ...]:
        """The largest candidates, one share class per company."""
        by_company: dict[str, IndexStock] = {}
        for candidate in self.candidates:
            by_company.setdefault(candidate.company_id, candidate)
        return tuple(by_company.values())[: self.missing]

    @property
    def planned(self) -> int:
        return self.current + self.moved - self.trimmed + len(self.expected_additions)

    @property
    def addition_reason(self) -> str:
        return f"{self.sector} has fewer stocks than its share of {self.share}."


@dataclass(frozen=True)
class UniversePlan:
    """The changes of one update."""

    removals: tuple[PlannedChange, ...]
    moves: tuple[PlannedChange, ...]
    sectors: tuple[SectorPlan, ...]


def sector_shares(target: int, stocks_per_sector: Mapping[str, int]) -> dict[str, int]:
    """Split the target in proportion to the sectors' stocks, with a minimum per sector."""
    shares: dict[str, int] = {}
    open_sectors = dict(stocks_per_sector)
    while True:
        rest = target - sum(shares.values())
        total = sum(open_sectors.values())
        exact = {
            sector: Fraction(rest * count, total) for sector, count in open_sectors.items()
        }
        small = [sector for sector, share in exact.items() if share < MIN_SECTOR_STOCKS]
        if not small:
            break
        for sector in small:
            shares[sector] = MIN_SECTOR_STOCKS
            del open_sectors[sector]
    rounded = {sector: floor(share) for sector, share in exact.items()}
    by_remainder = sorted(exact, key=lambda sector: (rounded[sector] - exact[sector], sector))
    for sector in by_remainder[: rest - sum(rounded.values())]:
        rounded[sector] += 1
    return shares | rounded


def plan_update(
    index: BaselineIndex,
    target: int,
    *,
    universe: Sequence[TrackedStock],
    watchlist: Sequence[TrackedStock],
    tracked_tickers: Collection[str],
) -> UniversePlan:
    """Plan an update.

    ``universe`` and ``watchlist`` leave out stocks being removed; ``tracked_tickers`` names
    every stock that cannot be added.
    """
    outside = [
        PlannedChange(stock, f"It is not in the {index.name}.")
        for stock in universe
        if symbol_key(stock.ticker) not in index.keys and not stock.is_pinned
    ]
    moves = [
        PlannedChange(stock, f"It is in the {index.name}.")
        for stock in watchlist
        if _weight(index, stock) is not None
    ]
    shares = _shares(index, target)
    current = _count_by_sector(index, universe)
    moved = _count_by_sector(index, [move.stock for move in moves])
    excess = {
        sector: max(0, current[sector] + moved[sector] - share)
        for sector, share in shares.items()
    }
    trimmed = _trim(index, target, shares, excess, universe)
    trimmed_by_sector = _count_by_sector(index, [change.stock for change in trimmed])
    tracked = {symbol_key(ticker) for ticker in tracked_tickers}
    companies = {
        index_stock.company_id
        for stock in [*universe, *(move.stock for move in moves)]
        if (index_stock := index.stocks.get(symbol_key(stock.ticker))) is not None
    }
    candidates = sorted(
        (
            stock
            for key, stock in index.stocks.items()
            if stock.weight is not None
            and key not in tracked
            and stock.company_id not in companies
        ),
        key=lambda stock: (-(stock.weight or 0), stock.symbol),
    )
    return UniversePlan(
        removals=(*outside, *trimmed),
        moves=tuple(moves),
        sectors=tuple(
            SectorPlan(
                sector=sector,
                share=shares[sector],
                current=current[sector],
                moved=moved[sector],
                trimmed=trimmed_by_sector[sector],
                candidates=tuple(stock for stock in candidates if stock.sector == sector),
            )
            for sector in sorted(shares, key=lambda sector: (-shares[sector], sector))
        ),
    )


def _shares(index: BaselineIndex, target: int) -> dict[str, int]:
    """The sectors' shares; none is larger than the sector's number of companies."""
    companies: dict[str, set[str]] = {}
    for stock in index.stocks.values():
        companies.setdefault(stock.sector, set()).add(stock.company_id)
    shares = sector_shares(target, Counter(stock.sector for stock in index.stocks.values()))
    return {sector: min(share, len(companies[sector])) for sector, share in shares.items()}


def _trim(
    index: BaselineIndex,
    target: int,
    shares: Mapping[str, int],
    excess: dict[str, int],
    universe: Sequence[TrackedStock],
) -> list[PlannedChange]:
    """Choose the stocks to trim: those nobody would have to sell first, then the smallest."""
    limit = (target * TRIM_LIMIT_PERCENT + 99) // 100
    # A stock without a weight is missing in one of the lists and stays.
    trimmable = [
        (stock.sellers > 0, weight, stock)
        for stock in universe
        if not stock.is_pinned and (weight := _weight(index, stock)) is not None
    ]
    trimmed: list[PlannedChange] = []
    for _, _, stock in sorted(trimmable, key=lambda item: (item[0], item[1], item[2].ticker)):
        if len(trimmed) == limit:
            break
        sector = index.stocks[symbol_key(stock.ticker)].sector
        if excess[sector] > 0:
            excess[sector] -= 1
            trimmed.append(
                PlannedChange(stock, f"{sector} has more stocks than its share of {shares[sector]}.")
            )
    return trimmed


def _weight(index: BaselineIndex, stock: TrackedStock) -> float | None:
    index_stock = index.stocks.get(symbol_key(stock.ticker))
    return index_stock.weight if index_stock else None


def _count_by_sector(index: BaselineIndex, stocks: Sequence[TrackedStock]) -> Counter[str]:
    return Counter(
        index_stock.sector
        for stock in stocks
        if (index_stock := index.stocks.get(symbol_key(stock.ticker))) is not None
    )
