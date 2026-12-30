"""Shared pytest fixtures.

Tests run against a dedicated Postgres database (``TEST_DATABASE_URL``), never
the development/production ``DATABASE_URL``. The test database is created on
demand and its schema is built from the ORM models at session start. Each test
runs inside an outer transaction that is rolled back afterwards, so the test
database stays empty between tests.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

# Import every model module so ``Base.metadata`` is fully populated before we
# create the schema on the test database.
from tests.fakes import FakeClients, FakeFundamentalsProvider

from cadence import environment
from cadence.ai_portfolio import models as _ai_portfolio_models  # noqa: F401
from cadence.api import app as app_module
from cadence.api.app import app
from cadence.api.keys import (
    get_broker,
    get_key_resolver,
    get_market_data,
    get_notifier,
    get_platform_broker,
)
from cadence.api.routers.assets import get_fundamentals_provider
from cadence.assets import models as _assets_models
from cadence.assets.category import AssetCategory, AssetList
from cadence.assets.fundamentals import FundamentalsProvider
from cadence.backtests import models as _backtests_models  # noqa: F401
from cadence.bot_orchestrator import models as _bot_orchestrator_models  # noqa: F401
from cadence.broker import Broker
from cadence.broker import alpaca as alpaca_module
from cadence.broker.stub import StubBroker
from cadence.broker_account import models as _broker_account_models  # noqa: F401
from cadence.config import settings
from cadence.credentials import models as _credentials_models  # noqa: F401
from cadence.database import Base, SessionLocal, get_db
from cadence.news_sentiment import news as news_module
from cadence.notify.null import NullNotifier
from cadence.orders import journal as order_journal
from cadence.orders import models as _orders_models  # noqa: F401
from cadence.paper_trading import models as _paper_trading_models  # noqa: F401
from cadence.platform_settings import models as _platform_settings_models  # noqa: F401
from cadence.portfolios import models as _portfolios_models  # noqa: F401
from cadence.price_ml import models as _price_ml_models  # noqa: F401
from cadence.recommendations import models as _recommendations_models  # noqa: F401
from cadence.savings_plans import models as _savings_plans_models  # noqa: F401
from cadence.strategy_bots import models as _strategy_bots_models  # noqa: F401
from cadence.strategy_bots.market_data import StubMarketData
from cadence.technical_indicators import models as _technical_indicator_models  # noqa: F401
from cadence.universe import models as _universe_models  # noqa: F401
from cadence.watchlist import models as _watchlist_models  # noqa: F401


@event.listens_for(Session, "before_flush")
def _put_new_assets_on_a_list(session: Session, *_: object) -> None:
    """Let tests that do not care about lists create an asset without naming one."""
    for asset in session.new:
        if isinstance(asset, _assets_models.Asset) and not asset.lists:
            is_crypto = asset.category == AssetCategory.CRYPTO.value
            asset_list = AssetList.CRYPTO if is_crypto else AssetList.SP500
            asset.lists.append(_assets_models.AssetListEntry(list=asset_list.value))


def _ensure_database_exists(url: str) -> None:
    """Create the target database if it does not already exist.

    Connects to the server's ``postgres`` maintenance database with AUTOCOMMIT
    (``CREATE DATABASE`` cannot run inside a transaction) and creates the test
    database when missing.
    """
    target = make_url(url)
    db_name = target.database
    if not db_name:  # pragma: no cover - misconfiguration guard
        raise RuntimeError("TEST_DATABASE_URL must include a database name")

    admin_url = target.set(database="postgres")
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": db_name},
            ).scalar()
            if not exists:
                # db_name comes from trusted config, not user input.
                conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    finally:
        admin_engine.dispose()


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    """Session-scoped engine bound to the provisioned test database.

    Also rebinds the app's shared ``SessionLocal`` to this engine for the test run,
    so code that opens its own session — the startup orphan sweeps the TestClient
    lifespan runs, and background job runners — uses the test database instead of
    the development ``DATABASE_URL``.
    """
    _ensure_database_exists(settings.TEST_DATABASE_URL)
    engine = create_engine(
        settings.TEST_DATABASE_URL, echo=False, pool_pre_ping=True
    )
    Base.metadata.create_all(engine)
    _ensure_legacy_owner(engine)
    original_bind = SessionLocal.kw.get("bind")
    SessionLocal.configure(bind=engine)
    try:
        yield engine
    finally:
        SessionLocal.configure(bind=original_bind)
        engine.dispose()


def _ensure_legacy_owner(engine: Engine) -> None:
    """Create the legacy owner (the migration's seed) once; owned rows default to it."""
    from cadence.accounts.models import LEGACY_OWNER_ID, User

    with Session(engine) as session:
        if session.get(User, LEGACY_OWNER_ID) is None:
            session.add(User(id=LEGACY_OWNER_ID, is_legacy_owner=True))
            session.commit()


def _seed_rebalance_prompt(session: Session) -> None:
    """Seed the active rebalance prompt, mirroring production's migration seed.

    In production the ``rebalance_prompt`` table always holds version 1 (seeded by
    migration); the test schema is built from the ORM models with no migrations, so
    seed it here for every DB-backed test. Seeded inside the test's rolled-back
    transaction. Tests exercising the empty-table path clear it explicitly.
    """
    from cadence.ai_portfolio.constants import PromptKind
    from cadence.ai_portfolio.models import RebalancePrompt

    session.add(
        RebalancePrompt(
            kind=PromptKind.REBALANCE.value,
            version=1,
            instructions=(
                "Rebalance instructions (test seed). "
                "caps: {max_new_assets}/{max_web_searches}"
            ),
            input_template=(
                "Rebalance {risk_profile} portfolio.\n"
                "Holdings:\n{holdings_json}\n"
                "Account:\n{account_json}\n"
                "Candidates:\n{candidates_json}\n"
            ),
        )
    )
    session.add(
        RebalancePrompt(
            kind=PromptKind.CRYPTO_REBALANCE.value,
            version=1,
            instructions=(
                "Crypto-only rebalance instructions (test seed). "
                "caps: {max_new_assets}/{max_web_searches}"
            ),
            input_template=(
                "Rebalance {risk_profile} crypto sleeve.\n"
                "Holdings:\n{holdings_json}\n"
                "Account:\n{account_json}\n"
                "Candidates:\n{candidates_json}\n"
            ),
        )
    )
    session.flush()


class _NullJournalSession:
    """Stand-in journal session for tests without a database: every write is dropped."""

    def add(self, *_args: object) -> None:
        return None

    def execute(self, *_args: object, **_kwargs: object) -> None:
        return None

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _offline_news(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never call Alpaca News from tests, even with real keys in a local ``.env``."""
    monkeypatch.setattr(
        news_module.AlpacaNewsSource, "fetch_news", lambda self, *args, **kwargs: []
    )


@pytest.fixture(autouse=True)
def _auth_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Existing API tests run without tokens; the auth tests switch it back on."""
    monkeypatch.setattr(settings, "AUTH_ENABLED", False)


@pytest.fixture(autouse=True)
def _no_startup_key_import(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's startup key check/import commits outside the test's transaction: skip it.

    It is tested directly (``tests/test_credentials_import.py``).
    """
    monkeypatch.setattr(app_module, "prepare_credentials", lambda: None)


@pytest.fixture(autouse=True)
def _fresh_broker_outage_state() -> Iterator[None]:
    """Forget recorded broker outages so one test's failure never fast-fails another."""
    alpaca_module.reset_outage_state()
    yield
    alpaca_module.reset_outage_state()


@pytest.fixture(autouse=True)
def _fresh_environment_cache() -> Iterator[None]:
    """Forget cached account-mode probes so no test sees another's result."""
    environment.reset_cache()
    yield
    environment.reset_cache()


@pytest.fixture(autouse=True)
def _clean_order_journal(request: pytest.FixtureRequest) -> Iterator[None]:
    """Empty the order journal (and crashed-tick records) after every DB-backed test.

    The journal — like the record of a crashed bot tick — commits through its own
    sessions (so it survives the caller's rollback), which puts its rows outside the
    test's rolled-back transaction. Autouse
    fixtures are set up first and torn down last, so this runs after ``db_session`` has
    released any row lock it held on a journal row.
    """
    if "db_session" not in request.fixturenames:
        # No database in this test: journal writes go nowhere, so broker-only unit
        # tests (e.g. the AI executor) still exercise the gateway and its guard.
        monkeypatch: pytest.MonkeyPatch = request.getfixturevalue("monkeypatch")
        monkeypatch.setattr(order_journal, "session_factory", _NullJournalSession)
        yield
        return
    engine: Engine = request.getfixturevalue("test_engine")
    yield
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM broker_orders"))
        conn.execute(text("DELETE FROM bot_tick_runs"))


@pytest.fixture
def db_session(test_engine: Engine) -> Iterator[Session]:
    """A session bound to a rolled-back outer transaction (savepoint mode)."""
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    _seed_rebalance_prompt(session)
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    """TestClient whose ``get_db`` yields the transactional session.

    The brokerage is stubbed by default (offline, deterministic) so add-time
    tradability lookups succeed without Alpaca credentials. Tests that need a
    different broker (e.g. an unconfigured one that 503s) override
    ``get_broker`` themselves.
    """

    def override_get_db() -> Iterator[Session]:
        yield db_session

    def override_get_broker() -> Broker:
        return StubBroker()

    def override_get_fundamentals_provider() -> FundamentalsProvider:
        # Offline by default: add-time stock fundamentals never hit SEC EDGAR.
        return FakeFundamentalsProvider()

    # Every owner (and the platform) has a full fake key set and a stub broker, unless
    # a test says otherwise through ``fake_clients``. A test that overrides
    # ``get_broker`` / ``get_market_data`` / ``get_notifier`` swaps that client for
    # every owner.
    clients = FakeClients()
    clients.default_broker = lambda: app.dependency_overrides.get(
        get_broker, override_get_broker
    )()
    clients.default_market_data = lambda: app.dependency_overrides.get(
        get_market_data, StubMarketData
    )()
    clients.default_notifier = lambda: app.dependency_overrides.get(
        get_notifier, NullNotifier
    )()
    _current_clients[0] = clients

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_broker] = override_get_broker
    app.dependency_overrides[get_platform_broker] = override_get_broker
    app.dependency_overrides[get_key_resolver] = lambda: clients.resolver(db_session)
    app.dependency_overrides[get_fundamentals_provider] = (
        override_get_fundamentals_provider
    )
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


_current_clients: list[FakeClients] = [FakeClients()]


@pytest.fixture
def fake_clients(client: TestClient) -> FakeClients:
    """The per-owner fakes behind every provider client (see :class:`FakeClients`).

    Drops the blanket stub-broker overrides so the caller's and the platform's brokers
    also resolve through the fakes (per owner).
    """
    clients = _current_clients[0]
    app.dependency_overrides.pop(get_broker, None)
    app.dependency_overrides.pop(get_platform_broker, None)
    clients.default_broker = StubBroker
    return clients
