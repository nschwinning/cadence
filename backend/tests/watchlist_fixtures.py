"""Market data per ticker for the tests of the weekly watchlist update."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from tests.fakes import FakeMarketDataProvider

from cadence.assets.errors import UnknownTickerError
from cadence.assets.market_data import AssetInfo, HistoryBar


@dataclass(frozen=True)
class Listing:
    """What the market data provider knows about a stock; passes every criterion by default."""

    price: float | None = 50.0
    daily_volume: float = 1_000_000.0
    market_cap: float | None = 5e9
    years: float = 10.0
    quote_type: str = "EQUITY"
    sector_key: str | None = None


@dataclass
class ListedStocks(FakeMarketDataProvider):
    """Knows the given listings; any other ticker is unknown."""

    listings: dict[str, Listing] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__init__()

    def _listing(self, ticker: str) -> Listing:
        if ticker not in self.listings:
            raise UnknownTickerError(f"no data for {ticker}")
        return self.listings[ticker]

    def fetch_info(self, ticker: str) -> AssetInfo:
        listing = self._listing(ticker)
        return AssetInfo(
            company_name=f"{ticker} Inc.",
            exchange="NMS",
            currency="USD",
            price=listing.price,
            market_cap=listing.market_cap,
            quote_type=listing.quote_type,
            sector_key=listing.sector_key,
        )

    def fetch_history(self, ticker: str) -> list[HistoryBar]:
        listing = self._listing(ticker)
        today = datetime.now(UTC).date()
        first = today - timedelta(days=round(listing.years * 365.25))
        return [
            HistoryBar(date=day, close=listing.price or 50.0, volume=listing.daily_volume)
            for day in (first, today)
        ]
