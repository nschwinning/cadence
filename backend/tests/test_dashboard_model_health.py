"""Dashboard Health data for retired models: the recommender model and orchestrators."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from cadence.accounts.service import Account, current_account
from cadence.api.app import app
from cadence.bot_orchestrator import service as orchestrator_service
from cadence.config import settings
from cadence.paper_trading.constants import AIModel
from cadence.platform_settings import service as platform_settings

RETIRED = AIModel.GPT_5_MINI.value
TARGET = AIModel.GPT_6_LUNA.value
_OVERVIEW = "/api/v1/dashboard/overview?range=1M"
_MIGRATE = "/api/v1/paper-trading/models/migrate"


@pytest.fixture
def env_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RECOMMENDER_MODEL", RETIRED)


def _automation(client: TestClient) -> dict[str, object]:
    body: dict[str, object] = client.get(_OVERVIEW).json()["automation"]
    return body


def _orchestrator(db: Session, label: str, model: str = RETIRED):
    row = orchestrator_service.create_orchestrator(db, label=label, capital=10_000.0)
    row.model = model
    db.flush()
    return row


def test_admin_sees_a_retired_recommender_model(client: TestClient, env_model: None) -> None:
    assert _automation(client)["recommender_model_retired"] == {"model": RETIRED}


def test_healthy_recommender_model_reports_nothing(
    client: TestClient, db_session: Session, env_model: None
) -> None:
    platform_settings.set_recommender_model(db_session, TARGET, updated_by=None)

    assert _automation(client)["recommender_model_retired"] is None


def test_non_admin_gets_no_recommender_information(client: TestClient, env_model: None) -> None:
    app.dependency_overrides[current_account] = lambda: Account(
        user_id=uuid.uuid4(), username="trader", is_admin=False
    )

    assert _automation(client)["recommender_model_retired"] is None


def test_retired_orchestrator_is_listed_then_drops_after_migrate(
    client: TestClient, db_session: Session
) -> None:
    row = _orchestrator(db_session, "Core")
    _orchestrator(db_session, "Fine", model=TARGET)

    listed = _automation(client)["retired_model_sessions"]
    assert listed == [
        {"id": str(row.id), "display_name": "Core", "model": RETIRED, "kind": "orchestrator"}
    ]

    assert client.post(_MIGRATE, json={"from_model": RETIRED, "to_model": TARGET}).status_code == 200
    assert _automation(client)["retired_model_sessions"] == []


def test_archived_orchestrator_is_not_listed(client: TestClient, db_session: Session) -> None:
    row = _orchestrator(db_session, "Old")
    orchestrator_service.stop_orchestrator(db_session, row.id)
    orchestrator_service.archive_orchestrator(db_session, row.id)

    assert _automation(client)["retired_model_sessions"] == []
