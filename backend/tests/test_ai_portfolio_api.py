"""Router tests for /api/v1/ai-portfolio using fakes via dependency override.

Builds now allocate over the whole asset universe (no ticker list in the
request), so each build test seeds a universe first and overrides the
market-data provider dependency with an in-memory fake (no network).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.fakes import FakeAIPortfolioAgent, FakeMarketDataProvider, ManualExecutor

from cadence.ai_portfolio import snapshots
from cadence.ai_portfolio.agent import (
    AIPortfolioBuildResult,
    AIPortfolioStock,
    AIRebalanceResult,
    PositionSide,
)
from cadence.ai_portfolio.background import AIPortfolioJobRunner
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.api.app import app
from cadence.api.keys import get_broker
from cadence.api.routers.ai_portfolio import (
    get_ai_job_runner,
    get_ai_portfolio_agent,
)
from cadence.api.routers.assets import get_market_data_provider
from cadence.assets import service as assets_service
from cadence.assets.market_data import AssetInfo, HistoryBar
from cadence.broker.models import AssetClass, Order, OrderSide, OrderStatus, Quote
from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import Benchmark
from cadence.paper_trading.models import PaperTradingSession
from cadence.portfolios import service as portfolios_service
from cadence.portfolios.models import Portfolio
from cadence.savings_plans import service as savings_service
from cadence.savings_plans.schedule import today_et


class _ReconcileBroker:
    """Broker double returning pre-seeded orders keyed by order id."""

    def __init__(self, orders: dict[str, Order | None]) -> None:
        self._orders = orders

    def get_order(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)


class _StopScanBroker(StubBroker):
    """StubBroker whose batched scan quotes are overridable (for the scan endpoint)."""

    def __init__(self, initial_cash: float = 1_000_000.0) -> None:
        super().__init__(initial_cash=initial_cash)
        self._overrides: dict[str, float | None] = {}

    def set_overrides(self, overrides: dict[str, float | None]) -> None:
        self._overrides = overrides

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        result: dict[str, Quote] = {}
        for symbol in symbols:
            if symbol in self._overrides:
                price = self._overrides[symbol]
                result[symbol] = Quote(
                    symbol=symbol, bid=price, ask=price, last=price, volume=1_000
                )
            else:
                result[symbol] = self.get_quote(symbol)
        return result


def _provider() -> FakeMarketDataProvider:
    return FakeMarketDataProvider(
        info=AssetInfo(
            company_name="Co",
            exchange="XETRA",
            currency="USD",
            price=50.0,
            market_cap=5_000_000_000.0,
            quote_type="EQUITY",
            sector_key="technology",
            country="Germany",
        ),
        history=[
            HistoryBar(date=date(2005, 1, 1), close=50.0, volume=1_000_000.0),
            HistoryBar(date=date(2024, 1, 1), close=50.0, volume=1_000_000.0),
        ],
    )


def _seed_universe(db_session: Session, provider: FakeMarketDataProvider) -> None:
    for ticker in ("AAPL", "MSFT"):
        assets_service.add_asset(db_session, ticker, provider, StubBroker())


def _build_result() -> AIPortfolioBuildResult:
    return AIPortfolioBuildResult(
        portfolio_name="AI Growth",
        stocks=[
            AIPortfolioStock(
                ticker="AAPL",
                company_name="Apple",
                side=PositionSide.LONG,
                allocation_pct=0.5,
                investment_thesis="strong",
                confidence=0.8,
            ),
            AIPortfolioStock(
                ticker="MSFT",
                company_name="Microsoft",
                side=PositionSide.LONG,
                allocation_pct=0.5,
                investment_thesis="cloud",
                confidence=0.9,
            ),
        ],
        overall_thesis="tech",
        risk_assessment="risk",
    )


def _rebalance_result() -> AIRebalanceResult:
    return AIRebalanceResult(
        evaluation_summary="steady",
        target_allocations=[],
        portfolio_health="healthy",
    )


def _wire(
    db_session: Session,
    executor: ManualExecutor,
    *,
    broker: StubBroker | None = None,
    agent: FakeAIPortfolioAgent | None = None,
    provider: FakeMarketDataProvider | None = None,
) -> tuple[AIPortfolioJobRunner, StubBroker]:
    @contextmanager
    def factory() -> Iterator[Session]:
        yield db_session

    shared_broker = broker or StubBroker()
    fake_agent = agent or FakeAIPortfolioAgent(
        build_result=_build_result(), rebalance_result=_rebalance_result()
    )
    fake_provider = provider or _provider()
    runner = AIPortfolioJobRunner(session_factory=factory, executor=executor)
    app.dependency_overrides[get_ai_portfolio_agent] = lambda: fake_agent
    app.dependency_overrides[get_broker] = lambda: shared_broker
    app.dependency_overrides[get_market_data_provider] = lambda: fake_provider
    app.dependency_overrides[get_ai_job_runner] = lambda: runner
    return runner, shared_broker


def test_build_returns_202_and_status_poll(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 100000},
    )
    assert resp.status_code == 202
    event_id = resp.json()["event_id"]
    assert resp.json()["status"] == "queued"

    # Drive the deferred job, then poll for the terminal status.
    executor.run_pending()
    polled = client.get(f"/api/v1/ai-portfolio/build/status/{event_id}")
    assert polled.status_code == 200
    body = polled.json()
    assert body["status"] == "succeeded"
    assert body["session_id"] is not None
    assert body["portfolio_id"] is not None


def test_build_request_with_a_risk_profile_is_accepted_without_it(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    response = client.post("/api/v1/ai-portfolio/build", json={"risk_profile": "aggressive"})
    assert response.status_code == 202
    executor.run_pending()

    status = client.get(f"/api/v1/ai-portfolio/build/status/{response.json()['event_id']}")
    portfolio = client.get(f"/api/v1/portfolios/{status.json()['portfolio_id']}")
    sessions = client.get("/api/v1/paper-trading/sessions")
    assert [item.status_code for item in (status, portfolio, sessions)] == [200] * 3
    assert status.json()["session_id"] in sessions.text
    for item in (status, portfolio, sessions):
        assert "risk_profile" not in item.text
        assert "aggressive" not in item.text.lower()


def test_build_rejects_empty_universe(client: TestClient, db_session: Session) -> None:
    # No assets seeded -> the universe is empty -> the build is rejected (422).
    _wire(db_session, ManualExecutor())
    resp = client.post("/api/v1/ai-portfolio/build", json={"allocated_capital": 100000})
    assert resp.status_code == 422


def test_build_accepts_valid_asset_types(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 10000, "asset_types": "stocks"},
    )
    assert resp.status_code == 202


def test_build_persists_requested_asset_scope(
    client: TestClient, db_session: Session
) -> None:
    # Regression: the router must thread payload.asset_types into AIBuildParams so
    # a "stocks only" request is actually scoped to stocks (previously it dropped
    # the field and every build defaulted to "both", buying crypto).
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 10000, "asset_types": "stocks"},
    )
    assert resp.status_code == 202

    executor.run_pending()
    event_id = resp.json()["event_id"]
    status_body = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()
    session_id = status_body["session_id"]
    assert session_id is not None

    session = paper_service.get_session(db_session, uuid.UUID(session_id))
    assert session.session_metadata is not None
    assert session.session_metadata["asset_types"] == "stocks"


def test_build_rejects_invalid_asset_types(
    client: TestClient, db_session: Session
) -> None:
    # An unknown asset scope fails request validation (422) before any build runs.
    _seed_universe(db_session, _provider())
    _wire(db_session, ManualExecutor())

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 10000, "asset_types": "commodities"},
    )
    assert resp.status_code == 422


def test_build_request_defaults_stop_loss_threshold_when_enabled() -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(allocated_capital=100_000, stop_loss_enabled=True)
    assert req.stop_loss_pct == settings.STOP_LOSS_DEFAULT_PCT


def test_build_request_clears_stop_loss_threshold_when_disabled() -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(
        allocated_capital=100_000, stop_loss_enabled=False, stop_loss_pct=0.3
    )
    assert req.stop_loss_pct is None


def test_build_request_rejects_out_of_range_stop_loss_threshold() -> None:
    from pydantic import ValidationError

    from cadence.api.schemas import AIPortfolioBuildRequest

    with pytest.raises(ValidationError):
        AIPortfolioBuildRequest(
            allocated_capital=100_000, stop_loss_enabled=True, stop_loss_pct=1.5
        )


def test_build_request_defaults_learning_feedback_window_when_enabled() -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(
        allocated_capital=100_000, learning_feedback_enabled=True
    )
    assert req.learning_feedback_window == settings.LEARNING_FEEDBACK_DEFAULT_WINDOW


def test_build_request_keeps_explicit_learning_feedback_window() -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(
        allocated_capital=100_000,
        learning_feedback_enabled=True,
        learning_feedback_window=9,
    )
    assert req.learning_feedback_window == 9


def test_build_request_clears_learning_feedback_window_when_disabled() -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(
        allocated_capital=100_000,
        learning_feedback_enabled=False,
        learning_feedback_window=9,
    )
    assert req.learning_feedback_window is None


def test_build_request_rejects_out_of_range_learning_feedback_window() -> None:
    from pydantic import ValidationError

    from cadence.api.schemas import AIPortfolioBuildRequest

    with pytest.raises(ValidationError):
        AIPortfolioBuildRequest(
            allocated_capital=100_000,
            learning_feedback_enabled=True,
            learning_feedback_window=0,
        )


def test_build_request_defaults_guardrail_params_when_enabled() -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(
        allocated_capital=100_000, risk_guardrails_enabled=True
    )
    assert req.max_allocation_pct == settings.GUARDRAIL_DEFAULT_MAX_ASSET_PCT
    assert req.max_asset_class_pct == settings.GUARDRAIL_DEFAULT_MAX_ASSET_CLASS_PCT
    assert req.min_positions == settings.GUARDRAIL_DEFAULT_MIN_POSITIONS
    assert req.max_invested_pct == settings.GUARDRAIL_DEFAULT_MAX_INVESTED_PCT


def test_build_request_keeps_explicit_guardrail_params() -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(
        allocated_capital=100_000,
        risk_guardrails_enabled=True,
        max_allocation_pct=0.2,
        max_asset_class_pct=0.5,
        min_positions=8,
        max_invested_pct=0.8,
    )
    assert req.max_allocation_pct == 0.2
    assert req.max_asset_class_pct == 0.5
    assert req.min_positions == 8
    assert req.max_invested_pct == 0.8


def test_build_request_clears_guardrail_params_when_disabled() -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(
        allocated_capital=100_000,
        risk_guardrails_enabled=False,
        max_allocation_pct=0.2,
        max_asset_class_pct=0.5,
        min_positions=8,
        max_invested_pct=0.8,
    )
    assert req.max_allocation_pct is None
    assert req.max_asset_class_pct is None
    assert req.min_positions is None
    assert req.max_invested_pct is None


def test_build_request_rejects_out_of_range_guardrail_params() -> None:
    from pydantic import ValidationError

    from cadence.api.schemas import AIPortfolioBuildRequest

    with pytest.raises(ValidationError):
        AIPortfolioBuildRequest(
            allocated_capital=100_000,
            risk_guardrails_enabled=True,
            max_allocation_pct=1.5,
        )
    with pytest.raises(ValidationError):
        AIPortfolioBuildRequest(
            allocated_capital=100_000,
            risk_guardrails_enabled=True,
            min_positions=0,
        )


def test_build_persists_guardrail_opt_in_via_api(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 100000,
            "risk_guardrails_enabled": True,
            "max_allocation_pct": 0.3,
            "max_asset_class_pct": 0.5,
            "min_positions": 4,
            "max_invested_pct": 0.85,
        },
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    session = paper_service.get_session(db_session, uuid.UUID(session_id))
    assert session.risk_guardrails_enabled is True
    assert session.max_allocation_pct == 0.3
    assert session.max_asset_class_pct == 0.5
    assert session.min_positions == 4
    assert session.max_invested_pct == 0.85


@pytest.mark.parametrize("asset_types", ["stocks", "crypto"])
def test_build_request_single_class_scope_has_no_class_cap(asset_types: str) -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(
        allocated_capital=100_000,
        risk_guardrails_enabled=True,
        asset_types=asset_types,
        max_asset_class_pct=0.5,
    )
    assert req.max_asset_class_pct is None
    assert req.max_allocation_pct == settings.GUARDRAIL_DEFAULT_MAX_ASSET_PCT


def test_build_request_both_scope_gets_default_class_cap() -> None:
    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(
        allocated_capital=100_000, risk_guardrails_enabled=True, asset_types="both"
    )
    assert req.max_asset_class_pct == settings.GUARDRAIL_DEFAULT_MAX_ASSET_CLASS_PCT


def test_stocks_only_build_persists_no_class_cap_via_api(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 100000,
            "asset_types": "stocks",
            "risk_guardrails_enabled": True,
            "max_asset_class_pct": 0.5,
        },
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    session = paper_service.get_session(db_session, uuid.UUID(session_id))
    assert session.risk_guardrails_enabled is True
    assert session.max_asset_class_pct is None
    assert session.max_invested_pct == settings.GUARDRAIL_DEFAULT_MAX_INVESTED_PCT


def test_build_rejects_out_of_catalog_model(
    client: TestClient, db_session: Session
) -> None:
    # An unknown model id fails request validation (422) before any build runs.
    _seed_universe(db_session, _provider())
    _wire(db_session, ManualExecutor())

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 10000, "model": "gpt-9-imaginary"},
    )
    assert resp.status_code == 422


def test_build_rejects_retired_model(client: TestClient, db_session: Session) -> None:
    _seed_universe(db_session, _provider())
    _wire(db_session, ManualExecutor())

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 10000, "model": "gpt-5-mini"},
    )
    assert resp.status_code == 422


def test_build_persists_chosen_model_and_runs_on_it(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    agent = FakeAIPortfolioAgent(
        build_result=_build_result(), rebalance_result=_rebalance_result()
    )
    _wire(db_session, executor, agent=agent)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 100000, "model": "gpt-5.6-luna"},
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    # The chosen model is frozen on the session...
    session = paper_service.get_session(db_session, uuid.UUID(session_id))
    assert session.model == "gpt-5.6-luna"
    # ...and the opening allocation (the first rebalance) runs on it.
    _opening_rebalance(client, executor, session_id)
    assert agent.rebalance_calls
    assert agent.rebalance_calls[0]["model"] == "gpt-5.6-luna"


def test_build_defaults_model_to_configured_default(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 100000},
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    session = paper_service.get_session(db_session, uuid.UUID(session_id))
    # Omitting the model freezes the configured default (gpt-6-luna).
    assert session.model == settings.AI_PORTFOLIO_MODEL == "gpt-6-luna"


def test_run_records_the_model_that_produced_it(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    # Build on a chosen model; the opening allocation records it on the run event.
    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 100000, "model": "gpt-5.6-luna"},
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]
    _opening_rebalance(client, executor, session_id)

    runs = client.get("/api/v1/ai-portfolio/runs").json()
    by_type = {item["event_type"]: item for item in runs["items"]}
    # The initial-rebalance run (which reached the agent) carries the model.
    rebalance_run = by_type["rebalance"]
    assert rebalance_run["model"] == "gpt-5.6-luna"

    # And the run detail surfaces it too.
    detail = client.get(
        f"/api/v1/ai-portfolio/runs/{rebalance_run['id']}"
    ).json()
    assert detail["event"]["model"] == "gpt-5.6-luna"


def test_build_persists_stop_loss_opt_in_via_api(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 100000,
            "stop_loss_enabled": True,
            "stop_loss_pct": 0.1,
        },
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    session = paper_service.get_session(db_session, uuid.UUID(session_id))
    assert session.stop_loss_enabled is True
    assert session.stop_loss_pct == 0.1


def test_build_persists_learning_feedback_opt_in_via_api(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 100000,
            "learning_feedback_enabled": True,
            "learning_feedback_window": 6,
        },
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    session = paper_service.get_session(db_session, uuid.UUID(session_id))
    assert session.learning_feedback_enabled is True
    assert session.learning_feedback_window == 6

    # The session read schema exposes both fields over the API.
    items = client.get("/api/v1/paper-trading/sessions").json()["items"]
    row = next(s for s in items if s["id"] == session_id)
    assert row["learning_feedback_enabled"] is True
    assert row["learning_feedback_window"] == 6


def test_build_persists_price_ml_opt_in_via_api(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 100000, "use_price_ml": True},
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    session = paper_service.get_session(db_session, uuid.UUID(session_id))
    assert session.use_price_ml is True

    # The flag is exposed on the session read over the API.
    items = client.get("/api/v1/paper-trading/sessions").json()["items"]
    row = next(s for s in items if s["id"] == session_id)
    assert row["use_price_ml"] is True


def test_build_defaults_price_ml_opt_out_via_api(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build", json={"allocated_capital": 100000}
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    # Omitting the flag defaults it off (opt-in), surfaced on the read.
    items = client.get("/api/v1/paper-trading/sessions").json()["items"]
    row = next(s for s in items if s["id"] == session_id)
    assert row["use_price_ml"] is False


def test_build_persists_news_sentiment_opt_in_via_api(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 100000, "use_news_sentiment": True},
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    session = paper_service.get_session(db_session, uuid.UUID(session_id))
    assert session.use_news_sentiment is True

    # The flag is exposed on the session read over the API.
    items = client.get("/api/v1/paper-trading/sessions").json()["items"]
    row = next(s for s in items if s["id"] == session_id)
    assert row["use_news_sentiment"] is True


def test_build_defaults_news_sentiment_opt_out_via_api(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build", json={"allocated_capital": 100000}
    )
    assert resp.status_code == 202
    executor.run_pending()
    event_id = resp.json()["event_id"]
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    # Omitting the flag defaults it off (opt-in), surfaced on the read.
    items = client.get("/api/v1/paper-trading/sessions").json()["items"]
    row = next(s for s in items if s["id"] == session_id)
    assert row["use_news_sentiment"] is False


def test_build_status_unknown_event_404(
    client: TestClient, db_session: Session
) -> None:
    _wire(db_session, ManualExecutor())
    resp = client.get(
        "/api/v1/ai-portfolio/build/status/00000000-0000-0000-0000-000000000000"
    )
    assert resp.status_code == 404


def _build_session(client: TestClient, executor: ManualExecutor) -> str:
    """Build a session synchronously and return its id.

    Under the deferred-allocation flow a build creates an enrolled, empty
    (100% cash) session and places no trades. Use
    :func:`_build_and_allocate_session` when the test needs open positions.
    """
    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 100000,
        },
    )
    event_id = resp.json()["event_id"]
    executor.run_pending()
    status = client.get(f"/api/v1/ai-portfolio/build/status/{event_id}").json()
    return status["session_id"]


def _opening_rebalance(
    client: TestClient, executor: ManualExecutor, session_id: str
) -> str:
    """Run a session's opening allocation via a rebalance; return its event id."""
    resp = client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/rebalance")
    event_id = resp.json()["event_id"]
    executor.run_pending()
    return event_id


def _build_and_allocate_session(
    client: TestClient, executor: ManualExecutor
) -> str:
    """Build an empty session and run its opening allocation; return its id.

    The build no longer trades inline, so the opening allocation is produced by
    the session's first rebalance — the same path a scheduled daily rebalance
    would take. Leaves the session holding the build's targets.
    """
    session_id = _build_session(client, executor)
    _opening_rebalance(client, executor, session_id)
    return session_id


def _stamp_initial_rebalance_event(
    db_session: Session, session_id: str, event_id: str
) -> None:
    """Record an opening-allocation event id on a session's metadata.

    Models a session whose opening allocation is tracked by the readiness gate
    (the gate waits on the orders recorded under ``initial_rebalance_event_id``).
    """
    session_row = paper_service.get_session(db_session, uuid.UUID(session_id))
    metadata = dict(session_row.session_metadata or {})
    metadata["initial_rebalance_event_id"] = str(event_id)
    session_row.session_metadata = metadata
    db_session.commit()


def test_session_rebalance_and_events_listing(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session(client, executor)

    resp = client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/rebalance")
    assert resp.status_code == 200
    assert resp.json()["started"] is True
    executor.run_pending()

    events = client.get(f"/api/v1/ai-portfolio/sessions/{session_id}/events")
    assert events.status_code == 200
    body = events.json()
    # The events read is wrapped {items, total} like the other session lists.
    assert body["total"] >= 2  # at least the build + rebalance events
    types = {e["event_type"] for e in body["items"]}
    assert "rebalance" in types

    # Pagination: one row per page, offset advances the window, total is stable.
    first = client.get(
        f"/api/v1/ai-portfolio/sessions/{session_id}/events",
        params={"limit": 1, "offset": 0},
    ).json()
    second = client.get(
        f"/api/v1/ai-portfolio/sessions/{session_id}/events",
        params={"limit": 1, "offset": 1},
    ).json()
    assert first["total"] == second["total"] == body["total"]
    assert len(first["items"]) == len(second["items"]) == 1
    assert first["items"][0]["id"] != second["items"][0]["id"]

    # Offset past the end -> empty page, true total preserved.
    beyond = client.get(
        f"/api/v1/ai-portfolio/sessions/{session_id}/events",
        params={"limit": 1, "offset": 999},
    ).json()
    assert beyond["total"] == body["total"]
    assert beyond["items"] == []


def test_session_rebalance_skips_when_already_running(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()  # deferred: first rebalance stays queued/inflight
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session(client, executor)

    first = client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/rebalance")
    assert first.json()["started"] is True
    second = client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/rebalance")
    assert second.json()["started"] is False
    assert second.json()["event_id"] == first.json()["event_id"]


def test_session_rebalance_non_eligible_rejected(
    client: TestClient, db_session: Session
) -> None:
    from cadence.paper_trading import service as paper_service
    from cadence.portfolios import service as portfolios_service

    _wire(db_session, ManualExecutor())
    # A non-AI session is not eligible for rebalancing.
    portfolio = portfolios_service.create_portfolio(
        db_session, name="Manual", stocks=["AAPL"]
    )
    session_row = paper_service.create_session(
        db_session, portfolio_id=portfolio.id, strategy_key="momentum", rebalance_prompt_version=1, crypto_rebalance_prompt_version=1, benchmark=Benchmark.SP500)
    resp = client.post(
        f"/api/v1/ai-portfolio/sessions/{session_row.id}/rebalance"
    )
    assert resp.status_code == 409


def test_session_rebalance_unknown_session_404(
    client: TestClient, db_session: Session
) -> None:
    _wire(db_session, ManualExecutor())
    resp = client.post(
        "/api/v1/ai-portfolio/sessions/"
        "00000000-0000-0000-0000-000000000000/rebalance"
    )
    assert resp.status_code == 404


# --------------------------------------------------------------------------- #
# Runs history + detail
# --------------------------------------------------------------------------- #


def test_list_runs_and_detail(client: TestClient, db_session: Session) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    # Give the agent research so the persisted transcript is exercised end-to-end.
    agent = FakeAIPortfolioAgent(
        build_result=_build_result(),
        rebalance_result=_rebalance_result(),
        research_queries=["AAPL earnings"],
    )
    _wire(db_session, executor, agent=agent)
    _build_and_allocate_session(client, executor)

    # Two runs now exist: the empty build shell and the opening-allocation rebalance
    # (which carries the research and the trades).
    listing = client.get("/api/v1/ai-portfolio/runs")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 2
    by_type = {item["event_type"]: item for item in body["items"]}
    assert set(by_type) == {"build", "rebalance"}

    # The opening allocation's research transcript is on the initial rebalance run.
    rebalance_run = by_type["rebalance"]
    assert rebalance_run["research"] == [
        {
            "query": "AAPL earnings",
            "results": {"organic_results": [{"title": "result for AAPL earnings"}]},
            "error": None,
        }
    ]
    # The build shell itself ran no research of its own.
    assert not by_type["build"]["research"]

    # The detail endpoint returns the rebalance run with the trades it opened.
    detail = client.get(f"/api/v1/ai-portfolio/runs/{rebalance_run['id']}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["event"]["id"] == rebalance_run["id"]
    opened = {t["ticker"] for t in detail_body["trades"]}
    assert opened == {"AAPL", "MSFT"}
    assert all(
        t["ai_portfolio_event_id"] == rebalance_run["id"]
        for t in detail_body["trades"]
    )
    assert detail_body["closed_positions"] == []
    # The run detail surfaces the prompt version frozen on its session.
    assert detail_body["rebalance_prompt_version"] == 1
    assert detail_body["rules_based"] is False

    # Filtering by rebalance now yields exactly the opening-allocation run.
    rebalances = client.get(
        "/api/v1/ai-portfolio/runs", params={"event_type": "rebalance"}
    )
    assert rebalances.status_code == 200
    assert rebalances.json()["total"] == 1


def test_run_detail_unknown_event_404(client: TestClient, db_session: Session) -> None:
    _wire(db_session, ManualExecutor())
    resp = client.get(
        "/api/v1/ai-portfolio/runs/00000000-0000-0000-0000-000000000000"
    )
    assert resp.status_code == 404


# --------------------------------------------------------------------------- #
# Close portfolio
# --------------------------------------------------------------------------- #


def test_close_session_liquidates_and_stops(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_and_allocate_session(client, executor)

    resp = client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/close")
    assert resp.status_code == 200
    body = resp.json()
    assert body["event"]["event_type"] == "close"
    assert body["event"]["status"] == "succeeded"
    # Every held ticker was closed and linked to the close event.
    assert {c["ticker"] for c in body["closed_positions"]} == {"AAPL", "MSFT"}
    assert all(
        c["ai_portfolio_event_id"] == body["event"]["id"]
        for c in body["closed_positions"]
    )
    assert {t["ticker"] for t in body["trades"]} == {"AAPL", "MSFT"}

    # The session is now stopped: closing again is rejected as non-eligible.
    again = client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/close")
    assert again.status_code == 409


def test_close_unknown_session_404(client: TestClient, db_session: Session) -> None:
    _wire(db_session, ManualExecutor())
    resp = client.post(
        "/api/v1/ai-portfolio/sessions/"
        "00000000-0000-0000-0000-000000000000/close"
    )
    assert resp.status_code == 404


def test_close_non_eligible_session_rejected(
    client: TestClient, db_session: Session
) -> None:
    from cadence.paper_trading import service as paper_service
    from cadence.portfolios import service as portfolios_service

    _wire(db_session, ManualExecutor())
    portfolio = portfolios_service.create_portfolio(
        db_session, name="Manual", stocks=["AAPL"]
    )
    session_row = paper_service.create_session(
        db_session, portfolio_id=portfolio.id, strategy_key="momentum", rebalance_prompt_version=1, crypto_rebalance_prompt_version=1, benchmark=Benchmark.SP500)
    resp = client.post(f"/api/v1/ai-portfolio/sessions/{session_row.id}/close")
    assert resp.status_code == 409


# --------------------------------------------------------------------------- #
# Daily fan-out + cron token guard
# --------------------------------------------------------------------------- #


def test_rebalance_daily_rejects_without_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    _wire(db_session, ManualExecutor())
    resp = client.post("/api/v1/ai-portfolio/rebalance-daily")
    assert resp.status_code == 403


def test_rebalance_daily_rejects_wrong_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    _wire(db_session, ManualExecutor())
    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "wrong"},
    )
    assert resp.status_code == 403


def test_rebalance_daily_empty_config_rejects_all(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "")
    _wire(db_session, ManualExecutor())
    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": ""},
    )
    assert resp.status_code == 403


def test_rebalance_daily_fans_out_to_enrolled_sessions(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session(client, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sessions_triggered"] == 1
    assert session_id in body["session_ids"]


def test_rebalance_daily_ingests_price_history(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime, timedelta

    from cadence.price_history.models import PriceHistory

    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    provider = _provider()
    provider._synthetic_closes = True  # deterministic closes over any window
    _seed_universe(db_session, provider)
    _wire(db_session, executor, provider=provider)
    _build_session(client, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200

    # The ingestion pass appended closes within the recent daily window.
    recent = (
        db_session.query(PriceHistory)
        .filter(PriceHistory.date >= datetime.now(tz=UTC).date() - timedelta(days=7))
        .count()
    )
    assert recent > 0


def test_rebalance_daily_ingestion_error_does_not_change_response(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    provider = _provider()
    _seed_universe(db_session, provider)
    _wire(db_session, executor, provider=provider)
    session_id = _build_session(client, executor)
    # Make the price-history ingestion blow up; the rebalance response must stand.
    provider._daily_closes_error = RuntimeError("ingestion down")

    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sessions_triggered"] == 1
    assert session_id in body["session_ids"]


def _mark_build_orders_unfilled(db_session: Session, session_id: str) -> None:
    """Flip a session's recorded build orders back to a non-terminal status."""
    trades = paper_service.get_session_trades(
        db_session, uuid.UUID(session_id), limit=100
    )
    for trade in trades:
        trade.order_status = OrderStatus.SUBMITTED.value
    db_session.commit()


def test_rebalance_daily_defers_session_with_unfilled_build_orders(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session(client, executor)
    opening_event_id = _opening_rebalance(client, executor, session_id)
    # Model a session whose opening-allocation orders are tracked by the gate.
    _stamp_initial_rebalance_event(db_session, session_id, opening_event_id)
    _mark_build_orders_unfilled(db_session, session_id)

    # The broker still reports the opening orders as unknown/unsettled, so the
    # session must be deferred rather than rebalanced.
    app.dependency_overrides[get_broker] = lambda: _ReconcileBroker({})
    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sessions_triggered"] == 0
    assert session_id not in body["session_ids"]
    assert session_id in body["skipped_awaiting_build_fill"]


def test_rebalance_daily_includes_session_once_build_orders_fill(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _, shared_broker = _wire(db_session, executor)
    session_id = _build_session(client, executor)
    opening_event_id = _opening_rebalance(client, executor, session_id)
    _stamp_initial_rebalance_event(db_session, session_id, opening_event_id)
    _mark_build_orders_unfilled(db_session, session_id)

    # First run: orders unsettled at the broker -> deferred.
    app.dependency_overrides[get_broker] = lambda: _ReconcileBroker({})
    first = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "secret"},
    ).json()
    assert session_id in first["skipped_awaiting_build_fill"]
    assert first["sessions_triggered"] == 0

    # Orders fill: the build broker still holds them as FILLED, so reconciliation
    # at the next trigger clears the gate and the session is included.
    app.dependency_overrides[get_broker] = lambda: shared_broker
    second = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "secret"},
    ).json()
    assert session_id in second["session_ids"]
    assert session_id not in second["skipped_awaiting_build_fill"]


def _build_session_with_cadence(
    client: TestClient, executor: ManualExecutor, cadence: str
) -> str:
    """Build a session at a given rebalance cadence; return its id."""
    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 100000, "rebalance_cadence": cadence},
    )
    event_id = resp.json()["event_id"]
    executor.run_pending()
    return client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]


@pytest.mark.parametrize(
    ("cadence", "expected_mode"),
    [
        ("daily", "DAILY_REBALANCING"),
        ("weekly", "WEEKLY_REBALANCING"),
        ("monthly", "MONTHLY_REBALANCING"),
    ],
)
def test_build_persists_schedule_mode_for_cadence(
    client: TestClient,
    db_session: Session,
    cadence: str,
    expected_mode: str,
) -> None:
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session_with_cadence(client, executor, cadence)
    row = paper_service.get_session(db_session, uuid.UUID(session_id))
    assert row.schedule_mode == expected_mode


@pytest.mark.parametrize("cadence", ["weekly", "monthly"])
def test_rebalance_daily_includes_due_weekly_monthly_session(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    cadence: str,
) -> None:
    # A never-rebalanced weekly/monthly session is due now (its opening allocation
    # is not delayed by cadence), so the daily fan-out triggers it.
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session_with_cadence(client, executor, cadence)

    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert session_id in body["session_ids"]
    assert session_id not in body["skipped_not_due"]


@pytest.mark.parametrize("cadence", ["weekly", "monthly"])
def test_rebalance_daily_skips_not_yet_due_weekly_monthly(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    cadence: str,
) -> None:
    # Once a weekly/monthly session has completed a rebalance in the current
    # period, a same-period daily run reports it under ``skipped_not_due``.
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session_with_cadence(client, executor, cadence)
    # Opening allocation: produces a SUCCEEDED rebalance event anchored at ~now.
    _opening_rebalance(client, executor, session_id)

    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert session_id in body["skipped_not_due"]
    assert session_id not in body["session_ids"]


def test_rebalance_daily_still_triggers_daily_after_recent_rebalance(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Regression: a daily session is always due, even right after a rebalance.
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session_with_cadence(client, executor, "daily")
    _opening_rebalance(client, executor, session_id)

    body = client.post(
        "/api/v1/ai-portfolio/rebalance-daily",
        headers={"X-Cron-Token": "secret"},
    ).json()
    assert session_id in body["session_ids"]
    assert session_id not in body["skipped_not_due"]


@pytest.mark.parametrize("cadence", ["weekly", "monthly"])
def test_rebalance_crypto_daily_excludes_weekly_monthly(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    cadence: str,
) -> None:
    # The weekend crypto cron targets only daily-cadence sessions, so a weekly or
    # monthly (both-scope) session is neither triggered nor bucketed by it.
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session_with_cadence(client, executor, cadence)

    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-crypto-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert session_id not in body["session_ids"]
    assert session_id not in body["skipped_not_crypto_scope"]
    assert session_id not in body["skipped_awaiting_build_fill"]


def _crypto_provider() -> FakeMarketDataProvider:
    """A provider yielding a crypto (``CRYPTOCURRENCY``) profile with no sector."""
    return FakeMarketDataProvider(
        info=AssetInfo(
            company_name="Bitcoin USD",
            exchange="CCC",
            currency="USD",
            price=60000.0,
            market_cap=1_000_000_000_000.0,
            quote_type="CRYPTOCURRENCY",
            sector_key=None,
        ),
        history=[
            HistoryBar(date=date(2015, 1, 1), close=300.0, volume=1_000_000.0),
            HistoryBar(date=date(2024, 1, 1), close=60000.0, volume=1_000_000.0),
        ],
    )


def _build_crypto_session(
    client: TestClient, db_session: Session, executor: ManualExecutor
) -> str:
    """Seed a crypto asset and build a session that holds it; return its id."""
    _seed_universe(db_session, _provider())
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), StubBroker())
    agent = FakeAIPortfolioAgent(
        build_result=AIPortfolioBuildResult(
            portfolio_name="AI Crypto",
            stocks=[
                AIPortfolioStock(
                    ticker="BTC-USD",
                    company_name="Bitcoin",
                    side=PositionSide.LONG,
                    allocation_pct=1.0,
                    investment_thesis="digital gold",
                    confidence=0.8,
                )
            ],
            overall_thesis="crypto",
            risk_assessment="volatile",
        ),
        rebalance_result=_rebalance_result(),
    )
    _wire(db_session, executor, agent=agent)
    return _build_session(client, executor)


def test_rebalance_crypto_daily_rejects_without_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    _wire(db_session, ManualExecutor())
    resp = client.post("/api/v1/ai-portfolio/rebalance-crypto-daily")
    assert resp.status_code == 403


def test_rebalance_crypto_daily_rejects_wrong_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    _wire(db_session, ManualExecutor())
    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-crypto-daily",
        headers={"X-Cron-Token": "wrong"},
    )
    assert resp.status_code == 403


def test_rebalance_crypto_daily_empty_config_rejects_all(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "")
    _wire(db_session, ManualExecutor())
    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-crypto-daily",
        headers={"X-Cron-Token": ""},
    )
    assert resp.status_code == 403


def test_rebalance_crypto_daily_skips_stocks_only_scope(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A session configured stocks-only is excluded by CONFIGURED scope (not
    # holdings) and bucketed under ``skipped_not_crypto_scope`` without a job.
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 100000,
            "asset_types": "stocks",
        },
    )
    event_id = resp.json()["event_id"]
    executor.run_pending()
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]

    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-crypto-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sessions_triggered"] == 0
    assert session_id in body["skipped_not_crypto_scope"]
    assert session_id not in body["session_ids"]


def test_rebalance_crypto_daily_skips_stocks_scope_even_holding_crypto(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Configured scope is the source of truth: a stocks-only session is excluded
    # even when it currently holds a crypto position.
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), StubBroker())
    _wire(db_session, executor)
    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 100000,
            "asset_types": "stocks",
        },
    )
    event_id = resp.json()["event_id"]
    executor.run_pending()
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]
    # Inject a crypto holding the scope would normally forbid.
    paper_service.apply_fill_to_ledger(
        db_session,
        session_id=uuid.UUID(session_id),
        ticker="BTC-USD",
        side=OrderSide.BUY,
        shares=0.1,
        price=60000.0,
    )

    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-crypto-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sessions_triggered"] == 0
    assert session_id in body["skipped_not_crypto_scope"]
    assert session_id not in body["session_ids"]


def test_rebalance_crypto_daily_triggers_crypto_session(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A both-scoped session (default) is triggered in crypto-only mode. Freshly
    # built, it starts empty; the weekend crypto run is its opening allocation.
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    session_id = _build_crypto_session(client, db_session, executor)
    # The build placed no opening trades.
    assert paper_service.list_open_positions(db_session, uuid.UUID(session_id)) == []

    resp = client.post(
        "/api/v1/ai-portfolio/rebalance-crypto-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sessions_triggered"] == 1
    assert session_id in body["session_ids"]
    assert session_id not in body["skipped_not_crypto_scope"]

    # The weekend crypto run allocated the empty session (it now holds the crypto).
    held = {
        p.ticker
        for p in paper_service.list_open_positions(db_session, uuid.UUID(session_id))
    }
    assert held == {"BTC-USD"}


def test_manual_rebalance_not_deferred_by_unfilled_build_orders(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session(client, executor)
    _mark_build_orders_unfilled(db_session, session_id)

    # The readiness gate governs only the daily cron; a manual rebalance proceeds.
    resp = client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/rebalance")
    assert resp.status_code == 200
    assert resp.json()["started"] is True


def test_reconcile_daily_rejects_without_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    resp = client.post("/api/v1/ai-portfolio/reconcile-daily")
    assert resp.status_code == 403


def test_reconcile_daily_aggregates_across_sessions(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    portfolio = portfolios_service.create_portfolio(
        db_session, name="P", stocks=["AAPL"]
    )
    sess = paper_service.create_session(
        db_session, portfolio_id=portfolio.id, strategy_key="recon", rebalance_prompt_version=1, crypto_rebalance_prompt_version=1, benchmark=Benchmark.SP500)
    paper_service.record_trade(
        db_session,
        session_id=sess.id,
        ticker="AAPL",
        side=OrderSide.BUY,
        quantity=5,
        price=20.0,
        signal_type="entry",
        asset_class=AssetClass.EQUITY,
        order_id="o1",
        order_status=OrderStatus.SUBMITTED,
    )
    filled = Order(
        symbol="AAPL",
        side=OrderSide.BUY,
        quantity=5,
        asset_class=AssetClass.EQUITY,
        order_id="o1",
        status=OrderStatus.FILLED,
        filled_quantity=5,
        filled_price=20.0,
    )
    app.dependency_overrides[get_broker] = lambda: _ReconcileBroker({"o1": filled})

    resp = client.post(
        "/api/v1/ai-portfolio/reconcile-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sessions_reconciled"] == 1
    assert body["trades_reconciled"] == 1


def test_reconcile_daily_one_failing_session_does_not_abort(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    portfolio = portfolios_service.create_portfolio(
        db_session, name="P", stocks=["AAPL"]
    )
    bad = paper_service.create_session(
        db_session, portfolio_id=portfolio.id, strategy_key="bad", rebalance_prompt_version=1, crypto_rebalance_prompt_version=1, benchmark=Benchmark.SP500)
    good = paper_service.create_session(
        db_session, portfolio_id=portfolio.id, strategy_key="good", rebalance_prompt_version=1, crypto_rebalance_prompt_version=1, benchmark=Benchmark.SP500)

    real_reconcile = paper_service.reconcile_session_orders

    def flaky(db: Session, broker: object, session_id: object) -> object:
        if session_id == bad.id:
            raise RuntimeError("boom")
        return real_reconcile(db, broker, session_id)

    monkeypatch.setattr(paper_service, "reconcile_session_orders", flaky)
    app.dependency_overrides[get_broker] = lambda: _ReconcileBroker({})

    resp = client.post(
        "/api/v1/ai-portfolio/reconcile-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    # The bad session is skipped; the good one still reconciles (2 sessions, 1 ok).
    assert resp.json()["sessions_reconciled"] == 1
    assert good.id is not None


def test_snapshot_daily_rejects_without_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    _wire(db_session, ManualExecutor())
    resp = client.post("/api/v1/ai-portfolio/snapshot-daily")
    assert resp.status_code == 403


def test_snapshot_daily_fans_out_to_active_ai_sessions(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    # Pin a weekday so the weekend crypto-holdings gate does not apply: this test
    # asserts the weekday fan-out to all active AI sessions.
    monkeypatch.setattr(snapshots, "_today", lambda: date(2026, 1, 5))  # Monday
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session(client, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/snapshot-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sessions_snapshotted"] == 1
    assert session_id in body["session_ids"]


def test_daily_run_snapshot_rejects_without_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    _wire(db_session, ManualExecutor())
    resp = client.post("/api/v1/ai-portfolio/daily-run-snapshot")
    assert resp.status_code == 403


def test_daily_run_snapshot_records_after_value_snapshot(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uuid as _uuid

    from cadence.paper_trading import service as paper_service

    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    # Pin a weekday so both jobs select the (stocks-only) session regardless of when
    # the suite runs; the weekend gate keys on actual crypto holdings.
    run_date = date(2026, 1, 5)  # Monday
    monkeypatch.setattr(snapshots, "_today", lambda: run_date)
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    session_id = _build_session(client, executor)

    # The learning-snapshot job runs after the value-snapshot (P&L) job.
    snap = client.post(
        "/api/v1/ai-portfolio/snapshot-daily",
        headers={"X-Cron-Token": "secret"},
    )
    assert snap.status_code == 200

    resp = client.post(
        "/api/v1/ai-portfolio/daily-run-snapshot",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["snapshots_recorded"] == 1
    assert session_id in body["session_ids"]

    # A consolidated learning row was persisted for the session's day.
    row = paper_service.get_daily_run_snapshot(
        db_session, session_id=_uuid.UUID(session_id), run_date=run_date
    )
    assert row is not None
    assert str(row.session_id) == session_id


def test_scan_stop_losses_rejects_without_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    _wire(db_session, ManualExecutor())
    resp = client.post("/api/v1/ai-portfolio/scan-stop-losses")
    assert resp.status_code == 403


def test_scan_stop_losses_rejects_wrong_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    _wire(db_session, ManualExecutor())
    resp = client.post(
        "/api/v1/ai-portfolio/scan-stop-losses",
        headers={"X-Cron-Token": "wrong"},
    )
    assert resp.status_code == 403


def test_scan_stop_losses_stops_out_breached_positions(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    executor = ManualExecutor(run_immediately=True)
    _seed_universe(db_session, _provider())
    broker = _StopScanBroker()
    _wire(db_session, executor, broker=broker)

    # Build a stop-loss-enabled session, then allocate it (holds AAPL + MSFT).
    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 100000,
            "stop_loss_enabled": True,
            "stop_loss_pct": 0.15,
        },
    )
    assert resp.status_code == 202
    event_id = resp.json()["event_id"]
    executor.run_pending()
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{event_id}"
    ).json()["session_id"]
    _opening_rebalance(client, executor, session_id)

    # Drive every held position below its trigger.
    ledger = paper_service.list_open_positions(db_session, uuid.UUID(session_id))
    broker.set_overrides(
        {p.ticker: p.avg_cost * (1 - 0.15) - 1.0 for p in ledger}
    )

    scan = client.post(
        "/api/v1/ai-portfolio/scan-stop-losses",
        headers={"X-Cron-Token": "secret"},
    )
    assert scan.status_code == 200
    body = scan.json()
    assert body["positions_stopped"] == 2
    assert session_id in body["session_ids"]

    # Both positions were fully exited.
    remaining = paper_service.list_open_positions(db_session, uuid.UUID(session_id))
    assert remaining == []


# --------------------------------------------------------------------------- #
# Benchmark ingestion endpoint (cron-guarded)
# --------------------------------------------------------------------------- #


def test_fetch_benchmarks_rejects_without_token(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    resp = client.post("/api/v1/ai-portfolio/fetch-benchmarks")
    assert resp.status_code == 403


def test_fetch_benchmarks_ingests_with_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    provider = FakeMarketDataProvider(
        history=[
            HistoryBar(date=date(2026, 1, 3), close=100.0, volume=1_000.0),
            HistoryBar(date=date(2026, 1, 6), close=106.0, volume=1_000.0),
        ]
    )
    app.dependency_overrides[get_market_data_provider] = lambda: provider

    resp = client.post(
        "/api/v1/ai-portfolio/fetch-benchmarks",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    # Every catalog benchmark ingested both bars.
    assert body["benchmarks_ingested"] == len(Benchmark)
    assert body["prices_upserted"] == 2 * len(Benchmark)
    assert body["counts"]["SP500"] == 2
    assert body["asset_closes_upserted"] == 0


def test_fetch_benchmarks_also_ingests_asset_closes(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime, timedelta

    from cadence.price_history.models import PriceHistory

    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    provider = _provider()
    _seed_universe(db_session, provider)
    provider._synthetic_closes = True
    app.dependency_overrides[get_market_data_provider] = lambda: provider

    resp = client.post(
        "/api/v1/ai-portfolio/fetch-benchmarks",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["benchmarks_ingested"] > 0
    assert body["asset_closes_upserted"] > 0
    recent = (
        db_session.query(PriceHistory)
        .filter(PriceHistory.date >= datetime.now(tz=UTC).date() - timedelta(days=7))
        .count()
    )
    assert recent > 0


def test_fetch_benchmarks_survives_asset_ingestion_failure(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cadence.price_history import service as price_history_service

    def _boom(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("asset ingestion down")

    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    monkeypatch.setattr(price_history_service, "ingest_latest", _boom)
    provider = FakeMarketDataProvider(
        history=[HistoryBar(date=date(2026, 1, 3), close=100.0, volume=1_000.0)]
    )
    app.dependency_overrides[get_market_data_provider] = lambda: provider

    resp = client.post(
        "/api/v1/ai-portfolio/fetch-benchmarks",
        headers={"X-Cron-Token": "secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["benchmarks_ingested"] == len(Benchmark)
    assert body["asset_closes_upserted"] == 0


# Savings plan at build time -------------------------------------------------------
def _build_session_id(client: TestClient, executor: ManualExecutor, payload: dict) -> uuid.UUID:
    resp = client.post("/api/v1/ai-portfolio/build", json=payload)
    assert resp.status_code == 202, resp.text
    executor.run_pending()
    status_body = client.get(
        f"/api/v1/ai-portfolio/build/status/{resp.json()['event_id']}"
    ).json()
    assert status_body["status"] == "succeeded", status_body
    return uuid.UUID(status_body["session_id"])


def test_build_with_a_weekly_savings_plan(client: TestClient, db_session: Session) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    friday = 4

    session_id = _build_session_id(
        client,
        executor,
        {
            "allocated_capital": 10000,
            "savings_plan": {"amount": 50, "frequency": "weekly", "weekday": friday},
        },
    )

    plan = savings_service.get_plan(db_session, session_id)
    assert (plan.amount, plan.frequency, plan.weekday, plan.active) == (
        50.0,
        "weekly",
        friday,
        True,
    )
    built_on = today_et()
    assert plan.next_payment_date.weekday() == friday
    assert built_on < plan.next_payment_date <= built_on + timedelta(days=7)


def test_build_with_an_invalid_savings_plan_creates_nothing(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 10000,
            "savings_plan": {"amount": 50, "frequency": "monthly", "day_of_month": 30},
        },
    )

    assert resp.status_code == 422
    executor.run_pending()
    for model in (Portfolio, PaperTradingSession, AIPortfolioEvent):
        assert db_session.execute(select(func.count()).select_from(model)).scalar() == 0


def test_build_without_a_savings_plan_has_none(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)

    session_id = _build_session_id(client, executor, {"allocated_capital": 10000})

    assert savings_service.get_plan_or_none(db_session, session_id) is None


# --------------------------------------------------------------------------- #
# Churn control
# --------------------------------------------------------------------------- #


def test_build_request_churn_defaults_and_bounds() -> None:
    from pydantic import ValidationError

    from cadence.api.schemas import AIPortfolioBuildRequest

    req = AIPortfolioBuildRequest(allocated_capital=100_000)
    assert req.churn_control_enabled is False
    assert (req.churn_min_trade_usd, req.churn_drift_band_pct) == (100.0, 0.02)
    assert req.churn_min_holding_days == 5
    for bad in (
        {"churn_drift_band_pct": 0.8},
        {"churn_drift_band_pct": -0.01},
        {"churn_min_trade_usd": -1},
        {"churn_min_trade_usd": 1_000_001},
        {"churn_min_holding_days": -1},
        {"churn_min_holding_days": 366},
        {"churn_min_holding_days": 2.5},
    ):
        with pytest.raises(ValidationError):
            AIPortfolioBuildRequest(
                allocated_capital=100_000, churn_control_enabled=True, **bad
            )


def _build_churn_session(client: TestClient, json: dict[str, object]) -> uuid.UUID:
    resp = client.post("/api/v1/ai-portfolio/build", json=json)
    assert resp.status_code == 202
    event_id = resp.json()["event_id"]
    return uuid.UUID(
        client.get(f"/api/v1/ai-portfolio/build/status/{event_id}").json()[
            "session_id"
        ]
    )


def test_build_persists_churn_opt_in_via_api(
    client: TestClient, db_session: Session
) -> None:
    _seed_universe(db_session, _provider())
    _wire(db_session, ManualExecutor(run_immediately=True))

    session_id = _build_churn_session(
        client,
        {
            "allocated_capital": 100000,
            "churn_control_enabled": True,
            "churn_min_trade_usd": 250,
        },
    )

    row = paper_service.get_session(db_session, session_id)
    assert row.churn_control_enabled is True
    assert row.churn_min_trade_usd == 250.0
    assert row.churn_drift_band_pct == 0.02
    assert row.churn_min_holding_days == 5
    event = db_session.scalars(
        select(AIPortfolioEvent).where(AIPortfolioEvent.session_id == session_id)
    ).first()
    assert event is not None
    assert event.request_payload["churn_control_enabled"] is True


def test_build_without_churn_flag_is_opted_out(
    client: TestClient, db_session: Session
) -> None:
    _seed_universe(db_session, _provider())
    _wire(db_session, ManualExecutor(run_immediately=True))

    session_id = _build_churn_session(client, {"allocated_capital": 100000})

    assert paper_service.get_session(db_session, session_id).churn_control_enabled is False


def test_build_rejects_out_of_range_churn_value(
    client: TestClient, db_session: Session
) -> None:
    _seed_universe(db_session, _provider())
    _wire(db_session, ManualExecutor(run_immediately=True))
    before = db_session.scalar(select(func.count()).select_from(PaperTradingSession))

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={
            "allocated_capital": 100000,
            "churn_control_enabled": True,
            "churn_drift_band_pct": 0.8,
        },
    )

    assert resp.status_code == 422
    after = db_session.scalar(select(func.count()).select_from(PaperTradingSession))
    assert after == before


def test_run_detail_exposes_churn_holds(client: TestClient, db_session: Session) -> None:
    executor = ManualExecutor()
    _seed_universe(db_session, _provider())
    _wire(db_session, executor)
    resp = client.post("/api/v1/ai-portfolio/build", json={"allocated_capital": 100000})
    executor.run_pending()
    session_id = client.get(
        f"/api/v1/ai-portfolio/build/status/{resp.json()['event_id']}"
    ).json()["session_id"]
    _opening_rebalance(client, executor, session_id)
    runs = client.get("/api/v1/ai-portfolio/runs").json()["items"]
    run_id = next(r["id"] for r in runs if r["event_type"] == "rebalance")

    # A run without holds exposes none.
    detail = client.get(f"/api/v1/ai-portfolio/runs/{run_id}").json()
    assert detail["event"]["churn_holds"] is None

    holds = [
        {"ticker": "AAPL", "side": "sell", "rule": "drift_band", "notional": 120.0},
        {"ticker": "MSFT", "side": "long", "rule": "min_trade_size", "notional": 40.0},
    ]
    event = db_session.get(AIPortfolioEvent, uuid.UUID(run_id))
    assert event is not None
    event.run_stats = {
        **(event.run_stats or {}),
        "churn": {"holds": holds, "counts": {"drift_band": 1, "min_trade_size": 1}},
    }
    db_session.commit()

    detail = client.get(f"/api/v1/ai-portfolio/runs/{run_id}").json()
    assert detail["event"]["churn_holds"] == holds
    # The rest of run_stats stays private.
    assert "run_stats" not in detail["event"]
