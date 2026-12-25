"""A small stock universe with chosen prices and a client that builds and rebalances
rules-based portfolios over it."""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.backtest_fixtures import add_stock
from tests.fakes import FakeAIPortfolioAgent, ManualExecutor
from tests.test_ai_portfolio_api import _StopScanBroker, _wire

from cadence.ai_portfolio.flows import rebalance, rules_rebalance
from cadence.assets.models import Asset
from cadence.backtests.calendar import market_time, trading_days
from cadence.backtests.constants import BacktestBarSize
from cadence.config import settings
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.models import PaperTradingSession
from cadence.strategy_bots.constants import MarketDataFeed
from cadence.strategy_bots.strategy import Bar

#: Monday, the first trading day of March; the last closes are those of Friday.
RUN_DATE, DECISION_DAY = date(2026, 3, 2), date(2026, 2, 27)
DAYS = trading_days(date(2024, 10, 1), date(2026, 3, 31))
STOCKS = [f"S{number:02}" for number in range(12)]

BUILD_URL = "/api/v1/portfolios/rules"
CRON = {"X-Cron-Token": "secret"}


def rising(growth: float) -> dict[date, float]:
    """An accelerating price, so that every indicator condition is met."""
    return {day: 100.0 + growth * index**2 / 1000 for index, day in enumerate(DAYS)}


def broken(growth: float) -> dict[date, float]:
    """Like :func:`rising`, but the price halves in the latest month, which the rank ignores."""
    return {
        day: price if day < date(2026, 2, 12) else 50.0 for day, price in rising(growth).items()
    }


def default_closes() -> dict[str, dict[date, float]]:
    """S00 ranks first and S11 last; all pass both indicator checks."""
    return {ticker: rising(12 - index) for index, ticker in enumerate(STOCKS)}


@dataclass
class FakeBars:
    """Daily bars from the given closes; ``error`` makes every download fail."""

    closes: dict[str, dict[date, float]]
    error: Exception | None = None
    #: Feed, first and last day of every request.
    requests: list[tuple[MarketDataFeed, date, date]] = field(default_factory=list)

    def fetch(
        self,
        symbols: Sequence[str],
        bar_size: BacktestBarSize,
        feed: MarketDataFeed,
        start: date,
        end: date,
    ) -> Iterator[tuple[str, Bar]]:
        assert bar_size is BacktestBarSize.ONE_DAY
        self.requests.append((feed, start, end))
        if self.error is not None:
            raise self.error
        for symbol in symbols:
            for day, close in self.closes.get(symbol, {}).items():
                if start <= day <= end:
                    yield symbol, Bar(market_time(day, time(0)), close, close, close, close, 1e6)


@dataclass
class RulesPortfolios:
    client: TestClient
    db: Session
    bars: FakeBars
    broker: _StopScanBroker
    agent: FakeAIPortfolioAgent

    def build(self, **options: Any) -> str:
        """Build a portfolio and return the id of its session."""
        response = self.client.post(BUILD_URL, json=options)
        assert response.status_code == 202, response.text
        url = f"/api/v1/ai-portfolio/build/status/{response.json()['event_id']}"
        event = self.client.get(url).json()
        assert event["status"] == "succeeded", event
        return str(event["session_id"])

    def rebalance(self, session_id: str) -> dict[str, Any]:
        """Rebalance now and return the run detail."""
        response = self.client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/rebalance")
        assert response.status_code == 200, response.text
        return self.run(response.json()["event_id"])

    def run(self, event_id: str) -> dict[str, Any]:
        detail: dict[str, Any] = self.client.get(f"/api/v1/ai-portfolio/runs/{event_id}").json()
        return detail

    def cron(self, name: str) -> dict[str, Any]:
        response = self.client.post(f"/api/v1/{name}", headers=CRON)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    def row(self, session_id: str) -> PaperTradingSession:
        return paper_service.get_session(self.db, uuid.UUID(session_id))

    def held(self, session_id: str) -> dict[str, float]:
        positions = paper_service.list_open_positions(self.db, uuid.UUID(session_id))
        return {position.ticker: position.quantity for position in positions}


def stocks_by_ticker(run: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """The stocks a run recorded."""
    return {stock["ticker"]: stock for stock in run["event"]["result_payload"]["stocks"]}


@pytest.fixture
def rules(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> RulesPortfolios:
    for ticker in STOCKS:
        add_stock(db_session, ticker)
    for asset in db_session.scalars(select(Asset)):
        asset.fractionable = True
    db_session.flush()

    bars = FakeBars(default_closes())
    broker = _StopScanBroker()
    agent = FakeAIPortfolioAgent()
    _wire(db_session, ManualExecutor(run_immediately=True), broker=broker, agent=agent)
    monkeypatch.setattr(settings, "RULES_PORTFOLIOS_ENABLED", True)
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    monkeypatch.setattr(rules_rebalance, "_bar_source", lambda session, owner: bars)
    monkeypatch.setattr(rebalance, "_run_date", lambda: RUN_DATE)
    return RulesPortfolios(client, db_session, bars, broker, agent)
