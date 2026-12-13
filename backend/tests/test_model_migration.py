"""Change a session's AI model and bulk-migrate sessions off a retired model."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from cadence.ai_portfolio.constants import EventStatus, EventType
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.config import settings
from cadence.paper_trading import service
from cadence.paper_trading.constants import (
    AI_MODEL_DISPLAY_NAMES,
    RETIRED_AI_MODELS,
    AIModel,
    Benchmark,
    is_retired_model,
)
from cadence.portfolios import service as portfolios_service

RETIRED = AIModel.GPT_5_MINI.value
TARGET = AIModel.GPT_6_LUNA.value


def _session(db: Session, *, model: str = RETIRED, name: str = "P", key: str = "k"):
    portfolio = portfolios_service.create_portfolio(db, name=name, stocks=["AAPL"])
    return service.create_session(
        db,
        portfolio_id=portfolio.id,
        strategy_key=key,
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
        model=model,
    )


def test_default_model_is_not_retired() -> None:
    assert AIModel(settings.AI_PORTFOLIO_MODEL) not in RETIRED_AI_MODELS
    assert is_retired_model("gpt-5-mini")
    assert not is_retired_model("gpt-6-luna")
    assert not is_retired_model("nonsense")


def test_catalog_marks_retired(client: TestClient) -> None:
    body = {e["id"]: e for e in client.get("/api/v1/paper-trading/models").json()}
    assert body[RETIRED]["retired"] is True
    assert body[TARGET]["retired"] is False
    assert body[TARGET]["name"] == AI_MODEL_DISPLAY_NAMES[AIModel(TARGET)]


def test_change_model_persists_and_keeps_past_event_model(
    client: TestClient, db_session: Session
) -> None:
    row = _session(db_session)
    event = AIPortfolioEvent(
        session_id=row.id,
        portfolio_id=row.portfolio_id,
        event_type=EventType.REBALANCE.value,
        status=EventStatus.FAILED.value,
        model=RETIRED,
        error="model not found",
        created_at=datetime(2026, 12, 10, 14, 35, tzinfo=UTC),
    )
    db_session.add(event)
    db_session.commit()

    resp = client.put(
        f"/api/v1/paper-trading/sessions/{row.id}/model", json={"model": TARGET}
    )
    assert resp.status_code == 200
    assert resp.json()["model"] == TARGET
    db_session.expire_all()
    assert service.get_session(db_session, row.id).model == TARGET
    assert db_session.get(AIPortfolioEvent, event.id).model == RETIRED


def test_change_model_to_retired_is_422_and_unchanged(
    client: TestClient, db_session: Session
) -> None:
    row = _session(db_session, model=TARGET)
    resp = client.put(
        f"/api/v1/paper-trading/sessions/{row.id}/model", json={"model": RETIRED}
    )
    assert resp.status_code == 422
    resp = client.put(
        f"/api/v1/paper-trading/sessions/{row.id}/model", json={"model": "gpt-9-x"}
    )
    assert resp.status_code == 422
    db_session.expire_all()
    assert service.get_session(db_session, row.id).model == TARGET


def test_change_model_unknown_session_is_404(client: TestClient) -> None:
    resp = client.put(
        f"/api/v1/paper-trading/sessions/{uuid.uuid4()}/model", json={"model": TARGET}
    )
    assert resp.status_code == 404


def test_change_model_archived_session_is_409(
    client: TestClient, db_session: Session
) -> None:
    row = _session(db_session)
    service.update_session_status(db_session, row.id, service.SessionStatus.STOPPED)
    service.archive_session(db_session, row.id)
    resp = client.put(
        f"/api/v1/paper-trading/sessions/{row.id}/model", json={"model": TARGET}
    )
    assert resp.status_code == 409


def test_bulk_migrate_moves_only_active_sessions_on_source_model(
    client: TestClient, db_session: Session
) -> None:
    a = _session(db_session, name="A", key="a")
    b = _session(db_session, name="B", key="b")
    other = _session(db_session, model=AIModel.CLAUDE_SONNET_5_5.value, name="C", key="c")
    archived = _session(db_session, name="D", key="d")
    service.update_session_status(db_session, archived.id, service.SessionStatus.STOPPED)
    service.archive_session(db_session, archived.id)

    resp = client.post(
        "/api/v1/paper-trading/models/migrate",
        json={"from_model": RETIRED, "to_model": TARGET},
    )
    assert resp.status_code == 200
    assert set(resp.json()["migrated_session_ids"]) == {str(a.id), str(b.id)}
    db_session.expire_all()
    assert service.get_session(db_session, a.id).model == TARGET
    assert service.get_session(db_session, b.id).model == TARGET
    assert service.get_session(db_session, other.id).model == AIModel.CLAUDE_SONNET_5_5.value
    assert service.get_session(db_session, archived.id).model == RETIRED


def test_bulk_migrate_nothing_to_do_and_invalid_targets(
    client: TestClient, db_session: Session
) -> None:
    resp = client.post(
        "/api/v1/paper-trading/models/migrate",
        json={"from_model": RETIRED, "to_model": TARGET},
    )
    assert resp.status_code == 200
    assert resp.json()["migrated_session_ids"] == []
    for body in (
        {"from_model": TARGET, "to_model": RETIRED},
        {"from_model": TARGET, "to_model": TARGET},
        {"from_model": "gpt-9-x", "to_model": TARGET},
    ):
        assert client.post("/api/v1/paper-trading/models/migrate", json=body).status_code == 422
