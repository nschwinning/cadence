"""Change an orchestrator's AI model and migrate orchestrators off a retired model."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from cadence.bot_orchestrator import runs as orchestrator_runs
from cadence.bot_orchestrator import service as orchestrator_service
from cadence.bot_orchestrator.constants import OrchestratorTrigger
from cadence.bot_orchestrator.models import BotOrchestrator, BotOrchestratorRun
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import AIModel, Benchmark
from cadence.portfolios import service as portfolios_service

RETIRED = AIModel.GPT_5_MINI.value
TARGET = AIModel.GPT_6_LUNA.value
_BASE = "/api/v1/bot-orchestrators"
_MIGRATE = "/api/v1/paper-trading/models/migrate"


def _orchestrator(db: Session, *, model: str = RETIRED, label: str = "O") -> BotOrchestrator:
    row = orchestrator_service.create_orchestrator(db, label=label, capital=10_000.0)
    row.model = model  # creation refuses retired models; legacy rows still carry one
    db.flush()
    return row


def _archive(db: Session, row: BotOrchestrator) -> None:
    orchestrator_service.stop_orchestrator(db, row.id)
    orchestrator_service.archive_orchestrator(db, row.id)


def test_change_model_moves_the_orchestrator_and_keeps_past_runs(
    client: TestClient, db_session: Session
) -> None:
    row = _orchestrator(db_session)
    run = orchestrator_runs.queue_run(db_session, row, OrchestratorTrigger.MANUAL)
    run.model = RETIRED
    db_session.flush()

    resp = client.put(f"{_BASE}/{row.id}/model", json={"model": TARGET})

    assert resp.status_code == 200
    assert resp.json()["model"] == TARGET
    db_session.expire_all()
    assert orchestrator_service.get_orchestrator(db_session, row.id).model == TARGET
    assert db_session.get(BotOrchestratorRun, run.id).model == RETIRED
    # Changing the model starts no run.
    assert db_session.query(BotOrchestratorRun).filter_by(orchestrator_id=row.id).count() == 1


def test_change_model_to_retired_or_unknown_is_422_and_unchanged(
    client: TestClient, db_session: Session
) -> None:
    row = _orchestrator(db_session, model=TARGET)
    for model in (RETIRED, "gpt-9-x"):
        assert client.put(f"{_BASE}/{row.id}/model", json={"model": model}).status_code == 422
    db_session.expire_all()
    assert orchestrator_service.get_orchestrator(db_session, row.id).model == TARGET


def test_change_model_archived_is_409(client: TestClient, db_session: Session) -> None:
    row = _orchestrator(db_session)
    _archive(db_session, row)

    resp = client.put(f"{_BASE}/{row.id}/model", json={"model": TARGET})

    assert resp.status_code == 409
    db_session.expire_all()
    assert orchestrator_service.get_orchestrator(db_session, row.id).model == RETIRED


def test_change_model_unknown_orchestrator_is_404(client: TestClient) -> None:
    resp = client.put(f"{_BASE}/{uuid.uuid4()}/model", json={"model": TARGET})
    assert resp.status_code == 404


def test_migrate_moves_sessions_and_orchestrators_together(
    client: TestClient, db_session: Session
) -> None:
    portfolio = portfolios_service.create_portfolio(db_session, name="P", stocks=["AAPL"])
    session = paper_service.create_session(
        db_session,
        portfolio_id=portfolio.id,
        strategy_key="k",
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
        model=RETIRED,
    )
    on_retired = _orchestrator(db_session, label="A")
    other_model = _orchestrator(db_session, model=AIModel.CLAUDE_SONNET_5_5.value, label="B")
    archived = _orchestrator(db_session, label="C")
    _archive(db_session, archived)

    resp = client.post(_MIGRATE, json={"from_model": RETIRED, "to_model": TARGET})

    assert resp.status_code == 200
    body = resp.json()
    assert body["migrated_session_ids"] == [str(session.id)]
    assert body["migrated_orchestrator_ids"] == [str(on_retired.id)]
    db_session.expire_all()
    assert paper_service.get_session(db_session, session.id).model == TARGET
    assert orchestrator_service.get_orchestrator(db_session, on_retired.id).model == TARGET
    assert (
        orchestrator_service.get_orchestrator(db_session, other_model.id).model
        == AIModel.CLAUDE_SONNET_5_5.value
    )
    assert orchestrator_service.get_orchestrator(db_session, archived.id).model == RETIRED


def test_migrate_with_only_an_orchestrator_still_moves_it(
    client: TestClient, db_session: Session
) -> None:
    row = _orchestrator(db_session)

    body = client.post(_MIGRATE, json={"from_model": RETIRED, "to_model": TARGET}).json()

    assert body["migrated_session_ids"] == []
    assert body["migrated_orchestrator_ids"] == [str(row.id)]


def test_migrate_with_an_invalid_target_changes_nothing(
    client: TestClient, db_session: Session
) -> None:
    row = _orchestrator(db_session)

    resp = client.post(_MIGRATE, json={"from_model": RETIRED, "to_model": RETIRED})

    assert resp.status_code == 422
    db_session.expire_all()
    assert orchestrator_service.get_orchestrator(db_session, row.id).model == RETIRED
