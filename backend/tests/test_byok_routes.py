"""Routes use the keys of the object's owner, refuse actions without keys, degrade reads."""

from __future__ import annotations

import uuid

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.fakes import FakeClients, FakeUniverseEvaluationAgent
from tests.test_auth import auth_on  # noqa: F401  (fixture)
from tests.test_user_ownership import (  # noqa: F401  (fixtures)
    _admin,
    _alice,
    _bob,
    _SameTransaction,
    alice_data,
    asset,
    users,
)

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.assets import service as assets_service
from cadence.assets.category import UniverseKey
from cadence.assets.models import Asset
from cadence.assets.universe_agent import UniverseEvaluationOutput, UniverseSummary
from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.credentials import service as credentials
from cadence.credentials.constants import Provider, VerifyStatus
from cadence.credentials.context import current_run_keys
from cadence.credentials.service import AlpacaKeys, KeySet
from cadence.orders.models import BrokerOrder
from cadence.portfolios.models import Portfolio
from cadence.strategy_bots.models import BotSession


def _alpaca_only(owner: uuid.UUID) -> KeySet:
    return KeySet(owner=owner, alpaca=AlpacaKeys(key_id="PK", secret="s"))


def test_build_without_the_model_providers_key_writes_nothing(
    client: TestClient, db_session: Session, fake_clients: FakeClients
) -> None:
    fake_clients.keys[LEGACY_OWNER_ID] = _alpaca_only(LEGACY_OWNER_ID)
    before = db_session.execute(select(func.count()).select_from(AIPortfolioEvent)).scalar()

    resp = client.post(
        "/api/v1/ai-portfolio/build",
        json={"allocated_capital": 100000, "model": "gpt-5.6-luna"},
    )

    assert resp.status_code == 409
    assert resp.json()["missing"] == ["openai"]
    after = db_session.execute(select(func.count()).select_from(AIPortfolioEvent)).scalar()
    assert after == before
    assert db_session.execute(select(func.count()).select_from(Portfolio)).scalar() == 0


def test_bot_deploy_without_alpaca_keys_is_refused(
    client: TestClient, db_session: Session, fake_clients: FakeClients
) -> None:
    fake_clients.keys[LEGACY_OWNER_ID] = KeySet(owner=LEGACY_OWNER_ID)

    resp = client.post(
        "/api/v1/bots/sessions",
        json={
            "strategy_key": "ma_crossover",
            "tickers": ["AAPL"],
            "initial_capital": 1000,
            "benchmark": "SP500",
            "strategy_params": {"fast_period": 2, "slow_period": 3},
        },
    )

    assert resp.status_code == 409
    assert resp.json()["missing"] == ["alpaca"]
    assert db_session.execute(select(func.count()).select_from(BotSession)).scalar() == 0


def test_admin_reads_another_users_session_through_the_owners_broker(
    client: TestClient,
    fake_clients: FakeClients,
    users: dict[str, uuid.UUID],  # noqa: F811
    alice_data: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    alice_broker, admin_broker = StubBroker(), StubBroker()
    fake_clients.brokers[users["alice"]] = alice_broker
    fake_clients.brokers[users["root"]] = admin_broker
    session_id = alice_data["session_id"]

    resp = client.get(f"/api/v1/paper-trading/sessions/{session_id}/kpis", headers=_admin())

    assert resp.status_code == 200
    assert users["alice"] in fake_clients.broker_calls
    assert users["root"] not in fake_clients.broker_calls


def test_reads_degrade_when_the_owner_has_no_keys(
    client: TestClient,
    fake_clients: FakeClients,
    users: dict[str, uuid.UUID],  # noqa: F811
    alice_data: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    fake_clients.keys[users["alice"]] = KeySet(owner=users["alice"])
    session_id = alice_data["session_id"]

    kpis = client.get(f"/api/v1/paper-trading/sessions/{session_id}/kpis", headers=_alice())
    listing = client.get("/api/v1/paper-trading/sessions", headers=_alice())
    overview = client.get(
        "/api/v1/dashboard/overview", params={"range": "1M"}, headers=_alice()
    )

    assert (kpis.status_code, listing.status_code, overview.status_code) == (200, 200, 200)
    # An action on the same session needs the keys.
    reconcile = client.post(
        f"/api/v1/paper-trading/sessions/{session_id}/reconcile", headers=_alice()
    )
    assert reconcile.status_code == 409


def test_stopping_a_bot_needs_the_owners_alpaca_keys(
    client: TestClient,
    fake_clients: FakeClients,
    users: dict[str, uuid.UUID],  # noqa: F811
    alice_data: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    fake_clients.keys[users["alice"]] = KeySet(owner=users["alice"])
    resp = client.post(f"/api/v1/bots/sessions/{alice_data['bot_id']}/stop", headers=_alice())
    assert resp.status_code == 409


def test_universe_evaluation_runs_on_the_platform_key_set(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", Fernet.generate_key().decode())
    credentials.save_entry(
        db_session,
        credentials.PLATFORM,
        Provider.OPENAI,
        {"api_key": "sk-platform-key"},
        verifier=lambda provider, payload: VerifyStatus.VERIFIED,
    )
    seen: list[KeySet | None] = []

    class _Agent(FakeUniverseEvaluationAgent):
        def evaluate(self, summary: UniverseSummary) -> UniverseEvaluationOutput:
            seen.append(current_run_keys())
            return super().evaluate(summary)

    asset_row = Asset(
        ticker="AAPL",
        name="Apple",
        sector="technology",
        category="stock",
        currency="USD",
        is_eligible=True,
        criteria_results=[],
    )
    db_session.add(asset_row)
    db_session.flush()

    assets_service.generate_evaluation(db_session, _Agent(), UniverseKey.SP500, [asset_row])

    assert len(seen) == 1 and seen[0] is not None
    assert seen[0].is_platform
    assert seen[0].openai is not None and seen[0].openai.api_key == "sk-platform-key"


# Scheduled jobs per owner --------------------------------------------------------------
_CRON_JOBS = [
    "/api/v1/ai-portfolio/rebalance-daily",
    "/api/v1/ai-portfolio/rebalance-crypto-daily",
    "/api/v1/ai-portfolio/reconcile-daily",
    "/api/v1/ai-portfolio/snapshot-daily",
    "/api/v1/ai-portfolio/scan-stop-losses",
    "/api/v1/bots/tick",
    "/api/v1/bots/snapshot-daily",
    "/api/v1/bot-orchestrators/run-due",
    "/api/v1/savings-plans/book-due",
]


@pytest.fixture
def bob_data(
    db_session: Session,
    users: dict[str, uuid.UUID],  # noqa: F811
    alice_data: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    """Bob owns an active AI session, a bot and an orchestrator too."""
    from cadence.bot_orchestrator import service as orchestrator_service
    from cadence.paper_trading.models import PaperTradingSession
    from cadence.portfolios import service as portfolios_service
    from cadence.savings_plans import service as savings_service
    from cadence.savings_plans.constants import SavingsPlanFrequency
    from cadence.savings_plans.schedule import SavingsPlanTerms, today_et
    from cadence.strategy_bots import service as bot_service

    owner = users["bob"]
    portfolio = portfolios_service.create_portfolio(
        db_session, name="Bob P", stocks=["AAPL"], owner_user_id=owner
    )
    bob_session = PaperTradingSession(
        portfolio_id=portfolio.id,
        strategy_key="ai_buy_hold",
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        model="gpt-5-mini",
        status="active",
        schedule_mode="DAILY_REBALANCING",
    )
    db_session.add(bob_session)
    db_session.flush()
    savings_service.add_plan(
        db_session,
        bob_session,
        SavingsPlanTerms(amount=50.0, frequency=SavingsPlanFrequency.WEEKLY, weekday=0),
        today=today_et(),
    )
    # Enrol Alice's session in daily rebalancing too, so the rebalance jobs see both,
    # and make both savings plans due today.
    alice_session = db_session.get(PaperTradingSession, alice_data["session_id"])
    assert alice_session is not None
    alice_session.schedule_mode = "DAILY_REBALANCING"
    for row in (alice_session, bob_session):
        plan = savings_service.get_plan_or_none(db_session, row.id)
        assert plan is not None
        plan.next_payment_date = today_et()
    bot_service.create_bot_session(
        db_session,
        strategy_key="ma_crossover",
        tickers=["AAPL"],
        initial_capital=10_000.0,
        benchmark="SP500",
        strategy_params={"fast_period": 2, "slow_period": 3},
        owner_user_id=owner,
    )
    orchestrator_service.create_orchestrator(
        db_session, label="Bob O", capital=10_000.0, owner_user_id=owner
    )
    db_session.flush()


@pytest.mark.usefixtures("bob_data")
@pytest.mark.parametrize("path", _CRON_JOBS)
def test_cron_jobs_run_each_owner_on_their_own_keys(
    client: TestClient,
    fake_clients: FakeClients,
    users: dict[str, uuid.UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "cron-secret")
    fake_clients.keys[users["bob"]] = KeySet(owner=users["bob"])  # Bob has no keys
    # Keep the background jobs from running (they would need the AI).
    from cadence.api.routers.ai_portfolio import get_ai_job_runner
    from cadence.bot_orchestrator.background import get_orchestrator_job_runner

    class _NoRun:
        def start_rebalance(self, *args: object, **kwargs: object) -> tuple[object, bool]:
            return object(), True

        def submit(self, *args: object, **kwargs: object) -> None:
            return None

    from cadence.api.app import app

    app.dependency_overrides[get_ai_job_runner] = _NoRun
    app.dependency_overrides[get_orchestrator_job_runner] = _NoRun

    resp = client.post(path, headers={"X-Cron-Token": "cron-secret"})

    assert resp.status_code == 200, resp.text
    skipped = resp.json()["skipped_owners"]
    assert [entry["owner_id"] for entry in skipped] == [str(users["bob"])]
    assert "Alpaca" in skipped[0]["reason"]
    assert users["bob"] not in fake_clients.broker_calls
    assert users["alice"] in fake_clients.broker_calls


# Account page: the caller's own account ----------------------------------------------
def test_admin_without_keys_sees_the_broker_unavailable(
    client: TestClient, fake_clients: FakeClients
) -> None:
    fake_clients.keys[LEGACY_OWNER_ID] = KeySet(owner=LEGACY_OWNER_ID)
    body = client.get("/api/v1/account").json()
    assert (body["broker_available"], body["reason"]) == (False, "missing Alpaca keys")


def test_other_users_holdings_do_not_count_for_the_admin(
    client: TestClient,
    db_session: Session,
    fake_clients: FakeClients,
    users: dict[str, uuid.UUID],  # noqa: F811
    alice_data: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    from cadence.paper_trading.models import SessionPosition

    # Alice holds 5 AAPL in her portfolio; the admin's own account holds 5 AAPL too.
    db_session.add(
        SessionPosition(
            session_id=alice_data["session_id"], ticker="AAPL", quantity=5, avg_cost=100
        )
    )
    db_session.flush()
    admin_broker = StubBroker()
    admin_broker.buy("AAPL", 5)
    fake_clients.brokers[users["root"]] = admin_broker

    body = client.get("/api/v1/account", headers=_admin()).json()

    [row] = [p for p in body["positions"] if p["symbol"] == "AAPL"]
    assert (row["status"], row["orphan_quantity"]) == ("orphan", 5)
    assert users["alice"] not in fake_clients.broker_calls


def test_two_users_see_their_own_accounts(
    client: TestClient,
    fake_clients: FakeClients,
    users: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    alice_broker, bob_broker = StubBroker(), StubBroker()
    alice_broker.buy("AAPL", 3)
    bob_broker.buy("MSFT", 7)
    fake_clients.brokers[users["alice"]] = alice_broker
    fake_clients.brokers[users["bob"]] = bob_broker

    alice = client.get("/api/v1/account", headers=_alice()).json()
    bob = client.get("/api/v1/account", headers=_bob()).json()

    assert [(p["symbol"], p["broker_quantity"]) for p in alice["positions"]] == [("AAPL", 3)]
    assert [(p["symbol"], p["broker_quantity"]) for p in bob["positions"]] == [("MSFT", 7)]


def test_trader_flattens_on_their_own_account(
    client: TestClient,
    db_session: Session,
    fake_clients: FakeClients,
    users: dict[str, uuid.UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cadence.orders import journal

    monkeypatch.setattr(journal, "session_factory", lambda: _SameTransaction(db_session))
    alice_broker = StubBroker()
    alice_broker.buy("AAPL", 3)
    fake_clients.brokers[users["alice"]] = alice_broker

    resp = client.post("/api/v1/account/flatten-orphans", json={}, headers=_alice())

    assert resp.status_code == 200, resp.text
    assert [o["result"] for o in resp.json()["outcomes"]] == ["sold"]
    assert alice_broker.get_positions() == []
    assert users["root"] not in fake_clients.broker_calls
    [row] = db_session.execute(select(BrokerOrder)).scalars()
    assert row.account_user_id == users["alice"]


def test_the_admin_account_endpoint_is_gone(client: TestClient) -> None:
    assert client.get("/api/v1/admin/account", headers=_admin()).status_code == 404
