"""Router tests for /api/v1/recommendations using fakes via dependency override."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from tests.fakes import (
    FakeFundamentalsProvider,
    FakeMarketDataProvider,
    FakeRecommenderAgent,
    ManualExecutor,
)

from cadence.api.app import app
from cadence.api.routers.recommendations import (
    get_fundamentals_provider,
    get_job_runner,
    get_market_data_provider,
    get_recommender_agent,
)
from cadence.assets.fundamentals import (
    SOURCE_SEC_EDGAR,
    Fundamentals,
    FundamentalsStatus,
)
from cadence.assets.market_data import AssetInfo, HistoryBar
from cadence.config import settings
from cadence.paper_trading.constants import AIModel
from cadence.recommendations.agent import RecommendationCandidate
from cadence.recommendations.background import RecommendationJobRunner


def _provider() -> FakeMarketDataProvider:
    return FakeMarketDataProvider(
        info=AssetInfo(
            company_name="Test Co",
            exchange="XETRA",
            currency="USD",
            price=50.0,
            market_cap=5_000_000_000.0,
            quote_type="EQUITY",
        ),
        history=[
            HistoryBar(date=date(2005, 1, 1), close=50.0, volume=1_000_000.0),
            HistoryBar(date=date(2024, 1, 1), close=50.0, volume=1_000_000.0),
        ],
    )


def _fundamentals() -> FakeFundamentalsProvider:
    return FakeFundamentalsProvider(
        by_ticker={
            "EMERG": Fundamentals(
                status=FundamentalsStatus.AVAILABLE,
                source=SOURCE_SEC_EDGAR,
                cik="1",
                document={"figures": {"revenue": {"value": 1.0}}},
            )
        }
    )


def _wire(
    client: TestClient,
    db_session: Session,
    agent: FakeRecommenderAgent,
    executor: ManualExecutor,
) -> None:
    @contextmanager
    def factory() -> Iterator[Session]:
        yield db_session

    runner = RecommendationJobRunner(session_factory=factory, executor=executor)
    app.dependency_overrides[get_recommender_agent] = lambda: agent
    app.dependency_overrides[get_market_data_provider] = _provider
    app.dependency_overrides[get_fundamentals_provider] = _fundamentals
    app.dependency_overrides[get_job_runner] = lambda: runner


def test_create_poll_history_and_404(
    client: TestClient, db_session: Session
) -> None:
    agent = FakeRecommenderAgent(
        candidates=[RecommendationCandidate(ticker="ZZTOP", rationale="x")],
        tool_call_count=3,
    )
    executor = ManualExecutor()
    _wire(client, db_session, agent, executor)

    # Create: returns immediately, run still queued.
    created = client.post(
        "/api/v1/recommendations", json={"count": 1, "categories": ["stock"]}
    )
    assert created.status_code == 202
    body = created.json()
    run_id = body["id"]
    assert body["status"] == "queued"
    assert body["requested_categories"] == ["stock"]
    # The read echoes the run target, defaulting to the universe.
    assert body["target"] == "universe"

    # Drive the deferred job to completion.
    executor.run_pending()

    polled = client.get(f"/api/v1/recommendations/{run_id}")
    assert polled.status_code == 200
    poll_body = polled.json()
    assert poll_body["status"] == "completed"
    assert poll_body["tool_call_count"] == 3
    assert poll_body["prompt"] is not None
    assert {r["ticker"]: r["outcome"] for r in poll_body["results"]}["ZZTOP"] == "added"

    # History includes the run.
    history = client.get("/api/v1/recommendations")
    assert history.status_code == 200
    assert any(item["id"] == run_id for item in history.json())

    # Unknown id -> 404.
    assert client.get("/api/v1/recommendations/99999999").status_code == 404


def test_create_rejects_invalid_count(
    client: TestClient, db_session: Session
) -> None:
    agent = FakeRecommenderAgent(candidates=[], tool_call_count=0)
    _wire(client, db_session, agent, ManualExecutor())

    resp = client.post(
        "/api/v1/recommendations", json={"count": 0, "categories": ["stock"]}
    )
    assert resp.status_code == 422


def test_create_rejects_unsupported_category(
    client: TestClient, db_session: Session
) -> None:
    agent = FakeRecommenderAgent(candidates=[], tool_call_count=0)
    _wire(client, db_session, agent, ManualExecutor())

    resp = client.post(
        "/api/v1/recommendations", json={"count": 1, "categories": ["etf"]}
    )
    assert resp.status_code == 422


def test_create_watchlist_run_echoes_target_and_completes(
    client: TestClient, db_session: Session
) -> None:
    agent = FakeRecommenderAgent(
        candidates=[RecommendationCandidate(ticker="EMERG", rationale="x")],
        tool_call_count=1,
    )
    executor = ManualExecutor()
    _wire(client, db_session, agent, executor)

    created = client.post(
        "/api/v1/recommendations",
        json={"count": 1, "categories": ["stock"], "target": "watchlist"},
    )
    assert created.status_code == 202
    body = created.json()
    assert body["target"] == "watchlist"

    executor.run_pending()
    polled = client.get(f"/api/v1/recommendations/{body['id']}")
    assert polled.status_code == 200
    assert polled.json()["target"] == "watchlist"


def test_create_rejects_watchlist_with_crypto(
    client: TestClient, db_session: Session
) -> None:
    agent = FakeRecommenderAgent(candidates=[], tool_call_count=0)
    _wire(client, db_session, agent, ManualExecutor())

    resp = client.post(
        "/api/v1/recommendations",
        json={"count": 1, "categories": ["crypto"], "target": "watchlist"},
    )
    assert resp.status_code == 422


def test_watchlist_run_is_409_while_a_target_is_set(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _wire(client, db_session, FakeRecommenderAgent(candidates=[], tool_call_count=0), executor)
    request = {"count": 1, "categories": ["stock"], "target": "watchlist"}
    client.put("/api/v1/watchlist/target", json={"percent": 10})

    refused = client.post("/api/v1/recommendations", json=request)

    assert refused.status_code == 409
    assert "weekly update" in refused.json()["detail"]
    assert client.get("/api/v1/recommendations").json() == []

    client.put("/api/v1/watchlist/target", json={"percent": None})
    assert client.post("/api/v1/recommendations", json=request).status_code == 202


def test_universe_run_is_queued_while_a_target_is_set(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _wire(client, db_session, FakeRecommenderAgent(candidates=[], tool_call_count=0), executor)
    client.put("/api/v1/watchlist/target", json={"percent": 10})
    request = {"count": 1, "categories": ["stock"]}

    assert client.post("/api/v1/recommendations", json=request).status_code == 202

    # The universe run is still going; a watchlist run is refused, not answered with it.
    refused = client.post("/api/v1/recommendations", json={**request, "target": "watchlist"})
    assert refused.status_code == 409


@pytest.mark.parametrize(
    "categories", [{"categories": ["stock", "crypto"]}, {"categories": []}, {}]
)
def test_universe_run_with_stocks_is_409_while_the_universe_has_a_target(
    client: TestClient, db_session: Session, categories: dict[str, list[str]]
) -> None:
    executor = ManualExecutor()
    _wire(client, db_session, FakeRecommenderAgent(candidates=[], tool_call_count=0), executor)
    client.put("/api/v1/universe/target", json={"stocks": 130})

    refused = client.post("/api/v1/recommendations", json={"count": 1, **categories})

    assert refused.status_code == 409
    assert "monthly update" in refused.json()["detail"]
    assert client.get("/api/v1/recommendations").json() == []


def test_run_for_the_crypto_universe_is_queued_while_a_stock_universe_has_a_target(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _wire(client, db_session, FakeRecommenderAgent(candidates=[], tool_call_count=0), executor)
    client.put("/api/v1/universe/target", json={"stocks": 130})

    queued = client.post(
        "/api/v1/recommendations",
        json={"count": 1, "categories": ["crypto"], "universe": "crypto"},
    )

    assert queued.status_code == 202


def test_universe_run_for_stocks_is_queued_after_the_target_is_turned_off(
    client: TestClient, db_session: Session
) -> None:
    executor = ManualExecutor()
    _wire(client, db_session, FakeRecommenderAgent(candidates=[], tool_call_count=0), executor)
    client.put("/api/v1/universe/target", json={"stocks": 130})
    client.put("/api/v1/universe/target", json={"stocks": None})

    queued = client.post("/api/v1/recommendations", json={"count": 1, "categories": ["stock"]})

    assert queued.status_code == 202


def test_universe_run_finishes_when_the_universe_gets_a_target_meanwhile(
    client: TestClient, db_session: Session
) -> None:
    agent = FakeRecommenderAgent(
        candidates=[RecommendationCandidate(ticker="NEW", rationale="x")], tool_call_count=1
    )
    executor = ManualExecutor()
    _wire(client, db_session, agent, executor)
    run_id = client.post(
        "/api/v1/recommendations", json={"count": 1, "categories": ["stock"]}
    ).json()["id"]
    client.put("/api/v1/universe/target", json={"stocks": 130})

    executor.run_pending()

    run = client.get(f"/api/v1/recommendations/{run_id}").json()
    assert run["status"] == "completed"
    assert run["results"][0]["outcome"] == "added"


def test_watchlist_run_finishes_when_a_target_is_set_meanwhile(
    client: TestClient, db_session: Session
) -> None:
    agent = FakeRecommenderAgent(
        candidates=[RecommendationCandidate(ticker="EMERG", rationale="x")],
        tool_call_count=1,
    )
    executor = ManualExecutor()
    _wire(client, db_session, agent, executor)
    run_id = client.post(
        "/api/v1/recommendations",
        json={"count": 1, "categories": ["stock"], "target": "watchlist"},
    ).json()["id"]
    client.put("/api/v1/watchlist/target", json={"percent": 10})

    executor.run_pending()

    run = client.get(f"/api/v1/recommendations/{run_id}").json()
    assert run["status"] == "completed"
    assert run["results"][0]["outcome"] == "added"


def test_create_defaults_model_to_configured_recommender_model(
    client: TestClient, db_session: Session
) -> None:
    """Omitting ``model`` records and uses the configured default model."""
    agent = FakeRecommenderAgent(
        candidates=[RecommendationCandidate(ticker="ZZTOP", rationale="x")],
        tool_call_count=1,
    )
    executor = ManualExecutor()
    _wire(client, db_session, agent, executor)

    created = client.post(
        "/api/v1/recommendations", json={"count": 1, "categories": ["stock"]}
    )
    assert created.status_code == 202
    assert created.json()["model"] == settings.RECOMMENDER_MODEL

    executor.run_pending()
    assert agent.model_calls == [settings.RECOMMENDER_MODEL]


def test_create_uses_selected_model(
    client: TestClient, db_session: Session
) -> None:
    """A valid selected model is echoed on the run and passed to the agent."""
    agent = FakeRecommenderAgent(
        candidates=[RecommendationCandidate(ticker="ZZTOP", rationale="x")],
        tool_call_count=1,
    )
    executor = ManualExecutor()
    _wire(client, db_session, agent, executor)

    created = client.post(
        "/api/v1/recommendations",
        json={
            "count": 1,
            "categories": ["stock"],
            "model": AIModel.CLAUDE_OPUS_5_5.value,
        },
    )
    assert created.status_code == 202
    assert created.json()["model"] == AIModel.CLAUDE_OPUS_5_5.value

    executor.run_pending()
    assert agent.model_calls == [AIModel.CLAUDE_OPUS_5_5.value]


def test_create_rejects_unknown_model(
    client: TestClient, db_session: Session
) -> None:
    """An id outside the shared catalog is rejected with 422 and no run runs."""
    agent = FakeRecommenderAgent(candidates=[], tool_call_count=0)
    _wire(client, db_session, agent, ManualExecutor())

    resp = client.post(
        "/api/v1/recommendations",
        json={"count": 1, "categories": ["stock"], "model": "not-a-real-model"},
    )
    assert resp.status_code == 422
