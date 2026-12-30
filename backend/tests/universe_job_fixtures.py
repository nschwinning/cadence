"""Runs the scheduled universe job over rules-based portfolios and a balanced universe."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tests.asset_list_fixtures import mark
from tests.backtest_fixtures import add_stock
from tests.fakes import (
    FakeClients,
    FakeFundamentalsProvider,
    ManualExecutor,
    RecordingNotifier,
)
from tests.rules_portfolio_fixtures import (
    CRON,
    STOCKS,
    RulesPortfolios,
    rising,
    rules,  # noqa: F401  (fixture)
)
from tests.test_ai_portfolio_api import _wire
from tests.test_watchlist_job import _add_user
from tests.universe_fixtures import SECTORS, FakeIndex
from tests.watchlist_fixtures import ListedStocks, Listing

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.api.app import app
from cadence.api.routers import universe as universe_router
from cadence.api.routers.recommendations import (
    get_fundamentals_provider,
    get_market_data_provider,
)
from cadence.api.routers.universe import get_index_source
from cadence.assets.category import UniverseKey
from cadence.assets.models import Asset
from cadence.paper_trading.models import PaperTrade
from cadence.platform_settings.service import set_universe_target

JOB_URL = "/api/v1/universe/update-due"

#: 11:15 in New York on the first trading day of March; March 1 is a Sunday.
MONDAY = datetime(2026, 3, 2, 16, 15, tzinfo=UTC)
SUNDAY = MONDAY - timedelta(days=1)
TUESDAY = MONDAY + timedelta(days=1)

#: Five stocks per sector.
TARGET = 55


@dataclass
class UniverseJob:
    """The twelve stocks of ``rules`` are the largest of three sectors of the index.

    Every sector has its five largest stocks in the universe, and the market data provider
    knows every stock of the index. The rules rank S00 first and S11 before all others.
    """

    rules: RulesPortfolios
    clients: FakeClients
    index: FakeIndex
    listings: dict[str, Listing]
    monkeypatch: pytest.MonkeyPatch
    admin_id: uuid.UUID
    owner_messages: RecordingNotifier = field(default_factory=RecordingNotifier)
    admin_messages: RecordingNotifier = field(default_factory=RecordingNotifier)

    def post(self, *, now: datetime = MONDAY) -> Any:
        self.index.as_of = now.date()
        if self.index.midcap is not None:
            self.index.midcap.as_of = now.date()

        class Clock(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
                return now.astimezone(tz)

        with self.monkeypatch.context() as patch:
            patch.setattr(universe_router, "datetime", Clock)
            return self.rules.client.post(JOB_URL, headers=CRON)

    def run(self, *, now: datetime = MONDAY) -> dict[str, Any]:
        response = self.post(now=now)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    def update(self, *, now: datetime = MONDAY) -> dict[str, list[str]]:
        """Run a successful update and return the tickers per kind of change."""
        result = self.run(now=now)["update"]
        assert result["status"] == "succeeded"
        return {
            kind: [stock["ticker"] for stock in result[kind]]
            for kind in ("added", "removed", "moved")
        }

    def set_target(
        self, stocks: int | None = TARGET, *, universe: UniverseKey = UniverseKey.SP500
    ) -> None:
        set_universe_target(self.rules.db, universe, stocks, updated_by=self.admin_id)

    def close_market(self) -> None:
        self.monkeypatch.setattr(self.rules.broker, "is_market_open", lambda: False)

    def open_market(self) -> None:
        self.monkeypatch.setattr(self.rules.broker, "is_market_open", lambda: True)

    def portfolio(self, **options: Any) -> str:
        """A portfolio that holds stocks, among them S00 and S01."""
        session_id = self.rules.build(**options)
        self.rules.rebalance(session_id)
        assert {"S00", "S01"} <= set(self.rules.held(session_id))
        self.owner_messages.sent.clear()
        return session_id

    def asset(self, ticker: str) -> Asset | None:
        return self.rules.db.scalar(select(Asset).where(Asset.ticker == ticker))

    def mark(self, *tickers: str, asset_list: str = "sp500") -> None:
        mark(self.rules.db, *tickers, asset_list=asset_list)

    def forget(self, *tickers: str) -> None:
        """Take stocks out of the universe, so that the update has places to fill."""
        for asset in self.rules.db.scalars(select(Asset).where(Asset.ticker.in_(tickers))):
            self.rules.db.delete(asset)
        self.rules.db.flush()

    def sales(self, session_id: str) -> list[PaperTrade]:
        return list(
            self.rules.db.scalars(
                select(PaperTrade)
                .where(PaperTrade.session_id == uuid.UUID(session_id), PaperTrade.side == "sell")
                .order_by(PaperTrade.ticker)
            )
        )


@pytest.fixture
def job(
    rules: RulesPortfolios,  # noqa: F811
    fake_clients: FakeClients,
    monkeypatch: pytest.MonkeyPatch,
) -> UniverseJob:
    index = FakeIndex()
    largest = [f"{prefix}{number}" for prefix, _ in SECTORS.values() for number in range(1, 6)]
    for old, ticker in zip(largest, STOCKS, strict=False):
        index.replace(old, ticker)
    for ticker in largest[len(STOCKS) :]:
        add_stock(rules.db, ticker)
        rules.bars.closes[ticker] = rising(0.5)
    fake_clients.default_broker = lambda: rules.broker
    _wire(rules.db, ManualExecutor(run_immediately=True), broker=rules.broker, agent=rules.agent)
    listings = {symbol: Listing() for symbol in index.members}
    app.dependency_overrides[get_index_source] = lambda: index
    app.dependency_overrides[get_fundamentals_provider] = lambda: FakeFundamentalsProvider()
    app.dependency_overrides[get_market_data_provider] = lambda: ListedStocks(listings=listings)
    result = UniverseJob(
        rules, fake_clients, index, listings, monkeypatch, _add_user(rules.db, "admin")
    )
    fake_clients.notifiers[LEGACY_OWNER_ID] = result.owner_messages
    fake_clients.notifiers[result.admin_id] = result.admin_messages
    return result
