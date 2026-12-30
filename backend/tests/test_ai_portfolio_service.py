"""Service tests for the AI-portfolio build and rebalance flows (stub broker).

Builds and rebalances now operate over the full asset universe with bounded
discovery, so these tests seed a universe first and inject a fake market-data
provider for discovery-adds. No network is touched.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from agents.exceptions import MaxTurnsExceeded
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.fakes import (
    FakeAIPortfolioAgent,
    FakeMarketDataProvider,
    RecordingNotifier,
)

from cadence.ai_portfolio import service, snapshots, stop_loss
from cadence.ai_portfolio.agent import (
    AIPortfolioBuildResult,
    AIPortfolioStock,
    AIRebalanceResult,
    AITargetAllocation,
)
from cadence.ai_portfolio.constants import (
    FUNDAMENTALS_PROMPT_VERSION,
    TREND_PROMPT_VERSION,
    EventStatus,
    EventType,
    PromptKind,
)
from cadence.ai_portfolio.errors import (
    AIPortfolioValidationError,
    RebalancePromptNotFoundError,
    SessionNotEligibleError,
)
from cadence.ai_portfolio.executor import ChurnControl
from cadence.ai_portfolio.flows import rebalance
from cadence.ai_portfolio.models import AIPortfolioEvent, RebalancePrompt
from cadence.ai_portfolio.service import AIBuildParams
from cadence.assets import service as assets_service
from cadence.assets.category import UNIVERSE_LISTS, AssetCategory, AssetList, UniverseKey
from cadence.assets.fundamentals import FundamentalsStatus
from cadence.assets.market_data import AssetInfo, HistoryBar
from cadence.assets.models import Asset, AssetFundamentals
from cadence.broker.models import (
    AssetClass,
    OrderSide,
    OrderStatus,
    OrderType,
    Quote,
    TimeInForce,
)
from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import (
    STOP_LOSS_RUN_TRIGGER,
    STOP_LOSS_SIGNAL_TYPE,
    Benchmark,
    ScheduleMode,
    SessionStatus,
)
from cadence.paper_trading.models import (
    BenchmarkPrice,
    PaperTrade,
    PaperTradingSession,
    SessionDailyRunSnapshot,
    SessionValueSnapshot,
    StopLossQuarantine,
)
from cadence.platform_settings.service import set_universe_target
from cadence.portfolios import service as portfolios_service
from cadence.technical_indicators.models import TechnicalIndicator


class _ClosedBroker(StubBroker):
    def is_market_open(self) -> bool:
        return False


class _RecordingBroker(StubBroker):
    """StubBroker that records the ``asset_class`` used for each buy."""

    def __init__(self) -> None:
        super().__init__()
        self.buy_classes: dict[str, AssetClass] = {}

    def buy(
        self,
        symbol: str,
        quantity: float,
        order_type: OrderType = OrderType.MARKET,
        limit_price: float | None = None,
        time_in_force: TimeInForce = TimeInForce.DAY,
        asset_class: AssetClass = AssetClass.EQUITY,
        client_order_id: str | None = None,
    ):  # type: ignore[override]
        self.buy_classes[symbol] = asset_class
        return super().buy(
            symbol, quantity, order_type, limit_price, time_in_force, asset_class,
            client_order_id=client_order_id,
        )


class _StopLossBroker(StubBroker):
    """StubBroker whose scan quotes and market status are controllable.

    ``overrides`` maps a ticker to the price the batched ``get_quotes`` should
    report for it (a ``None`` value yields a price-less quote so the scan skips it,
    simulating a missing quote); tickers absent from the map keep the deterministic
    stub price. ``market_open`` drives the equity market-status guard.
    """

    def __init__(
        self,
        *,
        overrides: dict[str, float | None] | None = None,
        market_open: bool = True,
        initial_cash: float = 1_000_000.0,
    ) -> None:
        super().__init__(initial_cash=initial_cash)
        self._overrides = overrides or {}
        self._market_open = market_open

    def set_overrides(self, overrides: dict[str, float | None]) -> None:
        self._overrides = overrides

    def set_market_open(self, is_open: bool) -> None:
        self._market_open = is_open

    def is_market_open(self) -> bool:
        return self._market_open

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        result: dict[str, Quote] = {}
        for symbol in symbols:
            if symbol in self._overrides:
                price = self._overrides[symbol]
                result[symbol] = Quote(
                    symbol=symbol,
                    bid=price,
                    ask=price,
                    last=price,
                    volume=1_000,
                    timestamp=datetime.now(UTC),
                )
            else:
                result[symbol] = self.get_quote(symbol)
        return result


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
        fx_rates={"USD": 0.9},
    )


def _provider() -> FakeMarketDataProvider:
    """A market-data provider yielding one eligible-by-default asset profile."""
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


def _seed_universe(db_session: Session, *tickers: str) -> FakeMarketDataProvider:
    """Add the given tickers to the universe; return the provider used."""
    provider = _provider()
    for ticker in tickers:
        assets_service.add_asset(db_session, ticker, provider, StubBroker())
    return provider


def _build_result(*tickers: str) -> AIPortfolioBuildResult:
    picks = tickers or ("AAPL", "MSFT")
    weight = round(1.0 / len(picks), 4)
    return AIPortfolioBuildResult(
        portfolio_name="AI Growth",
        stocks=[
            AIPortfolioStock(
                ticker=t,
                company_name=t,
                allocation_pct=weight,
                investment_thesis="strong",
                confidence=0.8,
            )
            for t in picks
        ],
        overall_thesis="tech",
        risk_assessment="concentration",
    )


def _params(**kw: object) -> AIBuildParams:
    base: dict[str, object] = {"allocated_capital": 100_000.0}
    base.update(kw)
    return AIBuildParams(**base)  # type: ignore[arg-type]


def _run_build_and_opening_rebalance(
    db_session: Session,
    event_id: uuid.UUID,
    agent: FakeAIPortfolioAgent,
    broker: object,
    provider: object,
    *,
    crypto_only: bool = False,
) -> AIPortfolioEvent:
    """Build the shell, then run its opening allocation as an explicit rebalance.

    A build now creates only an empty, enrolled shell; the opening allocation is the
    session's first scheduled daily rebalance. Tests that exercise opening-allocation
    behaviour (candidate assembly, trend/fundamentals gating, research, crypto
    routing) drive that first rebalance explicitly here and assert on the returned
    event. The same ``agent`` is reused so its first rebalance derives the opening
    targets from the build picks (``_opening_allocation_from_build``).
    """
    service.run_build_event(db_session, event_id, agent, broker, provider)
    session_id = service.get_event(db_session, event_id).session_id
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, opening.id, agent, broker, provider, crypto_only=crypto_only
    )
    return service.get_event(db_session, opening.id)


# --------------------------------------------------------------------------- #
# Configured-scope helper
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"asset_types": "stocks"}, False),
        ({"asset_types": "crypto"}, True),
        ({"asset_types": "both"}, True),
        ({}, True),  # no persisted scope -> defaults to both
        (None, True),  # legacy row with null metadata -> defaults to both
    ],
)
def test_session_allows_crypto_reads_configured_scope(
    metadata: dict[str, str] | None, expected: bool
) -> None:
    # The helper decides purely from the frozen CONFIGURED scope, never holdings.
    row = PaperTradingSession(session_metadata=metadata)
    assert service.session_allows_crypto(row) is expected


# --------------------------------------------------------------------------- #
# Build
# --------------------------------------------------------------------------- #


def test_create_build_event_rejects_empty_universe(db_session: Session) -> None:
    with pytest.raises(AIPortfolioValidationError):
        service.create_build_event(db_session, _params())


def test_run_build_event_success_creates_portfolio_and_session(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    broker = StubBroker()
    event = service.create_build_event(db_session, _params())

    service.run_build_event(db_session, event.id, agent, broker, provider)

    refreshed = service.get_event(db_session, event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value
    assert refreshed.event_type == EventType.BUILD.value
    assert refreshed.session_id is not None
    assert refreshed.portfolio_id is not None

    # A build now creates only an empty, enrolled shell: it consults no agent and
    # places no opening trades.
    assert agent.rebalance_calls == []

    portfolio = portfolios_service.get_portfolio(db_session, refreshed.portfolio_id)
    assert portfolio.source == "ai_managed"
    assert portfolio.max_allocation_pct == 1.0
    # The shell portfolio holds no picks yet; the first scheduled rebalance populates
    # its end-state once it allocates.
    assert portfolio.stocks == []

    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.strategy_key == "ai_buy_hold"
    # Enrolled in daily rebalancing and starting empty (100% cash).
    assert session_row.schedule_mode == ScheduleMode.DAILY_REBALANCING.value
    assert session_row.status == SessionStatus.ACTIVE.value
    assert "initial_rebalance_event_id" not in (session_row.session_metadata or {})

    # No opening trades, no positions, no runs until the first scheduled rebalance.
    trades = paper_service.get_session_trades(db_session, refreshed.session_id, limit=100)
    assert trades == []
    assert paper_service.list_open_positions(db_session, refreshed.session_id) == []
    assert paper_service.get_session_runs(db_session, refreshed.session_id, limit=10) == []

    # The session starts fully in cash equal to its allocated capital.
    value = paper_service.compute_session_value(
        db_session, session_id=refreshed.session_id, broker=broker
    )
    assert value.cash_value == pytest.approx(session_row.allocated_capital)
    assert value.positions == []


def test_first_rebalance_allocates_empty_session_buy_only(
    db_session: Session,
) -> None:
    # Task 4.1: a freshly built, empty session is allocated by its first scheduled
    # rebalance. The rebalance runs on a fresh, empty ledger: it sizes against the
    # current value = allocated capital (no prior positions, so session value == cash
    # == allocated capital), the agent is shown no holdings yet, and every opening
    # trade is a buy — there is nothing to sell on an empty book. This is exactly how
    # ``execute_rebalance`` already handles an empty ledger; no special-casing of the
    # first allocation.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    broker = StubBroker()  # market open by default
    event = service.create_build_event(
        db_session, _params(allocated_capital=100_000.0)
    )
    service.run_build_event(db_session, event.id, agent, broker, provider)
    session_id = service.get_event(db_session, event.id).session_id

    # The build left the session empty; drive its first scheduled rebalance.
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, provider)

    # The first rebalance saw an empty ledger and sized against the full capital.
    assert agent.rebalance_calls
    assert agent.rebalance_calls[0]["holdings"] == []
    summary = agent.rebalance_calls[0]["account_summary"]
    assert summary["portfolio_value"] == pytest.approx(100_000.0)
    assert summary["cash_available"] == pytest.approx(100_000.0)

    opening_event = service.get_event(db_session, opening.id)
    assert opening_event.status == EventStatus.SUCCEEDED.value
    trades = paper_service.get_session_trades(db_session, session_id, limit=100)
    assert {t.ticker for t in trades} == {"AAPL", "MSFT"}
    # Buy-only: every opening trade is a buy and nothing is sold/closed.
    assert all(t.side == OrderSide.BUY.value for t in trades)
    assert paper_service.get_closed_positions(db_session, session_id, limit=100) == []
    # The allocation records a run referencing the rebalance event that produced it.
    runs = paper_service.get_session_runs(db_session, session_id, limit=10)
    assert len(runs) == 1
    assert runs[0].ai_portfolio_event_id == opening.id


def test_ai_build_params_guardrails_round_trip() -> None:
    # The frozen guardrail config must survive to_payload -> from_payload exactly.
    params = AIBuildParams(
        allocated_capital=50_000.0,
        risk_guardrails_enabled=True,
        max_allocation_pct=0.25,
        max_asset_class_pct=0.6,
        min_positions=5,
        max_invested_pct=0.9,
    )
    restored = AIBuildParams.from_payload(params.to_payload())
    assert restored == params
    assert restored.risk_guardrails_enabled is True
    assert restored.max_allocation_pct == 0.25
    assert restored.max_asset_class_pct == 0.6
    assert restored.min_positions == 5
    assert restored.max_invested_pct == 0.9


def test_ai_build_params_fundamentals_round_trip() -> None:
    # The fundamentals opt-in must survive to_payload -> from_payload, and default off.
    assert AIBuildParams(allocated_capital=1.0).use_fundamentals is False
    params = AIBuildParams(allocated_capital=50_000.0, use_fundamentals=True)
    restored = AIBuildParams.from_payload(params.to_payload())
    assert restored == params
    assert restored.use_fundamentals is True
    # A legacy payload with no key degrades to opted out.
    legacy = AIBuildParams.from_payload({"allocated_capital": 1.0})
    assert legacy.use_fundamentals is False


def test_ai_build_params_watchlist_round_trip() -> None:
    # The watchlist-inclusion opt-in must survive to_payload -> from_payload, default off.
    assert AIBuildParams(allocated_capital=1.0).include_watchlist is False
    params = AIBuildParams(allocated_capital=50_000.0, include_watchlist=True)
    restored = AIBuildParams.from_payload(params.to_payload())
    assert restored == params
    assert restored.include_watchlist is True
    # A legacy payload with no key degrades to opted out.
    legacy = AIBuildParams.from_payload({"allocated_capital": 1.0})
    assert legacy.include_watchlist is False


def test_ai_build_params_churn_round_trip() -> None:
    # The churn-control opt-in and values survive to_payload -> from_payload.
    default = AIBuildParams(allocated_capital=1.0)
    assert default.churn_control_enabled is False
    params = AIBuildParams(
        allocated_capital=50_000.0,
        churn_control_enabled=True,
        churn_min_trade_usd=250.0,
        churn_drift_band_pct=0.03,
        churn_min_holding_days=7,
    )
    assert AIBuildParams.from_payload(params.to_payload()) == params
    # A legacy payload with no keys degrades to opted out with the defaults.
    legacy = AIBuildParams.from_payload({"allocated_capital": 1.0})
    assert legacy.churn_control_enabled is False
    assert (
        legacy.churn_min_trade_usd,
        legacy.churn_drift_band_pct,
        legacy.churn_min_holding_days,
    ) == (100.0, 0.02, 5)


def test_ai_build_params_model_round_trip() -> None:
    # The frozen model must survive to_payload -> from_payload; default = config.
    from cadence.config import settings

    assert AIBuildParams(allocated_capital=1.0).model == settings.AI_PORTFOLIO_MODEL
    params = AIBuildParams(allocated_capital=50_000.0, model="gpt-5.6-luna")
    restored = AIBuildParams.from_payload(params.to_payload())
    assert restored == params
    assert restored.model == "gpt-5.6-luna"
    # A legacy payload with no key degrades to the configured default.
    legacy = AIBuildParams.from_payload({"allocated_capital": 1.0})
    assert legacy.model == settings.AI_PORTFOLIO_MODEL


def test_run_build_event_freezes_guardrails(
    db_session: Session,
) -> None:
    # The build freezes the guardrail config onto the session and portfolio. The
    # advisory caps and the per-asset clamp are applied by the rebalance path when it
    # allocates (covered by ``test_run_rebalance_event_clamps_target_over_cap``); the
    # build shell itself places no trades.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    broker = StubBroker()
    event = service.create_build_event(
        db_session,
        _params(
            allocated_capital=50_000.0,
            risk_guardrails_enabled=True,
            max_allocation_pct=0.25,
            max_asset_class_pct=1.0,
            min_positions=2,
            max_invested_pct=1.0,
        ),
    )

    service.run_build_event(db_session, event.id, agent, broker, provider)

    refreshed = service.get_event(db_session, event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value

    # The build consults no agent and places no trades.
    assert agent.rebalance_calls == []
    assert (
        paper_service.get_session_trades(db_session, refreshed.session_id, limit=100)
        == []
    )

    # The frozen guardrail config is persisted on the session and portfolio.
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.risk_guardrails_enabled is True
    assert session_row.max_allocation_pct == 0.25
    assert session_row.max_asset_class_pct == 1.0
    assert session_row.min_positions == 2
    assert session_row.max_invested_pct == 1.0
    portfolio = portfolios_service.get_portfolio(db_session, refreshed.portfolio_id)
    assert portfolio.max_allocation_pct == 0.25


def test_rebalance_records_min_positions_observation(
    db_session: Session,
) -> None:
    # The AI returns 2 names but the guardrails require 5; min positions is not
    # fixable by clamping, so the shortfall is recorded on the rebalance run_stats.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    broker = StubBroker()
    event = service.create_build_event(
        db_session,
        _params(
            allocated_capital=50_000.0,
            risk_guardrails_enabled=True,
            max_allocation_pct=0.5,
            max_asset_class_pct=1.0,
            min_positions=5,
            max_invested_pct=1.0,
        ),
    )

    rebalance_event = _run_build_and_opening_rebalance(
        db_session, event.id, agent, broker, provider
    )

    assert rebalance_event.status == EventStatus.SUCCEEDED.value
    observation = rebalance_event.run_stats["guardrails"]["min_positions"]
    assert observation == {"required": 5, "returned": 2, "shortfall": 3}


def test_run_build_event_guardrails_off_keeps_no_op_config(
    db_session: Session,
) -> None:
    # A default (guardrails-off) build leaves the session no-op: disabled flag,
    # null params, and the max_allocation_pct 1.0 default untouched.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())

    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.risk_guardrails_enabled is False
    assert session_row.max_allocation_pct == 1.0
    assert session_row.max_asset_class_pct is None
    assert session_row.min_positions is None
    assert session_row.max_invested_pct is None
    # The build consults no agent (the no-op guardrail config is applied by the
    # rebalance path when it allocates).
    assert agent.rebalance_calls == []


def test_run_build_event_freezes_learning_feedback(db_session: Session) -> None:
    # Enabling learning feedback at build time freezes the flag + window on the session.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(
        db_session,
        _params(learning_feedback_enabled=True, learning_feedback_window=4),
    )

    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.learning_feedback_enabled is True
    assert session_row.learning_feedback_window == 4


def test_run_build_event_learning_feedback_defaults_window(
    db_session: Session,
) -> None:
    # Enabling without a window falls back to the configured default window.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(
        db_session, _params(learning_feedback_enabled=True)
    )

    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.learning_feedback_enabled is True
    assert session_row.learning_feedback_window == settings.LEARNING_FEEDBACK_DEFAULT_WINDOW


def test_run_build_event_learning_feedback_off_leaves_window_null(
    db_session: Session,
) -> None:
    # A default build leaves learning feedback off with a null frozen window.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())

    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.learning_feedback_enabled is False
    assert session_row.learning_feedback_window is None


def test_opening_rebalance_persists_run_stats(db_session: Session) -> None:
    # The machine-readable run_stats payload is captured for later offline learning
    # (never surfaced in the API/UI): order counts + per-trade details incl. the
    # filled price that actions_taken deliberately drops. It lives on the rebalance
    # event that produces the opening allocation.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())

    rebalance_event = _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), provider
    )

    stats = rebalance_event.run_stats
    assert stats is not None
    assert stats["orders"]["executed"] == 2
    assert stats["orders"]["skipped"] == 0
    assert stats["orders"]["total"] == 2
    assert stats["orders"]["all_executed"] is True
    trades = stats["trades"]
    assert {t["ticker"] for t in trades} == {"AAPL", "MSFT"}
    # filled_price is present in run_stats but omitted from the UI-facing payload.
    assert all("filled_price" in t for t in trades)
    assert all("filled_price" not in a for a in rebalance_event.actions_taken)


def test_run_rebalance_event_run_stats_includes_pnl_and_account(
    db_session: Session,
) -> None:
    # A rebalance additionally records realized P&L and an account/valuation
    # snapshot in run_stats (the build path omits these).
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="steady",
            target_allocations=[
                AITargetAllocation(
                    ticker="AAPL",
                    company_name="Apple",
                    allocation_pct=0.5,
                    investment_thesis="keep",
                    confidence=0.9,
                ),
                AITargetAllocation(
                    ticker="MSFT",
                    company_name="Microsoft",
                    allocation_pct=0.5,
                    investment_thesis="keep",
                    confidence=0.9,
                ),
            ],
            portfolio_health="healthy",
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    refreshed = service.get_event(db_session, rb_event.id)
    stats = refreshed.run_stats
    assert stats is not None
    assert "orders" in stats and "trades" in stats
    assert "realized_pnl" in stats
    assert "account" in stats


def test_run_rebalance_event_attributes_spend_to_session_and_portfolio(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # With the gateway enabled, a rebalance run stamps the session + portfolio ids
    # (alongside the trace id) into the spend-log metadata so the proxy's spend can
    # be attributed to the session for the AI-cost KPI.
    monkeypatch.setattr(settings, "LITELLM_BASE_URL", "http://litellm:4000")
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, portfolio_id = _seed_session(db_session, broker, provider)

    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="steady", target_allocations=[], portfolio_health="healthy"
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    run_config = rebalance.rebalance_calls[0]["trace_run_config"]
    assert run_config is not None
    headers = run_config.model_settings.extra_headers
    payload = json.loads(headers["x-litellm-spend-logs-metadata"])
    assert payload["cadence_session_id"] == str(session_id)
    assert payload["cadence_portfolio_id"] == str(portfolio_id)
    assert payload["cadence_trace_id"] == str(rb_event.id)


def test_run_rebalance_event_threads_recent_outcomes_when_enabled(
    db_session: Session,
) -> None:
    # A learning-feedback session feeds the agent its recent daily-run snapshots,
    # most recent first and capped at the frozen window.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, portfolio_id = _seed_session(
        db_session,
        broker,
        provider,
        learning_feedback_enabled=True,
        learning_feedback_window=2,
    )
    for day in (date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)):
        paper_service.record_daily_run_snapshot(
            db_session,
            session_id=session_id,
            portfolio_id=portfolio_id,
            run_date=day,
            ai_portfolio_event_id=None,
            document={"day": day.isoformat()},
        )

    rebalance = FakeAIPortfolioAgent(rebalance_result=_flat_rebalance_result())
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    outcomes = rebalance.rebalance_calls[0]["recent_outcomes"]
    assert outcomes is not None
    # Window=2 -> the two most recent days, newest first, each a {run_date, document}.
    assert [o["run_date"] for o in outcomes] == ["2026-01-03", "2026-01-02"]
    assert outcomes[0]["document"] == {"day": "2026-01-03"}


def test_run_rebalance_event_no_recent_outcomes_when_disabled(
    db_session: Session,
) -> None:
    # A default session (learning feedback off) never fetches prior outcomes.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, portfolio_id = _seed_session(db_session, broker, provider)
    paper_service.record_daily_run_snapshot(
        db_session,
        session_id=session_id,
        portfolio_id=portfolio_id,
        run_date=date(2026, 1, 1),
        ai_portfolio_event_id=None,
        document={"day": "2026-01-01"},
    )

    rebalance = FakeAIPortfolioAgent(rebalance_result=_flat_rebalance_result())
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls[0]["recent_outcomes"] is None


def _single_target(ticker: str, pct: float) -> AIRebalanceResult:
    return AIRebalanceResult(
        evaluation_summary="ok",
        target_allocations=[
            AITargetAllocation(
                ticker=ticker,
                company_name=ticker,
                allocation_pct=pct,
                investment_thesis="conviction",
                confidence=0.9,
            )
        ],
        portfolio_health="healthy",
    )


def test_run_rebalance_event_clamps_target_over_cap(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Session frozen with a 0.5 per-asset cap; a 0.5-cap build lands the 3 names
    # under the cap (~0.333 each). The AI then targets AAPL=1.0, which the frozen
    # cap clamps to 0.5 so AAPL is bought up to 0.5 — not the full 1.0.
    # Pin the cash-buffer reserve off so the clamp assertion is exact.
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.0)
    monkeypatch.setattr(settings, "CRYPTO_FEE_PCT", 0.0)
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(
        db_session,
        broker,
        provider,
        risk_guardrails_enabled=True,
        max_allocation_pct=0.5,
        max_asset_class_pct=1.0,
        min_positions=1,
        max_invested_pct=1.0,
    )

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("AAPL", 1.0))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    # The caps were read back off the frozen session and handed to the agent.
    assert rebalance.rebalance_calls[0]["guardrails"] is not None

    price = broker.get_quote("AAPL").last
    aapl = paper_service.get_open_position(db_session, session_id, "AAPL")
    assert aapl is not None
    # Clamped to the 0.5 cap, strictly below the un-clamped 1.0 target.
    assert aapl.quantity == pytest.approx(int(50_000 * 0.5 / price))
    assert aapl.quantity < int(50_000 * 1.0 / price)
    # The other names are exited (target vector held only AAPL).
    assert paper_service.get_open_position(db_session, session_id, "MSFT") is None


def test_run_rebalance_event_opted_out_is_unclamped(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A session built without guardrails applies no caps at rebalance: an AAPL=1.0
    # target sizes to the full allocation. Pin the cash-buffer reserve off so the
    # full-allocation quantity is exact.
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.0)
    monkeypatch.setattr(settings, "CRYPTO_FEE_PCT", 0.0)
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("AAPL", 1.0))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls[0]["guardrails"] is None
    price = broker.get_quote("AAPL").last
    aapl = paper_service.get_open_position(db_session, session_id, "AAPL")
    assert aapl is not None
    assert aapl.quantity == pytest.approx(int(50_000 * 1.0 / price))


def test_run_build_event_generates_distinct_portfolio_name(
    db_session: Session,
) -> None:
    # The build must NOT use the AI's generic name; it generates a distinct,
    # human-friendly name prefixed with the risk profile.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(
        db_session, _params(risk_profile="aggressive")
    )

    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    refreshed = service.get_event(db_session, event.id)
    assert refreshed.portfolio_id is not None
    portfolio = portfolios_service.get_portfolio(db_session, refreshed.portfolio_id)
    # Not the AI-provided name, and carries the risk-profile prefix.
    assert portfolio.name != "AI Growth"
    assert portfolio.name.startswith("Aggressive ")
    # The build creates a shell portfolio with no thesis of its own; the allocation
    # reasoning now lives on the initial rebalance event, not the portfolio.
    assert portfolio.description is None


def test_run_build_event_name_is_unique_against_existing(
    db_session: Session,
) -> None:
    # Two consecutive builds must not collide on the generated name.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))

    first_event = service.create_build_event(db_session, _params())
    service.run_build_event(db_session, first_event.id, agent, StubBroker(), provider)
    first = portfolios_service.get_portfolio(
        db_session, service.get_event(db_session, first_event.id).portfolio_id
    )

    second_event = service.create_build_event(db_session, _params())
    service.run_build_event(db_session, second_event.id, agent, StubBroker(), provider)
    second = portfolios_service.get_portfolio(
        db_session, service.get_event(db_session, second_event.id).portfolio_id
    )

    assert first.name != second.name


def test_opening_rebalance_discovers_and_adds_new_asset(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    # The agent proposes a ticker (NVDA) that is not in the universe.
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT", "NVDA"))
    event = service.create_build_event(db_session, _params())

    # Discovery runs on the opening allocation (the first rebalance), not the build.
    rebalance_event = _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), provider
    )
    assert rebalance_event.status == EventStatus.SUCCEEDED.value

    universe = {a.ticker for a in assets_service.list_assets(db_session, lists=UNIVERSE_LISTS)}
    assert "NVDA" in universe  # discovered ticker added to the universe

    build_event = service.get_event(db_session, event.id)
    portfolio = portfolios_service.get_portfolio(db_session, build_event.portfolio_id)
    assert set(portfolio.stocks) == {"AAPL", "MSFT", "NVDA"}


def test_new_stock_is_neither_added_nor_bought_while_the_universe_has_a_target(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    set_universe_target(db_session, UniverseKey.SP500, 130, updated_by=None)
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT", "NVDA"))
    event = service.create_build_event(db_session, _params())
    broker = _RecordingBroker()

    opening = _run_build_and_opening_rebalance(db_session, event.id, agent, broker, provider)

    assert opening.status == EventStatus.SUCCEEDED.value
    assert set(broker.buy_classes) == {"AAPL", "MSFT"}
    assert {a.ticker for a in assets_service.list_assets(db_session, lists=UNIVERSE_LISTS)} == {"AAPL", "MSFT"}


def test_new_crypto_is_added_and_bought_while_the_universe_has_a_target(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    set_universe_target(db_session, UniverseKey.SP500, 130, updated_by=None)
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "ETH-USD"))
    event = service.create_build_event(db_session, _params())
    broker = _RecordingBroker()
    service.run_build_event(db_session, event.id, agent, broker, provider)
    session_id = service.get_event(db_session, event.id).session_id
    opening = service.create_rebalance_event(db_session, session_id)

    service.run_rebalance_event(db_session, opening.id, agent, broker, _crypto_provider())

    assert "ETH-USD" in {a.ticker for a in assets_service.list_assets(db_session, lists=UNIVERSE_LISTS)}
    assert AssetClass.CRYPTO in broker.buy_classes.values()


def _seed_mixed_universe(db_session: Session) -> None:
    """Seed one stock (AAPL) and one crypto (BTC-USD) into the universe."""
    assets_service.add_asset(db_session, "AAPL", _provider(), StubBroker())
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), StubBroker())


def test_scope_restricts_candidates_and_persists_scope(
    db_session: Session,
) -> None:
    _seed_mixed_universe(db_session)
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL"))
    # stocks-only scope: the crypto asset must not appear as a candidate.
    event = service.create_build_event(db_session, _params(asset_types="stocks"))

    # The scope is frozen on the session at build; candidate restriction is enforced
    # by the rebalance path that allocates the opening positions.
    _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), _provider()
    )

    assert agent.rebalance_calls
    candidate_tickers = {c["ticker"] for c in agent.rebalance_calls[0]["candidates"]}
    assert candidate_tickers == {"AAPL"}  # BTC-USD (crypto) excluded

    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.session_metadata["asset_types"] == "stocks"


def test_run_build_event_rejects_out_of_scope_discovery(
    db_session: Session,
) -> None:
    # crypto-only scope; the equity provider classifies any discovered ticker as a
    # stock, which is outside scope and must not enter the universe.
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), StubBroker())
    agent = FakeAIPortfolioAgent(build_result=_build_result("TSLA"))
    event = service.create_build_event(db_session, _params(asset_types="crypto"))

    service.run_build_event(db_session, event.id, agent, StubBroker(), _provider())

    universe = {a.ticker for a in assets_service.list_assets(db_session, lists=UNIVERSE_LISTS)}
    assert "TSLA" not in universe  # out-of-scope stock rejected by the hard-filter


def test_run_build_event_always_enrolls_in_daily_rebalancing(
    db_session: Session,
) -> None:
    # Daily rebalancing is mandatory: every build enrolls its session, with no
    # opt-out in the request.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())

    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.schedule_mode == ScheduleMode.DAILY_REBALANCING.value


def test_run_build_event_session_starts_empty(
    db_session: Session,
) -> None:
    # Task 3.1: a built session starts EMPTY, enrolled in daily rebalancing — it holds
    # no positions and sits in 100% cash until its first scheduled rebalance allocates
    # it. The build places no trades even while the market is open.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    broker = StubBroker()  # market open by default
    event = service.create_build_event(db_session, _params())

    service.run_build_event(db_session, event.id, agent, broker, provider)

    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.schedule_mode == ScheduleMode.DAILY_REBALANCING.value
    # Empty at creation: no positions, no trades, and the agent was never consulted.
    assert agent.rebalance_calls == []
    assert paper_service.list_open_positions(db_session, refreshed.session_id) == []
    assert (
        paper_service.get_session_trades(db_session, refreshed.session_id, limit=100)
        == []
    )


def test_first_rebalance_all_equity_market_closed_skips_then_allocates_later(
    db_session: Session,
) -> None:
    # Task 4.3: a freshly built all-equity empty session whose first scheduled run
    # falls while the equities market is closed records a skipped run with no orders,
    # and is allocated on a later run once the market is open. The opening allocation
    # reuses the rebalance market-closed guard (a fresh shell has no crypto sleeve),
    # so there is no special-casing of the first allocation.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    broker = _StopLossBroker(market_open=False)
    event = service.create_build_event(db_session, _params())
    service.run_build_event(db_session, event.id, agent, broker, provider)
    session_id = service.get_event(db_session, event.id).session_id

    # First scheduled run while the equities market is closed -> SKIPPED, no orders.
    first = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, first.id, agent, broker, provider)

    first_event = service.get_event(db_session, first.id)
    assert first_event.status == EventStatus.SKIPPED.value
    # Agent is never consulted and no orders/positions result.
    assert agent.rebalance_calls == []
    assert paper_service.get_session_trades(db_session, session_id, limit=100) == []
    assert paper_service.list_open_positions(db_session, session_id) == []
    runs = paper_service.get_session_runs(db_session, session_id, limit=100)
    skipped = next(r for r in runs if r.details and r.details[0].get("skipped"))
    assert skipped.ai_portfolio_event_id == first.id

    # A later run with the market open allocates the still-empty session.
    broker.set_market_open(True)
    second = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, second.id, agent, broker, provider)

    second_event = service.get_event(db_session, second.id)
    assert second_event.status == EventStatus.SUCCEEDED.value
    positions = {
        p.ticker for p in paper_service.list_open_positions(db_session, session_id)
    }
    assert positions == {"AAPL", "MSFT"}


def test_first_crypto_rebalance_allocates_empty_crypto_session(
    db_session: Session,
) -> None:
    # Task 4.2: a freshly built crypto-scope empty session is allocated by the weekend
    # crypto-only run. The empty shell holds/targets no crypto yet, but its configured
    # scope admits crypto, so the crypto-only run opens the crypto sleeve from cash
    # instead of skipping for "holds no crypto to rebalance".
    provider = _seed_universe(db_session, "AAPL")
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), StubBroker())
    agent = FakeAIPortfolioAgent(build_result=_build_result("BTC-USD"))
    broker = StubBroker()
    event = service.create_build_event(db_session, _params())
    service.run_build_event(db_session, event.id, agent, broker, provider)
    session_id = service.get_event(db_session, event.id).session_id

    # The build left the session empty; its first weekend crypto run allocates it.
    assert paper_service.list_open_positions(db_session, session_id) == []
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, opening.id, agent, broker, provider, crypto_only=True
    )

    opening_event = service.get_event(db_session, opening.id)
    assert opening_event.status == EventStatus.SUCCEEDED.value
    assert agent.rebalance_calls  # not skipped: the agent was consulted
    positions = {
        p.ticker for p in paper_service.list_open_positions(db_session, session_id)
    }
    assert positions == {"BTC-USD"}


def test_opening_rebalance_failure_marks_event_failed(db_session: Session) -> None:
    # The opening allocation runs as the first scheduled rebalance; when its agent
    # fails, the failure is carried on that rebalance event. The build shell itself
    # succeeds (it created the portfolio/session shell, placing no trades).
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(rebalance_error=RuntimeError("agent boom"))
    broker = StubBroker()
    event = service.create_build_event(db_session, _params())
    service.run_build_event(db_session, event.id, agent, broker, provider)
    assert service.get_event(db_session, event.id).status == EventStatus.SUCCEEDED.value
    session_id = service.get_event(db_session, event.id).session_id

    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, provider)

    rebalance_event = service.get_event(db_session, opening.id)
    assert rebalance_event.status == EventStatus.FAILED.value
    assert "boom" in (rebalance_event.error or "")


def test_opening_rebalance_humanizes_max_turns_error(db_session: Session) -> None:
    # The agents SDK raises a terse "Max turns (N) exceeded"; the service persists
    # an actionable message instead of the raw string on the rebalance event.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(
        rebalance_error=MaxTurnsExceeded("Max turns (12) exceeded")
    )
    broker = StubBroker()
    event = service.create_build_event(db_session, _params())
    service.run_build_event(db_session, event.id, agent, broker, provider)
    session_id = service.get_event(db_session, event.id).session_id

    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, provider)

    rebalance_event = service.get_event(db_session, opening.id)
    assert rebalance_event.status == EventStatus.FAILED.value
    error = rebalance_event.error or ""
    assert "step limit" in error
    assert "Max turns (12) exceeded" not in error


# --------------------------------------------------------------------------- #
# Rebalance
# --------------------------------------------------------------------------- #


def _seed_session(
    db_session: Session,
    broker: StubBroker,
    provider: FakeMarketDataProvider,
    **build_params: object,
) -> tuple[object, object]:
    """Build a 3-holding AI session (AAPL, MSFT, NVDA) and return (session, portfolio).

    Extra ``build_params`` (e.g. ``risk_profile``/``asset_types``) are forwarded to
    the build params so callers can seed a scoped or non-default-risk session.
    """
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT", "NVDA"))
    params = {"allocated_capital": 50_000.0}
    params.update(build_params)
    build_event = service.create_build_event(db_session, _params(**params))
    service.run_build_event(db_session, build_event.id, agent, broker, provider)
    event = service.get_event(db_session, build_event.id)
    # A build now creates only an empty, enrolled shell; the opening allocation is
    # produced by the first scheduled daily rebalance. Reproduce that here so the
    # rebalance suite starts from the usual 3-holding session: the fake agent's first
    # rebalance call derives its targets from the build picks
    # (``_opening_allocation_from_build``), seeding AAPL/MSFT/NVDA.
    opening = service.create_rebalance_event(db_session, event.session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, provider)
    return event.session_id, event.portfolio_id


def test_run_rebalance_event_market_closed_is_skipped(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    # Seed the opening allocation with the market open, then close it so only the
    # rebalance under test skips (an all-equity opening allocation would also skip).
    broker = _StopLossBroker(market_open=True)
    session_id, _ = _seed_session(db_session, broker, provider)
    broker.set_market_open(False)

    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="x", target_allocations=[], portfolio_health="healthy"
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SKIPPED.value
    # Agent must not have been consulted while the market was closed.
    assert rebalance.rebalance_calls == []

    runs = paper_service.get_session_runs(db_session, session_id, limit=100)
    skipped = next(r for r in runs if r.details and r.details[0].get("skipped"))
    assert skipped.details is not None and skipped.details[0].get("skipped")
    # Even the market-closed skip run references the AI event that produced it.
    assert skipped.ai_portfolio_event_id == rb_event.id


def _flat_rebalance_result() -> AIRebalanceResult:
    return AIRebalanceResult(
        evaluation_summary="ok",
        target_allocations=[
            AITargetAllocation(
                ticker="AAPL",
                company_name="Apple",
                allocation_pct=1.0,
                investment_thesis="keep",
                confidence=0.9,
            )
        ],
        portfolio_health="healthy",
    )


def test_get_active_rebalance_prompt_returns_highest_version(
    db_session: Session,
) -> None:
    # conftest seeds version 1; a newer version supersedes it as the active prompt.
    db_session.add(
        RebalancePrompt(
            version=2,
            instructions="v2 instructions",
            input_template="v2 input {risk_profile}",
        )
    )
    db_session.flush()

    active = service.get_active_rebalance_prompt(db_session)
    assert active.version == 2
    assert active.instructions == "v2 instructions"


def test_run_build_event_freezes_active_prompt_version(db_session: Session) -> None:
    # A higher version is active at build time, so the session must freeze it.
    db_session.add(
        RebalancePrompt(
            version=7,
            instructions="v7 instructions {max_new_assets}",
            input_template="v7 input {risk_profile}",
        )
    )
    db_session.flush()

    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    session_row = paper_service.get_session(db_session, session_id)
    assert session_row.rebalance_prompt_version == 7


def test_run_build_event_freezes_active_crypto_prompt_version(
    db_session: Session,
) -> None:
    # A higher crypto-kind version is active at build time, so the session must
    # freeze it onto crypto_rebalance_prompt_version (independent of the weekday
    # rebalance-prompt freeze).
    db_session.add(
        RebalancePrompt(
            kind=PromptKind.CRYPTO_REBALANCE.value,
            version=4,
            instructions="crypto v4 {max_new_assets}",
            input_template="crypto input {risk_profile}",
        )
    )
    db_session.flush()

    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    session_row = paper_service.get_session(db_session, session_id)
    assert session_row.crypto_rebalance_prompt_version == 4
    # The weekday freeze is unaffected by the crypto version bump.
    assert session_row.rebalance_prompt_version == 1


def test_run_rebalance_event_uses_frozen_version(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    # Build freezes the conftest-seeded active version (1) onto the session.
    session_id, _ = _seed_session(db_session, broker, provider)
    session_row = paper_service.get_session(db_session, session_id)
    assert session_row.rebalance_prompt_version == 1

    # A newer version becomes active AFTER the build; the frozen v1 must still win.
    db_session.add(
        RebalancePrompt(
            version=99,
            instructions="ACTIVE instructions {max_new_assets}",
            input_template="ACTIVE input {risk_profile} {candidates_json}",
        )
    )
    db_session.flush()

    rebalance = FakeAIPortfolioAgent(rebalance_result=_flat_rebalance_result())
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls
    call = rebalance.rebalance_calls[0]
    # The service passes the session's FROZEN (v1, conftest seed) templates through,
    # not the now-active v99; placeholder rendering happens inside the real agent.
    assert call["instructions"].startswith("Rebalance instructions (test seed).")
    assert call["input_template"].startswith("Rebalance {risk_profile} portfolio.")


def test_run_rebalance_event_fails_when_frozen_version_missing(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    # Delete the session's frozen prompt version so it can no longer be resolved,
    # even though other versions may exist.
    frozen = paper_service.get_session(db_session, session_id).rebalance_prompt_version
    db_session.query(RebalancePrompt).filter_by(version=frozen).delete()
    db_session.flush()

    rebalance = FakeAIPortfolioAgent(rebalance_result=_flat_rebalance_result())
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.FAILED.value
    assert "prompt" in (refreshed.error or "").lower()
    # The agent is never consulted without a resolvable prompt.
    assert rebalance.rebalance_calls == []


def test_get_rebalance_prompt_by_version_returns_row(db_session: Session) -> None:
    db_session.add(
        RebalancePrompt(
            version=5,
            instructions="v5 instructions",
            input_template="v5 input {risk_profile}",
        )
    )
    db_session.flush()

    prompt = service.get_rebalance_prompt_by_version(db_session, 5)
    assert prompt.version == 5
    assert prompt.instructions == "v5 instructions"


def test_get_rebalance_prompt_by_version_raises_when_unknown(
    db_session: Session,
) -> None:
    with pytest.raises(RebalancePromptNotFoundError):
        service.get_rebalance_prompt_by_version(db_session, 12345)


def test_get_active_crypto_rebalance_prompt_returns_highest_version(
    db_session: Session,
) -> None:
    # conftest seeds crypto v1; a newer crypto version supersedes it. A higher
    # weekday (rebalance-kind) version must NOT shadow the crypto active prompt.
    db_session.add(
        RebalancePrompt(
            kind=PromptKind.REBALANCE.value,
            version=50,
            instructions="weekday v50",
            input_template="weekday input {risk_profile}",
        )
    )
    db_session.add(
        RebalancePrompt(
            kind=PromptKind.CRYPTO_REBALANCE.value,
            version=2,
            instructions="crypto v2",
            input_template="crypto input {risk_profile}",
        )
    )
    db_session.flush()

    active = service.get_active_rebalance_prompt(
        db_session, kind=PromptKind.CRYPTO_REBALANCE
    )
    assert active.kind == PromptKind.CRYPTO_REBALANCE.value
    assert active.version == 2
    assert active.instructions == "crypto v2"


def test_get_crypto_rebalance_prompt_by_version_found_and_missing(
    db_session: Session,
) -> None:
    # The conftest seed includes crypto v1; the same version number under the
    # weekday kind must not be returned for a crypto lookup.
    found = service.get_rebalance_prompt_by_version(
        db_session, 1, kind=PromptKind.CRYPTO_REBALANCE
    )
    assert found.kind == PromptKind.CRYPTO_REBALANCE.value
    assert found.version == 1

    with pytest.raises(RebalancePromptNotFoundError):
        service.get_rebalance_prompt_by_version(
            db_session, 999, kind=PromptKind.CRYPTO_REBALANCE
        )


def test_get_active_crypto_rebalance_prompt_raises_when_empty(
    db_session: Session,
) -> None:
    db_session.query(RebalancePrompt).filter_by(
        kind=PromptKind.CRYPTO_REBALANCE.value
    ).delete()
    db_session.flush()
    with pytest.raises(RebalancePromptNotFoundError):
        service.get_active_rebalance_prompt(
            db_session, kind=PromptKind.CRYPTO_REBALANCE
        )


# --------------------------------------------------------------------------- #
# Crypto-only (weekend) rebalance run
# --------------------------------------------------------------------------- #


def _seed_mixed_session(
    db_session: Session,
    broker: StubBroker,
    **build_params: object,
) -> tuple[object, object]:
    """Build a session holding one equity (AAPL) and one crypto (BTC-USD)."""
    assets_service.add_asset(db_session, "AAPL", _provider(), broker)
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), broker)
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "BTC-USD"))
    params: dict[str, object] = {
        "allocated_capital": 50_000.0,
        "asset_types": "both",
    }
    params.update(build_params)
    build_event = service.create_build_event(db_session, _params(**params))
    service.run_build_event(db_session, build_event.id, agent, broker, _provider())
    event = service.get_event(db_session, build_event.id)
    # A build now creates only an empty, enrolled shell; the opening allocation is
    # produced by the first scheduled daily rebalance. Reproduce that here so the
    # session holds AAPL + BTC-USD (the fake agent's first rebalance derives its
    # targets from the build picks via ``_opening_allocation_from_build``).
    opening = service.create_rebalance_event(db_session, event.session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, _provider())
    return event.session_id, event.portfolio_id


def test_run_rebalance_event_crypto_only_scopes_candidates_to_crypto(
    db_session: Session,
) -> None:
    # A mixed stocks+crypto session run in crypto-only mode offers the agent only
    # crypto candidates (D2/D3): the equity in the universe is never a candidate.
    broker = StubBroker()
    session_id, _ = _seed_mixed_session(db_session, broker)

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, _provider(), crypto_only=True
    )

    assert rebalance.rebalance_calls
    candidate_tickers = {
        c["ticker"] for c in rebalance.rebalance_calls[0]["candidates"]
    }
    assert candidate_tickers == {"BTC-USD"}  # AAPL (equity) excluded
    # The holdings handed to the agent are crypto-only too (equities never sold, D3).
    holding_tickers = {h["ticker"] for h in rebalance.rebalance_calls[0]["holdings"]}
    assert holding_tickers == {"BTC-USD"}


def test_run_rebalance_event_crypto_only_budget_is_crypto_plus_cash(
    db_session: Session,
) -> None:
    # The crypto budget on the account summary equals crypto market value +
    # unallocated cash, NOT the allocated capital (D4).
    broker = StubBroker()
    session_id, _ = _seed_mixed_session(db_session, broker)

    # Valuation is deterministic (same broker prices) and is read before trades, so
    # the pre-run snapshot reproduces exactly what the service passes to the agent.
    pre = paper_service.compute_session_value(
        db_session, session_id=session_id, broker=broker
    )
    expected_budget = (
        sum(p["market_value"] for p in pre.positions if p["ticker"] == "BTC-USD")
        + pre.cash_value
    )

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, _provider(), crypto_only=True
    )

    account = rebalance.rebalance_calls[0]["account_summary"]
    assert account["crypto_budget"] == pytest.approx(expected_budget)
    # Excludes the equity sleeve, so it is strictly below the allocated capital.
    assert account["crypto_budget"] < 50_000.0


def test_run_rebalance_event_crypto_only_no_crypto_is_skipped(
    db_session: Session,
) -> None:
    # A crypto-only run for an equities-only session skips before the agent (D4).
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, provider, crypto_only=True
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SKIPPED.value
    assert rebalance.rebalance_calls == []
    runs = paper_service.get_session_runs(db_session, session_id, limit=100)
    skipped = next(r for r in runs if r.details and r.details[0].get("skipped"))
    assert skipped.details is not None
    assert skipped.details[0]["reason"] == "no crypto"


def test_run_rebalance_event_crypto_only_uses_frozen_crypto_prompt(
    db_session: Session,
) -> None:
    # The crypto-only run selects the session's frozen crypto-scoped prompt, not the
    # weekday rebalance prompt (D5/D6).
    broker = StubBroker()
    session_id, _ = _seed_mixed_session(db_session, broker)

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, _provider(), crypto_only=True
    )

    call = rebalance.rebalance_calls[0]
    assert call["instructions"].startswith("Crypto-only rebalance instructions")
    assert call["input_template"].startswith("Rebalance {risk_profile} crypto sleeve.")


def test_run_rebalance_event_crypto_only_fails_when_crypto_prompt_missing(
    db_session: Session,
) -> None:
    # The frozen crypto prompt is gone: the run fails cleanly without the agent.
    broker = StubBroker()
    session_id, _ = _seed_mixed_session(db_session, broker)

    frozen = paper_service.get_session(
        db_session, session_id
    ).crypto_rebalance_prompt_version
    db_session.query(RebalancePrompt).filter_by(
        kind=PromptKind.CRYPTO_REBALANCE.value, version=frozen
    ).delete()
    db_session.flush()

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, _provider(), crypto_only=True
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.FAILED.value
    assert "prompt" in (refreshed.error or "").lower()
    assert rebalance.rebalance_calls == []


def test_run_rebalance_event_crypto_only_leaves_equity_untouched(
    db_session: Session,
) -> None:
    # End-to-end: a crypto-only rebalance of a mixed session leaves every equity
    # position exactly as it was and only trades crypto (D3/D4, task 4.2).
    broker = StubBroker()
    session_id, _ = _seed_mixed_session(db_session, broker)

    aapl_before = paper_service.get_open_position(db_session, session_id, "AAPL")
    assert aapl_before is not None
    qty_before = aapl_before.quantity

    # Target doubles the crypto weight; the AI even returns an AAPL target, which
    # must still never move the equity.
    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="crypto up",
            target_allocations=[
                AITargetAllocation(
                    ticker="AAPL",
                    company_name="Apple",
                    allocation_pct=0.5,
                    investment_thesis="keep",
                    confidence=0.9,
                ),
                AITargetAllocation(
                    ticker="BTC-USD",
                    company_name="Bitcoin",
                    allocation_pct=0.5,
                    investment_thesis="add",
                    confidence=0.9,
                ),
            ],
            portfolio_health="healthy",
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, _provider(), crypto_only=True
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value
    # The equity position is byte-for-byte unchanged.
    aapl_after = paper_service.get_open_position(db_session, session_id, "AAPL")
    assert aapl_after is not None
    assert aapl_after.quantity == qty_before
    # Only crypto trades were recorded for this rebalance event.
    trades = paper_service.get_session_trades(db_session, session_id, limit=100)
    rebalance_trades = [t for t in trades if t.ai_portfolio_event_id == rb_event.id]
    assert rebalance_trades
    assert {t.ticker for t in rebalance_trades} == {"BTC-USD"}


def _load_migration(filename: str) -> object:
    """Import a migration module by filename from ``backend/migrations/versions``."""
    import importlib.util
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[1] / "migrations" / "versions" / filename
    )
    spec = importlib.util.spec_from_file_location(filename[:-3], path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rebalance_prompt_v2_seed_describes_transaction_cost() -> None:
    # The shipped version-2 seed must inform the agent of the per-trade cost and
    # keep version 1's input template verbatim (only the instructions change).
    v1 = _load_migration("a1d4e7c2b9f8_add_rebalance_prompt_table.py")
    v2 = _load_migration("d4b7e2f9a1c6_add_total_fees_and_rebalance_prompt_v2.py")

    instructions = v2._V2_INSTRUCTIONS.lower()
    assert "transaction cost" in instructions
    assert "churn" in instructions
    # Runtime placeholders are preserved so the renderer still fills them.
    assert "{max_new_assets}" in v2._V2_INSTRUCTIONS
    assert "{max_web_searches}" in v2._V2_INSTRUCTIONS
    # Input template is unchanged from version 1.
    assert v2._V2_INPUT_TEMPLATE == v1._SEED_INPUT_TEMPLATE


def test_restate_asset_class_aware_fees_backfill(db_session: Session) -> None:
    # Data-only restatement migration: past equity fees -> $0, past crypto fees ->
    # pct × notional (replacing the retired flat $1), with value snapshots lifted by
    # the cumulative removed-fee correction and their daily P&L recomputed.
    migration = _load_migration(
        "b1c2d3e4f5a6_restate_asset_class_aware_fees.py"
    )
    pct = migration.CRYPTO_FEE_PCT  # frozen 0.0025 literal in the migration

    portfolio = portfolios_service.create_portfolio(
        db_session, name="Restate", stocks=["BTC-USD"]
    )
    sess = paper_service.create_session(
        db_session,
        portfolio_id=portfolio.id,
        strategy_key="ai_buy_hold",
        allocated_capital=100_000.0,
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
    )
    # Catalogue a crypto and an equity ticker so the fee join can classify trades.
    db_session.add(
        Asset(
            ticker="BTC-USD",
            category=AssetCategory.CRYPTO.value,
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db_session.add(
        Asset(
            ticker="AAPL",
            category=AssetCategory.STOCK.value,
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    d1 = date(2026, 1, 2)
    d2 = date(2026, 1, 3)
    # D1: crypto (new_fee 0.5, correction 0.5) + equity (new_fee 0, correction 1.0).
    # D2: crypto with no filled price -> sizes off `price` (new_fee 1.0, correction 0).
    trades = [
        ("BTC-USD", 2.0, 100.0, 100.0, d1),
        ("AAPL", 10.0, 50.0, 50.0, d1),
        ("BTC-USD", 4.0, 100.0, None, d2),
    ]
    for ticker, qty, price, filled, exec_date in trades:
        db_session.add(
            PaperTrade(
                session_id=sess.id,
                ticker=ticker,
                side=OrderSide.BUY.value,
                quantity=qty,
                price=price,
                notional=qty * price,
                signal_type="entry",
                filled_price=filled,
                executed_at=datetime(exec_date.year, exec_date.month, exec_date.day, tzinfo=UTC),
            )
        )
    # Two snapshots recorded under the old flat-fee valuation.
    db_session.add(
        SessionValueSnapshot(
            session_id=sess.id, snapshot_date=d1, total_value=100_000.0,
            cash_value=90_000.0, positions_value=10_000.0, daily_pnl=0.0,
            daily_pnl_pct=0.0, positions=[],
        )
    )
    db_session.add(
        SessionValueSnapshot(
            session_id=sess.id, snapshot_date=d2, total_value=100_500.0,
            cash_value=90_500.0, positions_value=10_000.0, daily_pnl=0.0,
            daily_pnl_pct=0.0, positions=[],
        )
    )
    db_session.flush()

    migration._restate(db_session.connection(), forward=True)
    db_session.expire_all()

    # total_fees recomputed from the ledger: crypto pct × notional only.
    expected_fees = pct * (2.0 * 100.0) + pct * (4.0 * 100.0)
    assert paper_service.get_session(db_session, sess.id).total_fees == pytest.approx(
        expected_fees
    )

    snaps = {
        s.snapshot_date: s
        for s in db_session.query(SessionValueSnapshot)
        .filter(SessionValueSnapshot.session_id == sess.id)
        .all()
    }
    corr_d1 = (1.0 - pct * 200.0) + (1.0 - 0.0)  # crypto + equity corrections
    # D1: total/cash lifted by the cumulative correction; positions untouched.
    assert snaps[d1].total_value == pytest.approx(100_000.0 + corr_d1)
    assert snaps[d1].cash_value == pytest.approx(90_000.0 + corr_d1)
    assert snaps[d1].positions_value == pytest.approx(10_000.0)
    # D2 adds the second crypto trade's correction (1.0 - pct*400 = 0.0).
    corr_d2 = corr_d1 + (1.0 - pct * 400.0)
    assert snaps[d2].total_value == pytest.approx(100_500.0 + corr_d2)
    # Daily P&L recomputed from the corrected series (no capital events).
    assert snaps[d1].daily_pnl == pytest.approx((100_000.0 + corr_d1) - 100_000.0)
    assert snaps[d2].daily_pnl == pytest.approx(
        (100_500.0 + corr_d2) - (100_000.0 + corr_d1)
    )

    # Idempotence of the computation: re-deriving from the same ledger and the
    # ORIGINAL snapshots yields identical results (the upgrade logic is a pure
    # function of its inputs).
    trade_inputs = [
        {"quantity": q, "price": p, "filled_price": f,
         "exec_date": ed, "is_crypto": tk == "BTC-USD"}
        for tk, q, p, f, ed in trades
    ]
    snap_inputs = [
        {"id": 1, "snapshot_date": d1, "total_value": 100_000.0, "cash_value": 90_000.0},
        {"id": 2, "snapshot_date": d2, "total_value": 100_500.0, "cash_value": 90_500.0},
    ]
    first = migration.compute_restatement(100_000.0, trade_inputs, snap_inputs, [], forward=True)
    second = migration.compute_restatement(100_000.0, trade_inputs, snap_inputs, [], forward=True)
    assert first == second
    assert first[0] == pytest.approx(expected_fees)


def test_get_active_rebalance_prompt_raises_when_empty(db_session: Session) -> None:
    db_session.query(RebalancePrompt).delete()
    db_session.flush()
    with pytest.raises(RebalancePromptNotFoundError):
        service.get_active_rebalance_prompt(db_session)


def test_run_rebalance_event_trades_toward_targets_and_updates_stocks(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, portfolio_id = _seed_session(db_session, broker, provider)

    # Target only AAPL + MSFT -> NVDA is exited; end-state holdings drop NVDA.
    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="steady",
            target_allocations=[
                AITargetAllocation(
                    ticker="AAPL",
                    company_name="Apple",
                    allocation_pct=0.5,
                    investment_thesis="keep",
                    confidence=0.9,
                ),
                AITargetAllocation(
                    ticker="MSFT",
                    company_name="Microsoft",
                    allocation_pct=0.5,
                    investment_thesis="keep",
                    confidence=0.9,
                ),
            ],
            portfolio_health="healthy",
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value
    assert rebalance.rebalance_calls  # agent consulted while market open
    # The agent received the full universe as candidates.
    assert {c["ticker"] for c in rebalance.rebalance_calls[0]["candidates"]} == {
        "AAPL",
        "MSFT",
        "NVDA",
    }

    # NVDA fully exited -> a closed position recorded, and stocks updated.
    closed = paper_service.get_closed_positions(db_session, session_id, limit=100)
    assert any(c.ticker == "NVDA" for c in closed)

    portfolio = portfolios_service.get_portfolio(db_session, portfolio_id)
    assert set(portfolio.stocks) == {"AAPL", "MSFT"}


def _noop_rebalance() -> FakeAIPortfolioAgent:
    """A rebalance agent that keeps every holding (empty targets = no-op-ish)."""
    return FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="steady",
            target_allocations=[
                AITargetAllocation(
                    ticker=t,
                    company_name=t,
                    allocation_pct=round(1 / 3, 4),
                    investment_thesis="keep",
                    confidence=0.9,
                )
                for t in ("AAPL", "MSFT", "NVDA")
            ],
            portfolio_health="healthy",
        )
    )


def test_run_rebalance_event_applies_persisted_risk_profile(
    db_session: Session,
) -> None:
    # A session built as aggressive must rebalance as aggressive — the profile is
    # read back from session_metadata and passed to the agent (bug fix).
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(
        db_session, broker, provider, risk_profile="aggressive"
    )

    rebalance = _noop_rebalance()
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls
    assert rebalance.rebalance_calls[0]["risk_profile"] == "aggressive"


def test_run_rebalance_event_legacy_session_defaults_risk_and_scope(
    db_session: Session,
) -> None:
    # A session whose metadata predates these fields is treated as balanced/both.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    # Simulate a legacy session: strip the two fields from session_metadata.
    session_row = paper_service.get_session(db_session, session_id)
    metadata = dict(session_row.session_metadata or {})
    metadata.pop("risk_profile", None)
    metadata.pop("asset_types", None)
    session_row.session_metadata = metadata
    db_session.commit()

    rebalance = _noop_rebalance()
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls
    call = rebalance.rebalance_calls[0]
    assert call["risk_profile"] == "balanced"
    # both-scope => the full universe (seeded + discovered NVDA) is offered.
    assert {c["ticker"] for c in call["candidates"]} == {"AAPL", "MSFT", "NVDA"}


def _capture_rebalance_base(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, float | None]:
    """Patch the executor so tests can read the ``base_capital`` the seam passes."""
    captured: dict[str, float | None] = {}
    real_exec = rebalance.AIPortfolioExecutor

    class _CapturingExecutor(real_exec):  # type: ignore[valid-type, misc]
        def execute_rebalance(self, *args: object, **kwargs: object):  # type: ignore[override, no-untyped-def]
            captured["base_capital"] = kwargs.get("base_capital")
            return super().execute_rebalance(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(rebalance, "AIPortfolioExecutor", _CapturingExecutor)
    return captured


def test_run_rebalance_event_sizes_against_grown_value(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A session sitting on gains must size its rebalance against the grown current
    # value, not the frozen allocated capital, so the gains are redeployed.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    # Simulate realised gains on the session's books.
    session_row = paper_service.get_session(db_session, session_id)
    session_row.total_pnl = 10_000.0
    db_session.commit()
    expected = paper_service.compute_session_value(
        db_session, session_id=session_id, broker=broker
    ).total_value

    captured = _capture_rebalance_base(monkeypatch)
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, _noop_rebalance(), broker, provider
    )

    assert captured["base_capital"] == pytest.approx(expected)
    # Grown above the frozen 50k allocated capital.
    assert captured["base_capital"] > 50_000.0


def test_run_rebalance_event_sizes_down_after_losses(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # After losses the rebalance must size against the reduced current value, not
    # the original allocated capital.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    session_row = paper_service.get_session(db_session, session_id)
    session_row.total_pnl = -20_000.0
    db_session.commit()
    expected = paper_service.compute_session_value(
        db_session, session_id=session_id, broker=broker
    ).total_value

    captured = _capture_rebalance_base(monkeypatch)
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, _noop_rebalance(), broker, provider
    )

    assert captured["base_capital"] == pytest.approx(expected)
    # Shrunk below the frozen 50k allocated capital.
    assert captured["base_capital"] < 50_000.0


def test_build_sizes_against_allocated_capital(db_session: Session) -> None:
    # The build path still sizes off the allocated capital: a freshly built session
    # (no positions traded yet, no P&L) is worth ~its allocated capital, so the
    # current-value base used by the first rebalance equals the allocated capital.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    session_row = paper_service.get_session(db_session, session_id)
    valuation = paper_service.compute_session_value(
        db_session, session_id=session_id, broker=broker
    )
    # Invested value + free cash == allocated capital minus build fees, i.e. the
    # build deployed the allocated capital (not more, not less).
    assert valuation.total_value == pytest.approx(
        session_row.allocated_capital - session_row.total_fees
    )


def test_run_rebalance_event_scope_restricts_candidates(
    db_session: Session,
) -> None:
    # A crypto-only session's rebalance must only offer crypto candidates even
    # though the universe also holds stocks.
    _seed_mixed_universe(db_session)
    broker = StubBroker()
    # Build a crypto-only session holding BTC-USD.
    agent = FakeAIPortfolioAgent(build_result=_build_result("BTC-USD"))
    build_event = service.create_build_event(
        db_session, _params(asset_types="crypto")
    )
    service.run_build_event(db_session, build_event.id, agent, broker, _crypto_provider())
    session_id = service.get_event(db_session, build_event.id).session_id

    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="steady",
            target_allocations=[
                AITargetAllocation(
                    ticker="BTC-USD",
                    company_name="Bitcoin",
                    allocation_pct=1.0,
                    investment_thesis="keep",
                    confidence=0.9,
                )
            ],
            portfolio_health="healthy",
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, _crypto_provider()
    )

    assert rebalance.rebalance_calls
    candidate_tickers = {c["ticker"] for c in rebalance.rebalance_calls[0]["candidates"]}
    assert candidate_tickers == {"BTC-USD"}  # AAPL (stock) excluded from scope


def test_run_build_event_includes_watchlist_when_opted_in(
    db_session: Session,
) -> None:
    # With watchlist inclusion on, a watchlist asset joins the candidate
    # universe alongside the tradable universe, and the flag is frozen on the session.
    assets_service.add_asset(db_session, "AAPL", _provider(), StubBroker())
    assets_service.add_asset(
        db_session, "WATCH", _provider(), StubBroker(),
        lists={AssetCategory.STOCK: AssetList.WATCHLIST},
    )
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL"))
    event = service.create_build_event(db_session, _params(include_watchlist=True))

    # Candidate assembly happens on the opening allocation (first rebalance).
    _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), _provider()
    )

    assert agent.rebalance_calls
    candidate_tickers = {c["ticker"] for c in agent.rebalance_calls[0]["candidates"]}
    assert {"AAPL", "WATCH"} <= candidate_tickers
    session_row = paper_service.get_session(
        db_session, service.get_event(db_session, event.id).session_id
    )
    assert session_row.include_watchlist is True


def test_run_build_event_excludes_watchlist_when_not_opted_in(
    db_session: Session,
) -> None:
    # The default (opted out) keeps today's behavior: watchlist assets never appear
    # as candidates even though they share the assets table.
    assets_service.add_asset(db_session, "AAPL", _provider(), StubBroker())
    assets_service.add_asset(
        db_session, "WATCH", _provider(), StubBroker(),
        lists={AssetCategory.STOCK: AssetList.WATCHLIST},
    )
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL"))
    event = service.create_build_event(db_session, _params())  # include_watchlist off

    # Candidate assembly happens on the opening allocation (first rebalance).
    _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), _provider()
    )

    assert agent.rebalance_calls
    candidate_tickers = {c["ticker"] for c in agent.rebalance_calls[0]["candidates"]}
    assert candidate_tickers == {"AAPL"}  # WATCH (watchlist) excluded
    session_row = paper_service.get_session(
        db_session, service.get_event(db_session, event.id).session_id
    )
    assert session_row.include_watchlist is False


def test_watchlist_candidates_still_honour_asset_scope(
    db_session: Session,
) -> None:
    # Watchlist inclusion never relaxes the asset scope: a stock watchlist asset is
    # still excluded from a crypto-only session's candidates.
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), StubBroker())
    assets_service.add_asset(
        db_session, "WATCH", _provider(), StubBroker(),
        lists={AssetCategory.STOCK: AssetList.WATCHLIST},
    )
    agent = FakeAIPortfolioAgent(build_result=_build_result("BTC-USD"))
    event = service.create_build_event(
        db_session, _params(asset_types="crypto", include_watchlist=True)
    )

    # Candidate assembly happens on the opening allocation (first rebalance).
    _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), _crypto_provider()
    )

    assert agent.rebalance_calls
    candidate_tickers = {c["ticker"] for c in agent.rebalance_calls[0]["candidates"]}
    assert candidate_tickers == {"BTC-USD"}  # the stock watchlist asset is out of scope


# --------------------------------------------------------------------------- #
# Close (full liquidation)
# --------------------------------------------------------------------------- #


def test_close_session_liquidates_all_positions_and_stops(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    assert broker.get_positions()  # sanity: the build opened positions

    event = service.close_session(db_session, session_id, broker)

    assert event.event_type == EventType.CLOSE.value
    assert event.status == EventStatus.SUCCEEDED.value

    # The session is stopped so it drops out of rebalance + daily fan-out.
    session_row = paper_service.get_session(db_session, session_id)
    assert session_row.status == SessionStatus.STOPPED.value

    # Every held ticker was sold and recorded as a closed position, and the broker
    # holds nothing afterwards.
    closed = paper_service.get_closed_positions(db_session, session_id, limit=100)
    assert {c.ticker for c in closed} == {"AAPL", "MSFT", "NVDA"}
    assert broker.get_positions() == []

    # Liquidation trades link back to the close event and are tagged ai_close_*.
    trades = paper_service.get_trades_by_event(db_session, event.id)
    assert {t.ticker for t in trades} == {"AAPL", "MSFT", "NVDA"}
    assert all(t.signal_type == "ai_close_sell" for t in trades)


def test_close_session_refuses_equities_when_market_closed(
    db_session: Session,
) -> None:
    # Equity sells can't fill while the market is closed, so the close is refused
    # and the session stays active with its holdings untouched.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    # Seed the opening allocation while the market is open (the initial rebalance
    # would otherwise defer an all-equity allocation), then close with it shut.
    broker = _StopLossBroker(market_open=True)
    session_id, _ = _seed_session(db_session, broker, provider)
    broker.set_market_open(False)

    with pytest.raises(SessionNotEligibleError, match="market is closed"):
        service.close_session(db_session, session_id, broker)

    assert paper_service.get_session(db_session, session_id).status == (
        SessionStatus.ACTIVE.value
    )
    assert paper_service.get_closed_positions(db_session, session_id, limit=100) == []


def test_close_session_rejects_non_ai_session(db_session: Session) -> None:
    portfolio = portfolios_service.create_portfolio(
        db_session, name="Manual", stocks=["AAPL"]
    )
    session_row = paper_service.create_session(
        db_session, portfolio_id=portfolio.id, strategy_key="momentum", rebalance_prompt_version=1, crypto_rebalance_prompt_version=1, benchmark=Benchmark.SP500)
    with pytest.raises(SessionNotEligibleError):
        service.close_session(db_session, session_row.id, StubBroker())


def test_close_session_rejects_already_stopped_session(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    service.close_session(db_session, session_id, broker)  # first close -> stopped
    with pytest.raises(SessionNotEligibleError):
        service.close_session(db_session, session_id, broker)


# --------------------------------------------------------------------------- #
# Position ledger
# --------------------------------------------------------------------------- #


def test_run_build_event_opens_ledger_rows(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    ledger = {
        p.ticker: p
        for p in paper_service.list_open_positions(db_session, session_id)
    }
    trades = {
        t.ticker: t
        for t in paper_service.get_session_trades(db_session, session_id, limit=100)
    }
    assert set(ledger) == {"AAPL", "MSFT", "NVDA"}
    for ticker, entry in ledger.items():
        # One ledger row per bought ticker with the trade's quantity and the
        # fill price as its cost basis.
        assert entry.quantity == pytest.approx(trades[ticker].quantity)
        assert entry.avg_cost == pytest.approx(trades[ticker].filled_price)


def test_rebalance_realized_pnl_uses_ledger_basis(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    # Force a known low entry basis on NVDA in the ledger, then exit it.
    nvda = paper_service.get_open_position(db_session, session_id, "NVDA")
    assert nvda is not None
    nvda.avg_cost = 1.0
    db_session.commit()
    qty = nvda.quantity

    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, _rebalance_to_aapl_msft(), broker, provider
    )

    closed = [
        c
        for c in paper_service.get_closed_positions(db_session, session_id, limit=100)
        if c.ticker == "NVDA"
    ]
    assert len(closed) == 1
    # Entry price is the ledger's avg cost, not the broker's blended average.
    assert closed[0].entry_price == pytest.approx(1.0)
    exit_price = broker.get_quote("NVDA").last
    assert exit_price is not None
    assert closed[0].realized_pnl == pytest.approx((exit_price - 1.0) * qty)


def test_close_realized_pnl_uses_ledger_basis(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    for entry in paper_service.list_open_positions(db_session, session_id):
        entry.avg_cost = 1.0
    db_session.commit()

    event = service.close_session(db_session, session_id, broker)
    assert event.status == EventStatus.SUCCEEDED.value

    closed = paper_service.get_closed_positions(db_session, session_id, limit=100)
    assert closed
    assert all(c.entry_price == pytest.approx(1.0) for c in closed)
    assert all(c.realized_pnl > 0 for c in closed)  # exit price >> $1 basis


def test_close_empties_ledger(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    ledger_before = {
        p.ticker for p in paper_service.list_open_positions(db_session, session_id)
    }
    assert ledger_before == {"AAPL", "MSFT", "NVDA"}

    service.close_session(db_session, session_id, broker)

    # Exactly the ledger's open positions are closed, and the ledger is emptied.
    closed = {
        c.ticker
        for c in paper_service.get_closed_positions(db_session, session_id, limit=100)
    }
    assert closed == ledger_before
    assert paper_service.list_open_positions(db_session, session_id) == []


def test_rebalance_deltas_isolated_per_session_ledger(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two sessions hold AAPL in the same account-wide broker. A rebalance of one
    # must compute its delta from that session's own ledger, not the combined
    # broker position.
    # Pin the cash buffer off so the opening allocation deploys 100% into AAPL and
    # re-targeting to 100% AAPL at the same value is an exact no-op (delta 0).
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.0)
    provider = _seed_universe(db_session, "AAPL")
    broker = StubBroker()

    # A build now creates only an empty shell; seed each session's opening allocation
    # explicitly so it holds AAPL.
    agent_a = FakeAIPortfolioAgent(build_result=_build_result("AAPL"))
    ev_a = service.create_build_event(db_session, _params(allocated_capital=30_000.0))
    service.run_build_event(db_session, ev_a.id, agent_a, broker, provider)
    session_a = service.get_event(db_session, ev_a.id).session_id
    open_a = service.create_rebalance_event(db_session, session_a)
    service.run_rebalance_event(db_session, open_a.id, agent_a, broker, provider)

    agent_b = FakeAIPortfolioAgent(build_result=_build_result("AAPL"))
    ev_b = service.create_build_event(db_session, _params(allocated_capital=60_000.0))
    service.run_build_event(db_session, ev_b.id, agent_b, broker, provider)
    session_b = service.get_event(db_session, ev_b.id).session_id
    open_b = service.create_rebalance_event(db_session, session_b)
    service.run_rebalance_event(db_session, open_b.id, agent_b, broker, provider)

    a_aapl = paper_service.get_open_position(db_session, session_a, "AAPL")
    b_aapl = paper_service.get_open_position(db_session, session_b, "AAPL")
    assert a_aapl is not None and b_aapl is not None
    # Each session's ledger tracks its own quantity, not the shared account total.
    assert a_aapl.quantity < b_aapl.quantity

    # Rebalance A back to 100% AAPL at the same capital: target == A's own holding,
    # so the delta is zero. Reading the account-wide broker position (A+B) would
    # over-count and trigger a spurious SELL.
    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="hold",
            target_allocations=[
                AITargetAllocation(
                    ticker="AAPL",
                    company_name="Apple",
                    allocation_pct=1.0,
                    investment_thesis="keep",
                    confidence=0.9,
                )
            ],
            portfolio_health="healthy",
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_a)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    # Scope to this rebalance event: the opening allocation also bought AAPL as an
    # initial rebalance, so its trade must not be mistaken for a re-target trade.
    rebalance_aapl = [
        t
        for t in paper_service.get_trades_by_event(db_session, rb_event.id)
        if t.ticker == "AAPL"
    ]
    assert rebalance_aapl == []  # no delta -> no cross-contamination trade
    after = paper_service.get_open_position(db_session, session_a, "AAPL")
    assert after is not None
    assert after.quantity == pytest.approx(a_aapl.quantity)


# --------------------------------------------------------------------------- #
# Crypto routing
# --------------------------------------------------------------------------- #


def test_opening_rebalance_routes_crypto_by_asset_class(db_session: Session) -> None:
    eq_provider = _seed_universe(db_session, "AAPL")
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), StubBroker())

    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "BTC-USD"))
    broker = _RecordingBroker()
    event = service.create_build_event(db_session, _params())

    # Per-ticker routing happens on the opening allocation (first rebalance).
    rebalance_event = _run_build_and_opening_rebalance(
        db_session, event.id, agent, broker, eq_provider
    )

    assert rebalance_event.status == EventStatus.SUCCEEDED.value
    # The universe's asset class drove the per-ticker routing.
    assert broker.buy_classes["BTC-USD"] == AssetClass.CRYPTO
    assert broker.buy_classes["AAPL"] == AssetClass.EQUITY


def test_run_rebalance_event_closed_market_trades_crypto(db_session: Session) -> None:
    eq_provider = _seed_universe(db_session, "AAPL")
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), StubBroker())

    # Seed a session holding AAPL + BTC-USD with the market open (the opening
    # allocation is itself a rebalance, so an all-equity leg needs the market open),
    # then close the equities market before the rebalance under test.
    broker = _StopLossBroker(market_open=True)
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "BTC-USD"))
    build_event = service.create_build_event(
        db_session, _params(allocated_capital=50_000.0)
    )
    service.run_build_event(db_session, build_event.id, agent, broker, eq_provider)
    session_id = service.get_event(db_session, build_event.id).session_id
    # Seed the opening allocation (first rebalance) with the market open so the session
    # holds AAPL + BTC-USD before the rebalance under test.
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, eq_provider)
    broker.set_market_open(False)

    # Rebalance while the equities market is closed: target only crypto (AAPL is
    # untargeted -> would exit, but is skipped as an equity while closed).
    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="crypto up",
            target_allocations=[
                AITargetAllocation(
                    ticker="BTC-USD",
                    company_name="Bitcoin USD",
                    allocation_pct=1.0,
                    investment_thesis="momentum",
                    confidence=0.9,
                ),
            ],
            portfolio_health="healthy",
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, eq_provider)

    refreshed = service.get_event(db_session, rb_event.id)
    # The run was NOT skipped: crypto is tradable 24/7, so the agent was consulted.
    assert rebalance.rebalance_calls
    assert refreshed.status in (
        EventStatus.SUCCEEDED.value,
        EventStatus.PARTIAL.value,
    )

    # Scope to this rebalance event's trades: the opening allocation also traded
    # AAPL + BTC as an initial rebalance, so filtering by signal type alone would
    # pick those up too.
    trades = paper_service.get_trades_by_event(db_session, rb_event.id)
    rebalance_btc = [t for t in trades if t.ticker == "BTC-USD"]
    assert rebalance_btc  # crypto traded while the equities market was closed

    # The equity was recorded as skipped (equity market closed), never traded in
    # this rebalance.
    rebalance_aapl = [t for t in trades if t.ticker == "AAPL"]
    assert rebalance_aapl == []


def test_run_rebalance_event_closed_market_equity_only_is_skipped(
    db_session: Session,
) -> None:
    # Equity-only session with the market closed -> skipped run, no agent call.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = _ClosedBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="x", target_allocations=[], portfolio_health="healthy"
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SKIPPED.value
    assert rebalance.rebalance_calls == []


# --------------------------------------------------------------------------- #
# Daily-rebalance notifications
# --------------------------------------------------------------------------- #


def _rebalance_to_aapl_msft() -> FakeAIPortfolioAgent:
    """A rebalance agent targeting AAPL+MSFT (exits NVDA), so orders execute."""
    return FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="steady",
            target_allocations=[
                AITargetAllocation(
                    ticker="AAPL",
                    company_name="Apple",
                    allocation_pct=0.5,
                    investment_thesis="keep",
                    confidence=0.9,
                ),
                AITargetAllocation(
                    ticker="MSFT",
                    company_name="Microsoft",
                    allocation_pct=0.5,
                    investment_thesis="keep",
                    confidence=0.9,
                ),
            ],
            portfolio_health="healthy",
        )
    )


def test_run_rebalance_event_notifies_on_executed_orders(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    notifier = RecordingNotifier()

    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session,
        rb_event.id,
        _rebalance_to_aapl_msft(),
        broker,
        provider,
        notifier=notifier,
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value
    assert len(notifier.sent) == 1
    message, title = notifier.sent[0]
    assert "rebalanced" in title
    # NVDA is exited -> a SELL line names it; realized P&L is reported.
    assert "SELL" in message
    assert "NVDA" in message
    assert "Realized P&L" in message


def test_run_rebalance_event_notifies_on_failure(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    notifier = RecordingNotifier()

    rebalance = FakeAIPortfolioAgent(rebalance_error=RuntimeError("rebalance boom"))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, provider, notifier=notifier
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.FAILED.value
    assert len(notifier.sent) == 1
    message, title = notifier.sent[0]
    assert "failed" in title
    assert "boom" in message


def test_run_rebalance_event_market_closed_skip_informs(db_session: Session) -> None:
    # An engaged full run skipped because the market is closed with nothing to trade
    # pushes one informational skip notification (not a trade-success push).
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = _ClosedBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    notifier = RecordingNotifier()

    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="x", target_allocations=[], portfolio_health="healthy"
        )
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, provider, notifier=notifier
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SKIPPED.value
    assert len(notifier.sent) == 1
    message, title = notifier.sent[0]
    assert "skipped" in title.lower()
    assert "market closed" in message.lower()


def test_run_rebalance_event_crypto_only_notifies_labelled_crypto(
    db_session: Session,
) -> None:
    # A crypto-only run that submits orders reuses the daily notification path,
    # labelled so the weekend crypto cadence is distinguishable (task 5.2).
    broker = StubBroker()
    assets_service.add_asset(db_session, "AAPL", _provider(), broker)
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), broker)
    # The build leaves 40% uninvested so the crypto budget (crypto value + cash) can
    # fund a buy when the crypto target later scales to 1.0.
    agent = FakeAIPortfolioAgent(
        build_result=AIPortfolioBuildResult(
            portfolio_name="AI Mixed",
            stocks=[
                AIPortfolioStock(
                    ticker="AAPL",
                    company_name="Apple",
                    allocation_pct=0.3,
                    investment_thesis="x",
                    confidence=0.8,
                ),
                AIPortfolioStock(
                    ticker="BTC-USD",
                    company_name="Bitcoin",
                    allocation_pct=0.3,
                    investment_thesis="y",
                    confidence=0.8,
                ),
            ],
            overall_thesis="t",
            risk_assessment="r",
        )
    )
    build_event = service.create_build_event(
        db_session,
        _params(allocated_capital=50_000.0, asset_types="both"),
    )
    service.run_build_event(db_session, build_event.id, agent, broker, _provider())
    session_id = service.get_event(db_session, build_event.id).session_id
    # Seed the opening allocation (first rebalance) so the session holds AAPL + BTC-USD
    # with ~40% left uninvested per the build weights.
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, _provider())

    notifier = RecordingNotifier()
    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session,
        rb_event.id,
        rebalance,
        broker,
        _provider(),
        notifier=notifier,
        crypto_only=True,
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value
    assert len(notifier.sent) == 1
    _message, title = notifier.sent[0]
    assert "crypto" in title.lower()


def test_run_rebalance_event_crypto_only_skip_informs(db_session: Session) -> None:
    # A crypto-only run skipped before the agent (no crypto, no deployable cash) is
    # an engaged skip: it pushes one informational skip notification naming the
    # portfolio and the reason, not a trade-success push.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    notifier = RecordingNotifier()

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session,
        rb_event.id,
        rebalance,
        broker,
        provider,
        notifier=notifier,
        crypto_only=True,
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SKIPPED.value
    assert rebalance.rebalance_calls == []  # skipped before the agent
    assert len(notifier.sent) == 1
    message, title = notifier.sent[0]
    assert "crypto" in title.lower() and "skipped" in title.lower()
    assert "no crypto" in message.lower()


def _manual_ai_session(
    db_session: Session,
    *,
    allocated: float,
    held: dict[str, tuple[float, float]],
    portfolio_stocks: list[str],
    scope: str = "both",
) -> tuple[object, object]:
    """Create an AI session with a precise ledger and portfolio-target set.

    ``held`` maps ticker -> (shares, price) for the opened ledger positions;
    ``portfolio_stocks`` is the portfolio's end-state target list (may include a
    target the session does not currently hold). ``scope`` freezes the configured
    asset scope in ``session_metadata``.
    """
    portfolio = portfolios_service.create_portfolio(
        db_session, name="AI Manual", stocks=list(portfolio_stocks)
    )
    sess = paper_service.create_session(
        db_session,
        portfolio_id=portfolio.id,
        strategy_key="ai_buy_hold",
        allocated_capital=allocated,
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
    )
    sess.session_metadata = {"asset_types": scope}
    for ticker, (shares, price) in held.items():
        paper_service.apply_fill_to_ledger(
            db_session,
            session_id=sess.id,
            ticker=ticker,
            side=OrderSide.BUY,
            shares=shares,
            price=price,
        )
    db_session.commit()
    return sess, portfolio


def test_run_rebalance_event_buy_only_no_cash_skips_and_informs(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A full run whose plan is buy-only (a target above the current holding, no
    # sells) with no deployable cash beyond the buffer is the first-rebalance-
    # after-build shape: the executor submits nothing, the run is recorded SKIPPED,
    # and one informational skip push is sent (never a trade-success push). Pin the
    # buffer reserve off so deployable cash is exactly the (zero) free cash, and mark
    # the session fully invested (cash 0) with headroom in its total value so the
    # AAPL target rounds up into a BUY rather than a trim.
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.0)
    monkeypatch.setattr(settings, "CRYPTO_FEE_PCT", 0.0)
    broker = StubBroker()
    assets_service.add_asset(db_session, "AAPL", _provider(), broker)
    sess, _ = _manual_ai_session(
        db_session,
        allocated=1_000.0,
        held={"AAPL": (10.0, 100.0)},
        portfolio_stocks=["AAPL"],
    )

    # Size against double the held value (a genuine buy) while pinning free cash to
    # zero, so the plan is buy-only with no deployable cash.
    real_value = paper_service.compute_session_value

    def _fully_invested(
        session: Session, *, session_id: object, broker: object
    ) -> object:
        val = real_value(session, session_id=session_id, broker=broker)
        return replace(val, total_value=val.positions_value * 2, cash_value=0.0)

    monkeypatch.setattr(paper_service, "compute_session_value", _fully_invested)
    notifier = RecordingNotifier()

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("AAPL", 1.0))
    rb_event = service.create_rebalance_event(db_session, sess.id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, _provider(), notifier=notifier
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SKIPPED.value
    # The agent WAS consulted (the skip is decided post-plan, not pre-agent).
    assert rebalance.rebalance_calls
    # Exactly one informational skip push — not a trade-success push.
    assert len(notifier.sent) == 1
    message, title = notifier.sent[0]
    assert "skipped" in title.lower()
    assert "buy-only" in message.lower()
    # No orders submitted: the AAPL position is untouched.
    pos = paper_service.get_open_position(db_session, sess.id, "AAPL")
    assert pos is not None and pos.quantity == pytest.approx(10.0)
    runs = paper_service.get_session_runs(db_session, sess.id, limit=100)
    skipped = next(r for r in runs if r.details and r.details[0].get("skipped"))
    assert skipped.details is not None
    assert skipped.details[0]["reason"] == "buy-only, no deployable cash"


def test_run_rebalance_event_buy_only_with_cash_runs(db_session: Session) -> None:
    # The same buy-only shape but WITH deployable cash proceeds: the session holds
    # AAPL and has idle cash, so targeting AAPL+MSFT deploys the cash into new buys
    # (no sells) and notifies a trade-success push.
    broker = StubBroker()
    assets_service.add_asset(db_session, "AAPL", _provider(), broker)
    assets_service.add_asset(db_session, "MSFT", _provider(), broker)
    sess, _ = _manual_ai_session(
        db_session,
        allocated=50_000.0,
        held={"AAPL": (10.0, 100.0)},  # ~$1k invested, ~$49k idle cash
        portfolio_stocks=["AAPL"],
    )
    notifier = RecordingNotifier()

    rebalance = _rebalance_to_aapl_msft()  # already a FakeAIPortfolioAgent
    rb_event = service.create_rebalance_event(db_session, sess.id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, _provider(), notifier=notifier
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value
    # The idle cash was deployed: MSFT is now held and a trade-success push fired.
    assert paper_service.get_open_position(db_session, sess.id, "MSFT") is not None
    assert len(notifier.sent) == 1
    _message, title = notifier.sent[0]
    assert "rebalanced" in title.lower()


def test_run_rebalance_event_crypto_scoped_shares_only_no_cash_skips(
    db_session: Session,
) -> None:
    # A crypto-scoped (both) session that currently holds only equity shares and has
    # no free cash is skipped before the agent on a crypto-only run: it can neither
    # rotate crypto nor deploy cash, so no agent call, no orders, equities untouched.
    broker = StubBroker()
    assets_service.add_asset(db_session, "AAPL", _provider(), broker)
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), broker)
    sess, _ = _manual_ai_session(
        db_session,
        allocated=1_000.0,
        held={"AAPL": (10.0, 100.0)},  # cash_value == 0
        portfolio_stocks=["AAPL", "BTC-USD"],  # crypto is targeted but unheld
        scope="both",
    )
    notifier = RecordingNotifier()

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0))
    rb_event = service.create_rebalance_event(db_session, sess.id)
    service.run_rebalance_event(
        db_session,
        rb_event.id,
        rebalance,
        broker,
        _provider(),
        notifier=notifier,
        crypto_only=True,
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SKIPPED.value
    assert rebalance.rebalance_calls == []  # skipped before the agent
    # The equity position is left exactly as it was.
    pos = paper_service.get_open_position(db_session, sess.id, "AAPL")
    assert pos is not None and pos.quantity == pytest.approx(10.0)
    assert paper_service.get_open_position(db_session, sess.id, "BTC-USD") is None
    # One informational skip push naming the ACTUAL reason: this session holds
    # equity shares and targets crypto it cannot afford, so the reason is the
    # no-cash one — it must NOT claim "holds no crypto" (it does target crypto).
    assert len(notifier.sent) == 1
    message, title = notifier.sent[0]
    assert "crypto" in title.lower() and "skipped" in title.lower()
    assert "no free cash" in message.lower()
    assert "holds no crypto" not in message.lower()


def test_run_rebalance_event_no_crypto_skip_message_omits_cash_claim(
    db_session: Session,
) -> None:
    # A session that holds and targets NO crypto but has ample free cash is skipped
    # on a crypto-only run purely because there is no crypto. The informational push
    # must state that true reason and must NOT also assert "no free cash" (it has
    # plenty) — that false conflation is the confusing-notification bug this guards.
    broker = StubBroker()
    assets_service.add_asset(db_session, "AAPL", _provider(), broker)
    sess, _ = _manual_ai_session(
        db_session,
        allocated=1_000.0,
        held={"AAPL": (5.0, 100.0)},  # $500 in AAPL, $500 free cash
        portfolio_stocks=["AAPL"],  # no crypto held or targeted
        scope="both",
    )
    notifier = RecordingNotifier()

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("AAPL", 1.0))
    rb_event = service.create_rebalance_event(db_session, sess.id)
    service.run_rebalance_event(
        db_session,
        rb_event.id,
        rebalance,
        broker,
        _provider(),
        notifier=notifier,
        crypto_only=True,
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SKIPPED.value
    assert rebalance.rebalance_calls == []  # skipped before the agent
    assert len(notifier.sent) == 1
    message, _title = notifier.sent[0]
    assert "holds no crypto" in message.lower()
    assert "no free cash" not in message.lower()


def test_run_rebalance_event_crypto_scoped_idle_cash_deploys(
    db_session: Session,
) -> None:
    # The same crypto-scoped-but-shares-only session with idle cash proceeds: the
    # run is engaged (agent consulted) so the cash can be deployed into crypto.
    broker = StubBroker()
    assets_service.add_asset(db_session, "AAPL", _provider(), broker)
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), broker)
    sess, _ = _manual_ai_session(
        db_session,
        allocated=50_000.0,
        held={"AAPL": (10.0, 100.0)},  # ~$49k idle cash to deploy into crypto
        portfolio_stocks=["AAPL", "BTC-USD"],
        scope="both",
    )

    rebalance = FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0))
    rb_event = service.create_rebalance_event(db_session, sess.id)
    service.run_rebalance_event(
        db_session, rb_event.id, rebalance, broker, _provider(), crypto_only=True
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value
    assert rebalance.rebalance_calls  # engaged: the agent was consulted
    # The idle cash was deployed into the crypto target.
    assert paper_service.get_open_position(db_session, sess.id, "BTC-USD") is not None


def test_run_rebalance_event_notifier_failure_does_not_fail_rebalance(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    notifier = RecordingNotifier(raises=True)

    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session,
        rb_event.id,
        _rebalance_to_aapl_msft(),
        broker,
        provider,
        notifier=notifier,
    )

    refreshed = service.get_event(db_session, rb_event.id)
    # The notifier raised, but the rebalance still succeeded.
    assert refreshed.status == EventStatus.SUCCEEDED.value
    assert len(notifier.sent) == 1


def test_run_rebalance_event_no_notifier_is_silent(db_session: Session) -> None:
    # Manual path: no notifier supplied -> no notification, no error.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, _rebalance_to_aapl_msft(), broker, provider
    )

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value


def test_get_inflight_rebalance_event(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    assert service.get_inflight_rebalance_event(db_session, session_id) is None
    rb_event = service.create_rebalance_event(db_session, session_id)
    inflight = service.get_inflight_rebalance_event(db_session, session_id)
    assert inflight is not None
    assert inflight.id == rb_event.id


# --------------------------------------------------------------------------- #
# Audit trail: run ↔ trade/position links and research persistence
# --------------------------------------------------------------------------- #


def test_opening_rebalance_stamps_event_id_and_persists_research(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(
        build_result=_build_result("AAPL", "MSFT"),
        research_queries=["AAPL outlook", "MSFT outlook"],
    )
    event = service.create_build_event(db_session, _params())

    # The research transcript is persisted on the rebalance event (the opening
    # allocation does the researching, not the build shell).
    rebalance_event = _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), provider
    )

    assert rebalance_event.research is not None
    assert [r["query"] for r in rebalance_event.research] == [
        "AAPL outlook",
        "MSFT outlook",
    ]

    # Every opening trade references the rebalance run that produced it.
    trades = paper_service.get_trades_by_event(db_session, rebalance_event.id)
    assert {t.ticker for t in trades} == {"AAPL", "MSFT"}
    assert all(t.ai_portfolio_event_id == rebalance_event.id for t in trades)


def test_opening_rebalance_persists_partial_research_on_failure(
    db_session: Session,
) -> None:
    # The agent researches, then fails on the opening allocation: the research
    # captured before the failure must still be persisted on the (failed) rebalance
    # event.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(
        rebalance_error=RuntimeError("agent boom"),
        research_queries=["searched before crash"],
    )
    event = service.create_build_event(db_session, _params())

    rebalance_event = _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), provider
    )

    assert rebalance_event.status == EventStatus.FAILED.value
    assert rebalance_event.research is not None
    assert [r["query"] for r in rebalance_event.research] == ["searched before crash"]


def test_run_rebalance_event_stamps_event_id_on_trades_and_closed_positions(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    rebalance = _rebalance_to_aapl_msft()
    rebalance._research_queries = ["market check"]  # emit one research entry
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SUCCEEDED.value
    assert refreshed.research is not None
    assert [r["query"] for r in refreshed.research] == ["market check"]

    # NVDA exit -> a closed position linked to this rebalance event.
    closed = paper_service.get_closed_positions_by_event(db_session, rb_event.id)
    assert any(c.ticker == "NVDA" for c in closed)
    assert all(c.ai_portfolio_event_id == rb_event.id for c in closed)

    # Opening trades from the rebalance also reference the event.
    trades = paper_service.get_trades_by_event(db_session, rb_event.id)
    assert trades
    assert all(t.ai_portfolio_event_id == rb_event.id for t in trades)


def test_skipped_rebalance_records_no_research(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = _ClosedBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    rebalance = FakeAIPortfolioAgent(
        rebalance_result=AIRebalanceResult(
            evaluation_summary="x", target_allocations=[], portfolio_health="healthy"
        ),
        research_queries=["should never run"],
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.SKIPPED.value
    # The agent was never consulted, so no research was captured.
    assert rebalance.rebalance_calls == []
    assert refreshed.research is None


def test_list_and_count_ai_runs_across_sessions(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    # _seed_session records a build event AND its initial rebalance event.
    session_id, _ = _seed_session(db_session, broker, provider)
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, _rebalance_to_aapl_msft(), broker, provider
    )

    # The build, its initial rebalance, and the explicit rebalance are all listed.
    runs = service.list_ai_runs(db_session)
    assert len(runs) == 3
    assert runs[0].created_at >= runs[1].created_at
    assert service.count_ai_runs(db_session) == 3

    # Filter by event type: one build, two rebalances (initial + explicit).
    builds = service.list_ai_runs(db_session, event_type=EventType.BUILD)
    assert [e.event_type for e in builds] == [EventType.BUILD.value]
    assert service.count_ai_runs(db_session, event_type=EventType.REBALANCE) == 2

    # Filter by status: all three succeeded (market open, all orders filled).
    succeeded = service.count_ai_runs(db_session, status=EventStatus.SUCCEEDED)
    assert succeeded == 3


# --------------------------------------------------------------------------- #
# Daily value snapshots + Pushover report
# --------------------------------------------------------------------------- #


def _held_ai_session(
    db_session: Session, name: str, ticker: str
) -> object:
    """An active AI session holding one open ledger position."""
    portfolio = portfolios_service.create_portfolio(
        db_session, name=name, stocks=[ticker]
    )
    sess = paper_service.create_session(
        db_session,
        portfolio_id=portfolio.id,
        strategy_key="ai_buy_hold",
        allocated_capital=100_000.0, rebalance_prompt_version=1, crypto_rebalance_prompt_version=1, benchmark=Benchmark.SP500)
    paper_service.apply_fill_to_ledger(
        db_session,
        session_id=sess.id,
        ticker=ticker,
        side=OrderSide.BUY,
        shares=10,
        price=100.0,
    )
    return sess


def test_snapshot_all_sessions_targets_only_active_ai(db_session: Session) -> None:
    broker = StubBroker()
    notifier = RecordingNotifier()

    ai_active = _held_ai_session(db_session, "AI Growth", "AAPL")

    # A non-AI active session must be ignored.
    non_ai_portfolio = portfolios_service.create_portfolio(
        db_session, name="Manual", stocks=["MSFT"]
    )
    paper_service.create_session(
        db_session,
        portfolio_id=non_ai_portfolio.id,
        strategy_key="momentum", rebalance_prompt_version=1, crypto_rebalance_prompt_version=1, benchmark=Benchmark.SP500)

    # A stopped AI session must be ignored (not active).
    stopped = _held_ai_session(db_session, "AI Retired", "TSLA")
    paper_service.update_session_status(
        db_session, stopped.id, SessionStatus.STOPPED
    )

    # An earlier snapshot gives the best/worst line a prior price to compare the
    # day's move against (the line is omitted on a session's very first report).
    paper_service.record_value_snapshot(
        db_session, session_id=ai_active.id, as_of=date(2026, 1, 2), broker=broker
    )

    ids = service.snapshot_all_sessions(
        db_session, broker=broker, notifier=notifier, as_of=date(2026, 1, 5)
    )

    assert ids == [ai_active.id]
    # Snapshots persisted only for the active AI session: the seeded prior plus today.
    snaps = paper_service.list_value_snapshots(db_session, session_id=ai_active.id)
    assert len(snaps) == 2
    # One per-session report was sent: the portfolio name titles it and the body
    # carries the headline KPIs plus that session's best/worst holding.
    assert len(notifier.sent) == 1
    message, title = notifier.sent[0]
    assert title == "Cadence: AI Growth daily P&L"
    assert "Total return:" in message
    assert "Sharpe:" in message
    # Unallocated cash is surfaced: $100k allocated − $1,000 spent on 10 AAPL @ $100.
    assert "Cash $99,000.00" in message
    assert "Best:" in message and "Worst:" in message
    assert "AAPL" in message


def test_snapshot_all_sessions_survives_notifier_failure(
    db_session: Session,
) -> None:
    broker = StubBroker()
    notifier = RecordingNotifier(raises=True)
    ai_active = _held_ai_session(db_session, "AI Growth", "AAPL")

    # A raising notifier must not fail the job; snapshots still persist.
    ids = service.snapshot_all_sessions(
        db_session, broker=broker, notifier=notifier, as_of=date(2026, 1, 5)
    )

    assert ids == [ai_active.id]
    assert len(notifier.sent) == 1  # send was attempted (and raised)
    snaps = paper_service.list_value_snapshots(db_session, session_id=ai_active.id)
    assert len(snaps) == 1


def _scoped_held_ai_session(
    db_session: Session, name: str, ticker: str, scope: str
) -> object:
    """An active AI session holding one position, with a frozen configured scope."""
    sess = _held_ai_session(db_session, name, ticker)
    sess.session_metadata = {"asset_types": scope}
    db_session.commit()
    return sess


def _held_crypto_ai_session(db_session: Session, name: str) -> object:
    """An active AI session that actually holds an open crypto position.

    Seeds a crypto (``category == CRYPTO``) asset into the universe and opens a
    ledger position in it, so the weekend snapshot gate (which keys on actual
    crypto holdings, not configured scope) selects the session.
    """
    assets_service.add_asset(db_session, "BTC-USD", _crypto_provider(), StubBroker())
    return _held_ai_session(db_session, name, "BTC-USD")


# A Saturday and a Monday in the snapshot timezone (calendar weekend detection).
_WEEKEND = date(2026, 1, 3)
_WEEKDAY = date(2026, 1, 5)


def test_snapshot_all_sessions_weekend_skips_sessions_without_crypto_holdings(
    db_session: Session,
) -> None:
    broker = StubBroker()
    notifier = RecordingNotifier()
    stocks_only = _scoped_held_ai_session(db_session, "AI Stocks", "AAPL", "stocks")
    # Configured to allow crypto ("both"), but holds no crypto position: the weekend
    # gate keys on actual holdings, not scope, so this session is skipped too.
    crypto_allowed_no_holdings = _scoped_held_ai_session(
        db_session, "AI Both", "MSFT", "both"
    )
    crypto = _held_crypto_ai_session(db_session, "AI Crypto")

    ids = service.snapshot_all_sessions(
        db_session, broker=broker, notifier=notifier, as_of=_WEEKEND
    )

    # Only the session that currently holds crypto is snapshotted on the weekend...
    assert stocks_only.id not in ids
    assert crypto_allowed_no_holdings.id not in ids
    assert crypto.id in ids
    assert (
        paper_service.list_value_snapshots(db_session, session_id=stocks_only.id) == []
    )
    assert (
        paper_service.list_value_snapshots(
            db_session, session_id=crypto_allowed_no_holdings.id
        )
        == []
    )
    assert len(
        paper_service.list_value_snapshots(db_session, session_id=crypto.id)
    ) == 1
    # ...and no notification is sent for the skipped sessions: the one push is crypto.
    assert len(notifier.sent) == 1
    _message, title = notifier.sent[0]
    assert title == "Cadence: AI Crypto daily P&L"


def test_snapshot_all_sessions_weekday_snapshots_all_scopes(
    db_session: Session,
) -> None:
    broker = StubBroker()
    notifier = RecordingNotifier()
    stocks_only = _scoped_held_ai_session(db_session, "AI Stocks", "AAPL", "stocks")
    crypto = _scoped_held_ai_session(db_session, "AI Crypto", "MSFT", "both")

    ids = service.snapshot_all_sessions(
        db_session, broker=broker, notifier=notifier, as_of=_WEEKDAY
    )

    # On a weekday every active AI session snapshots + notifies, scope regardless.
    assert set(ids) == {stocks_only.id, crypto.id}
    assert len(
        paper_service.list_value_snapshots(db_session, session_id=stocks_only.id)
    ) == 1
    assert len(notifier.sent) == 2


def _snap(positions: list[dict[str, object]]) -> SimpleNamespace:
    """A lightweight value-snapshot stand-in exposing only ``.positions``."""
    return SimpleNamespace(positions=positions)


def test_daily_change_holdings_uses_price_move_not_cost_basis() -> None:
    # Two sessions hold MSFT at a different avg cost (different return_pct), but the
    # same today/prior price. The daily change must be identical and driven only by
    # price — not by cost basis.
    prior = _snap([{"ticker": "MSFT", "price": 100.0}])
    session_a = _snap([{"ticker": "MSFT", "price": 102.0, "return_pct": -0.0109}])
    session_b = _snap([{"ticker": "MSFT", "price": 102.0, "return_pct": 0.0208}])

    holdings_a = snapshots._daily_change_holdings(session_a, prior)
    holdings_b = snapshots._daily_change_holdings(session_b, prior)

    assert holdings_a == [("MSFT", pytest.approx(0.02))]
    assert holdings_b == [("MSFT", pytest.approx(0.02))]
    assert holdings_a == holdings_b


def test_daily_change_holdings_no_prior_snapshot_is_empty() -> None:
    today = _snap([{"ticker": "AAPL", "price": 110.0}])
    assert snapshots._daily_change_holdings(today, None) == []


def test_daily_change_holdings_excludes_assets_without_a_comparable_prior() -> None:
    prior = _snap(
        [
            {"ticker": "AAPL", "price": 100.0},
            {"ticker": "KO", "price": 0.0},  # non-positive prior price -> excluded
        ]
    )
    today = _snap(
        [
            {"ticker": "AAPL", "price": 103.0},  # comparable
            {"ticker": "NVDA", "price": 500.0},  # opened today, absent from prior
            {"ticker": "KO", "price": 60.0},  # prior price not positive
        ]
    )

    holdings = snapshots._daily_change_holdings(today, prior)

    assert holdings == [("AAPL", pytest.approx(0.03))]


def test_daily_change_holdings_all_excluded_is_empty() -> None:
    prior = _snap([{"ticker": "AAPL", "price": 100.0}])
    today = _snap([{"ticker": "NVDA", "price": 500.0}])  # none comparable
    assert snapshots._daily_change_holdings(today, prior) == []


def test_snapshot_report_omits_best_worst_on_first_report(
    db_session: Session,
) -> None:
    broker = StubBroker()
    notifier = RecordingNotifier()
    _held_ai_session(db_session, "AI Growth", "AAPL")

    # No prior snapshot exists: the session's first report carries no best/worst line.
    service.snapshot_all_sessions(
        db_session, broker=broker, notifier=notifier, as_of=date(2026, 1, 5)
    )

    message, _ = notifier.sent[0]
    assert "Best:" not in message and "Worst:" not in message


def test_snapshot_report_same_ticker_same_change_across_sessions(
    db_session: Session,
) -> None:
    broker = StubBroker()
    notifier = RecordingNotifier()
    # Two sessions hold the same ticker bought at different prices (different cost
    # basis), each with a prior snapshot to compare against.
    sess_a = _held_ai_session(db_session, "AI One", "MSFT")
    portfolio_b = portfolios_service.create_portfolio(
        db_session, name="AI Two", stocks=["MSFT"]
    )
    sess_b = paper_service.create_session(
        db_session,
        portfolio_id=portfolio_b.id,
        strategy_key="ai_buy_hold",
        allocated_capital=100_000.0,
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
    )
    paper_service.apply_fill_to_ledger(
        db_session,
        session_id=sess_b.id,
        ticker="MSFT",
        side=OrderSide.BUY,
        shares=5,
        price=250.0,  # different cost basis than sess_a's 100.0
    )
    for sess in (sess_a, sess_b):
        paper_service.record_value_snapshot(
            db_session, session_id=sess.id, as_of=date(2026, 1, 2), broker=broker
        )

    service.snapshot_all_sessions(
        db_session, broker=broker, notifier=notifier, as_of=date(2026, 1, 5)
    )

    # Both pushes report the same MSFT daily change (StubBroker prices by symbol, so
    # the move is identical) — not each session's since-entry return.
    by_title = {title: message for message, title in notifier.sent}

    def _best_line(message: str) -> str:
        return next(
            ln for ln in message.splitlines() if ln.startswith("Best:")
        )

    line_a = _best_line(by_title["Cadence: AI One daily P&L"])
    line_b = _best_line(by_title["Cadence: AI Two daily P&L"])
    assert "MSFT" in line_a and "MSFT" in line_b
    assert line_a == line_b


# --------------------------------------------------------------------------- #
# Build benchmark selection (7.1) + daily-report comparison (8.1)
# --------------------------------------------------------------------------- #


def test_run_build_event_defaults_benchmark_to_sp500(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())  # benchmark omitted

    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.benchmark == Benchmark.SP500.value


def test_run_build_event_uses_supplied_benchmark(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params(benchmark="DJIA"))

    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.benchmark == Benchmark.DJIA.value


def test_snapshot_report_includes_benchmark_comparison(db_session: Session) -> None:
    broker = StubBroker()
    notifier = RecordingNotifier()
    ai_active = _held_ai_session(db_session, "AI Growth", "AAPL")

    # An earlier snapshot anchors the benchmark start; prices bracket the window.
    start = date(2026, 1, 2)
    as_of = date(2026, 1, 5)
    paper_service.record_value_snapshot(
        db_session, session_id=ai_active.id, as_of=start, broker=broker
    )
    db_session.add(BenchmarkPrice(benchmark="SP500", price_date=start, close=100.0))
    db_session.add(BenchmarkPrice(benchmark="SP500", price_date=as_of, close=110.0))
    db_session.commit()

    service.snapshot_all_sessions(
        db_session, broker=broker, notifier=notifier, as_of=as_of
    )

    message, _ = notifier.sent[0]
    # The per-session line carries the benchmark comparison (display name + excess).
    assert "vs S&P 500" in message
    assert "excess" in message


def test_snapshot_report_omits_benchmark_when_unavailable(
    db_session: Session,
) -> None:
    broker = StubBroker()
    notifier = RecordingNotifier()
    _held_ai_session(db_session, "AI Growth", "AAPL")

    # No benchmark prices stored -> the comparison suffix is omitted gracefully.
    service.snapshot_all_sessions(
        db_session, broker=broker, notifier=notifier, as_of=date(2026, 1, 5)
    )

    message, title = notifier.sent[0]
    assert title == "Cadence: AI Growth daily P&L"
    assert "vs S&P 500" not in message


# --------------------------------------------------------------------------- #
# Daily-run learning snapshot (backend-only consolidation after the P&L job).
# --------------------------------------------------------------------------- #


def _record_day_rebalance_event(
    db_session: Session,
    session_row: object,
    *,
    as_of: date,
    ticker: str,
) -> AIPortfolioEvent:
    """A rebalance event dated to ``as_of`` plus one reconciled filled trade."""
    created = datetime(as_of.year, as_of.month, as_of.day, 16, 30, tzinfo=UTC)
    event = AIPortfolioEvent(
        session_id=session_row.id,
        portfolio_id=session_row.portfolio_id,
        event_type=EventType.REBALANCE.value,
        status=EventStatus.SUCCEEDED.value,
        result_payload={"thesis": "buy the dip", "confidence": 0.8},
        trend_context={"candidates": [{"ticker": ticker, "rsi_14": 55.0}]},
        run_stats={"orders": {"executed": 1, "total": 1}, "realized_pnl": 12.5},
        created_at=created,
    )
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)
    paper_service.record_trade(
        db_session,
        session_id=session_row.id,
        ticker=ticker,
        side=OrderSide.BUY,
        quantity=5,
        price=100.0,
        signal_type="entry",
        asset_class=AssetClass.EQUITY,
        order_id="o-1",
        order_status=OrderStatus.FILLED,
        filled_price=101.25,
        filled_at=created,
        ai_portfolio_event_id=event.id,
    )
    return event


def test_assemble_daily_run_snapshots_consolidates_a_run(
    db_session: Session,
) -> None:
    broker = StubBroker()
    as_of = date(2026, 1, 5)
    sess = _held_ai_session(db_session, "AI Growth", "AAPL")
    event = _record_day_rebalance_event(db_session, sess, as_of=as_of, ticker="AAPL")
    paper_service.record_value_snapshot(
        db_session, session_id=sess.id, as_of=as_of, broker=broker
    )

    recorded = service.assemble_daily_run_snapshots(db_session, as_of=as_of)

    assert recorded == [sess.id]
    row = paper_service.get_daily_run_snapshot(
        db_session, session_id=sess.id, run_date=as_of
    )
    assert row is not None
    assert row.portfolio_id == sess.portfolio_id
    assert row.ai_portfolio_event_id == event.id
    doc = row.document
    # Run portion carries reasoning, indicator values, and run stats.
    assert doc["run"]["result_payload"] == {"thesis": "buy the dip", "confidence": 0.8}
    assert doc["run"]["trend_context"]["candidates"][0]["rsi_14"] == 55.0
    assert doc["run"]["run_stats"]["realized_pnl"] == 12.5
    # Orders carry the reconciled filled price, not just the decided price.
    assert len(doc["orders"]) == 1
    assert doc["orders_count"] == 1
    order = doc["orders"][0]
    assert order["ticker"] == "AAPL"
    assert order["filled_price"] == 101.25
    assert order["order_status"] == OrderStatus.FILLED.value
    # Equity fills are free, so both the per-order fee and the day's total are zero.
    assert order["fee"] == 0.0
    assert doc["fees_total"] == 0.0
    # Valuation carries the day's P&L from the value snapshot.
    assert "total_value" in doc["valuation"]
    assert "daily_pnl" in doc["valuation"]


def test_assemble_daily_run_snapshots_carries_crypto_fees(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "CRYPTO_FEE_PCT", 0.0025)
    broker = StubBroker()
    as_of = date(2026, 1, 5)
    sess = _held_ai_session(db_session, "AI Crypto", "AAPL")
    created = datetime(as_of.year, as_of.month, as_of.day, 16, 30, tzinfo=UTC)
    event = AIPortfolioEvent(
        session_id=sess.id,
        portfolio_id=sess.portfolio_id,
        event_type=EventType.REBALANCE.value,
        status=EventStatus.SUCCEEDED.value,
        result_payload={"thesis": "accumulate"},
        run_stats={"orders": {"executed": 1, "total": 1}, "realized_pnl": 0.0},
        created_at=created,
    )
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)
    paper_service.record_trade(
        db_session,
        session_id=sess.id,
        ticker="BTC-USD",
        side=OrderSide.BUY,
        quantity=2.0,
        price=100.0,
        signal_type="entry",
        asset_class=AssetClass.CRYPTO,
        order_id="o-1",
        order_status=OrderStatus.FILLED,
        filled_price=150.0,
        filled_at=created,
        ai_portfolio_event_id=event.id,
    )
    paper_service.record_value_snapshot(
        db_session, session_id=sess.id, as_of=as_of, broker=broker
    )

    service.assemble_daily_run_snapshots(db_session, as_of=as_of)

    row = paper_service.get_daily_run_snapshot(
        db_session, session_id=sess.id, run_date=as_of
    )
    assert row is not None
    expected_fee = 0.0025 * 2.0 * 150.0
    # The per-order fee and the day's total both reflect the crypto fill's cost.
    assert row.document["orders"][0]["fee"] == pytest.approx(expected_fee)
    assert row.document["fees_total"] == pytest.approx(expected_fee)


def test_assemble_daily_run_snapshots_is_idempotent(db_session: Session) -> None:
    broker = StubBroker()
    as_of = date(2026, 1, 5)
    sess = _held_ai_session(db_session, "AI Growth", "AAPL")
    _record_day_rebalance_event(db_session, sess, as_of=as_of, ticker="AAPL")
    paper_service.record_value_snapshot(
        db_session, session_id=sess.id, as_of=as_of, broker=broker
    )

    service.assemble_daily_run_snapshots(db_session, as_of=as_of)
    service.assemble_daily_run_snapshots(db_session, as_of=as_of)

    rows = list(
        db_session.execute(
            select(SessionDailyRunSnapshot).where(
                SessionDailyRunSnapshot.session_id == sess.id
            )
        ).scalars()
    )
    assert len(rows) == 1


def test_assemble_daily_run_snapshots_day_without_a_run(db_session: Session) -> None:
    broker = StubBroker()
    as_of = date(2026, 1, 5)
    sess = _held_ai_session(db_session, "AI Growth", "AAPL")
    # Value snapshot exists but no rebalance event was recorded for the day.
    paper_service.record_value_snapshot(
        db_session, session_id=sess.id, as_of=as_of, broker=broker
    )

    recorded = service.assemble_daily_run_snapshots(db_session, as_of=as_of)

    assert recorded == [sess.id]
    row = paper_service.get_daily_run_snapshot(
        db_session, session_id=sess.id, run_date=as_of
    )
    assert row is not None
    assert row.ai_portfolio_event_id is None
    assert row.document["run"] is None
    assert row.document["orders"] == []
    assert row.document["orders_count"] == 0
    assert row.document["fees_total"] == 0.0
    assert "daily_pnl" in row.document["valuation"]


def test_assemble_daily_run_snapshots_skips_sessions_without_a_snapshot(
    db_session: Session,
) -> None:
    as_of = date(2026, 1, 5)
    sess = _held_ai_session(db_session, "AI Growth", "AAPL")
    # No value snapshot recorded for the day -> the session is skipped entirely.
    recorded = service.assemble_daily_run_snapshots(db_session, as_of=as_of)

    assert recorded == []
    assert (
        paper_service.get_daily_run_snapshot(
            db_session, session_id=sess.id, run_date=as_of
        )
        is None
    )


def test_assemble_daily_run_snapshots_best_effort_per_session(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker = StubBroker()
    as_of = date(2026, 1, 5)
    failing = _held_ai_session(db_session, "AI Boom", "AAPL")
    healthy = _held_ai_session(db_session, "AI Growth", "MSFT")
    for sess in (failing, healthy):
        paper_service.record_value_snapshot(
            db_session, session_id=sess.id, as_of=as_of, broker=broker
        )

    # Make assembly raise for exactly one session; the batch must still record the rest.
    real_assemble = snapshots._assemble_session_daily_run

    def flaky(session: Session, session_row: object, run_date: date) -> bool:
        if session_row.id == failing.id:
            raise RuntimeError("boom")
        return real_assemble(session, session_row, run_date)

    monkeypatch.setattr(snapshots, "_assemble_session_daily_run", flaky)

    recorded = service.assemble_daily_run_snapshots(db_session, as_of=as_of)

    assert recorded == [healthy.id]
    assert (
        paper_service.get_daily_run_snapshot(
            db_session, session_id=healthy.id, run_date=as_of
        )
        is not None
    )
    assert (
        paper_service.get_daily_run_snapshot(
            db_session, session_id=failing.id, run_date=as_of
        )
        is None
    )


def test_assemble_daily_run_snapshots_weekend_skips_sessions_without_crypto(
    db_session: Session,
) -> None:
    broker = StubBroker()
    stocks_only = _scoped_held_ai_session(db_session, "AI Stocks", "AAPL", "stocks")
    # Crypto-allowed by config but holds no crypto: skipped like the stocks-only one.
    crypto_allowed_no_holdings = _scoped_held_ai_session(
        db_session, "AI Both", "MSFT", "both"
    )
    crypto = _held_crypto_ai_session(db_session, "AI Crypto")
    # Only the crypto-holding session is snapshotted on a weekend (mirrors P&L job).
    paper_service.record_value_snapshot(
        db_session, session_id=crypto.id, as_of=_WEEKEND, broker=broker
    )

    recorded = service.assemble_daily_run_snapshots(db_session, as_of=_WEEKEND)

    assert recorded == [crypto.id]
    assert stocks_only.id not in recorded
    assert crypto_allowed_no_holdings.id not in recorded


# --------------------------------------------------------------------------- #
# Technical-indicator trend gate (v3): candidate hard-filter, holdings context,
# and per-run trend-decision context.
# --------------------------------------------------------------------------- #


def _seed_trend_prompt(db_session: Session) -> None:
    """Seed the trend (v3) rebalance prompt so builds/rebalances gate."""
    db_session.add(
        RebalancePrompt(
            version=TREND_PROMPT_VERSION,
            instructions="v3 trend instructions {max_new_assets}",
            input_template=(
                "v3 {risk_profile} {candidates_json} {holdings_json} "
                "{account_summary_json}"
            ),
        )
    )
    db_session.flush()


def _seed_snapshot(
    db_session: Session,
    ticker: str,
    *,
    gate_pass: bool = True,
    regime_pass: bool = True,
    momentum_pass: bool = True,
    rsi_rollover: bool = False,
) -> None:
    """Attach a technical-indicator snapshot to an existing universe asset."""
    asset = db_session.execute(
        select(Asset).where(Asset.ticker == ticker)
    ).scalar_one()
    db_session.add(
        TechnicalIndicator(
            asset_id=asset.id,
            trading_date=date(2026, 1, 2),
            close=100.0,
            sma_50=95.0,
            sma_200=90.0,
            close_sma200=1.11,
            sma50_sma200=1.05,
            sma200_slope=0.5,
            rsi_14=60.0,
            roc_120=0.2,
            macd_hist=0.3,
            gate_pass=gate_pass,
            regime_pass=regime_pass,
            momentum_pass=momentum_pass,
            obv_rising=True,
            rev_macd_hist_rollover=False,
            rev_rsi_rollover=rsi_rollover,
            rev_return_decel=False,
            rev_obv_price_divergence=False,
            rev_sma200_slope_flattening=False,
        )
    )
    db_session.flush()


def test_run_build_event_gates_candidates_and_records_trend_context(
    db_session: Session,
) -> None:
    # A v3-active build hard-filters the candidate set: only assets whose stored
    # snapshot passes the gate reach the AI; failing / snapshot-less assets are
    # dropped and recorded in the per-run trend context.
    provider = _seed_universe(db_session, "AAPL", "MSFT", "GOOG")
    _seed_trend_prompt(db_session)
    _seed_snapshot(db_session, "AAPL", gate_pass=True)
    _seed_snapshot(db_session, "MSFT", gate_pass=False, regime_pass=False)
    # GOOG intentionally has no snapshot -> dropped as "no snapshot".

    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL"))
    event = service.create_build_event(
        db_session, _params(use_technical_indicators=True)
    )
    rebalance_event = _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), provider
    )

    # Only the gate-passing AAPL is shown to the AI, and it carries indicators. The
    # gating happens on the opening allocation (the first rebalance).
    assert agent.rebalance_calls
    candidates = agent.rebalance_calls[0]["candidates"]
    assert {c["ticker"] for c in candidates} == {"AAPL"}
    assert "indicators" in candidates[0]

    ctx = rebalance_event.trend_context
    assert ctx is not None
    dropped = {d["ticker"]: d["reason"] for d in ctx["dropped_candidates"]}
    assert set(dropped) == {"MSFT", "GOOG"}
    assert dropped["GOOG"] == "no snapshot"
    assert "regime" in dropped["MSFT"]
    assert {c["ticker"] for c in ctx["candidates"]} == {"AAPL"}
    assert ctx["holdings"] == []  # a fresh opening allocation holds nothing yet


def test_run_build_event_pre_v3_records_no_trend_context(
    db_session: Session,
) -> None:
    # The conftest seeds only v1, so the opening allocation performs no gating: every
    # asset is a candidate (no indicator payload) and no trend context is recorded.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())

    rebalance_event = _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), provider
    )

    assert agent.rebalance_calls
    candidates = agent.rebalance_calls[0]["candidates"]
    assert {c["ticker"] for c in candidates} == {"AAPL", "MSFT"}
    assert all("indicators" not in c for c in candidates)

    assert rebalance_event.trend_context is None


def _seed_gated_session(
    db_session: Session, broker: StubBroker, provider: FakeMarketDataProvider
) -> object:
    """Build a v3-gated 3-holding session (AAPL, MSFT, NVDA all gate-passing)."""
    _seed_universe(db_session, "AAPL", "MSFT", "NVDA")
    _seed_trend_prompt(db_session)
    for ticker in ("AAPL", "MSFT", "NVDA"):
        _seed_snapshot(db_session, ticker, gate_pass=True)
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT", "NVDA"))
    build_event = service.create_build_event(
        db_session,
        _params(
            allocated_capital=50_000.0,
            use_technical_indicators=True,
        ),
    )
    service.run_build_event(db_session, build_event.id, agent, broker, provider)
    session_id = service.get_event(db_session, build_event.id).session_id
    # A build now creates only an empty, enrolled shell; seed the opening allocation
    # explicitly (the gate-passing picks allocate on the first rebalance).
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, provider)
    return session_id


def test_run_rebalance_event_gates_candidates_and_annotates_holdings(
    db_session: Session,
) -> None:
    provider = _provider()
    broker = StubBroker()
    session_id = _seed_gated_session(db_session, broker, provider)
    assert (
        paper_service.get_session(db_session, session_id).rebalance_prompt_version
        == TREND_PROMPT_VERSION
    )

    # Two extra candidates enter the universe post-build: one fails the gate, one
    # has no snapshot. Both must be dropped from the AI's candidate set.
    assets_service.add_asset(db_session, "TSLA", provider, broker)
    assets_service.add_asset(db_session, "AMZN", provider, broker)
    _seed_snapshot(db_session, "TSLA", gate_pass=False, momentum_pass=False)
    # AMZN has no snapshot.

    rebalance = _noop_rebalance()
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls
    call = rebalance.rebalance_calls[0]
    # TSLA (fail) and AMZN (no snapshot) are hidden; only gate-passers remain.
    assert {c["ticker"] for c in call["candidates"]} == {"AAPL", "MSFT", "NVDA"}
    # Every holding carries its indicator + reversal payload (no hard exit).
    assert call["holdings"]
    for holding in call["holdings"]:
        assert holding["indicators"] is not None
        assert holding["reversal_flags"] is not None

    refreshed = service.get_event(db_session, rb_event.id)
    ctx = refreshed.trend_context
    assert ctx is not None
    dropped = {d["ticker"]: d["reason"] for d in ctx["dropped_candidates"]}
    assert set(dropped) == {"TSLA", "AMZN"}
    assert dropped["AMZN"] == "no snapshot"
    assert {h["ticker"] for h in ctx["holdings"]} == {"AAPL", "MSFT", "NVDA"}


def test_run_rebalance_event_persists_trend_context_on_failure(
    db_session: Session,
) -> None:
    provider = _provider()
    broker = StubBroker()
    session_id = _seed_gated_session(db_session, broker, provider)

    # The agent raises mid-run, after the trend context has been assembled.
    rebalance = FakeAIPortfolioAgent(rebalance_error=RuntimeError("rebalance boom"))
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.status == EventStatus.FAILED.value
    # The context captured before the failure is still persisted for review.
    assert refreshed.trend_context is not None
    assert {h["ticker"] for h in refreshed.trend_context["holdings"]} == {
        "AAPL",
        "MSFT",
        "NVDA",
    }


def test_run_rebalance_event_pre_v3_records_no_trend_context(
    db_session: Session,
) -> None:
    # A session frozen to the conftest v1 prompt performs no gating: holdings carry
    # no indicator payload and the event records no trend context.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    rebalance = _noop_rebalance()
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls
    for holding in rebalance.rebalance_calls[0]["holdings"]:
        assert "indicators" not in holding
        assert "reversal_flags" not in holding

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.trend_context is None


# --------------------------------------------------------------------------- #
# Technical-indicator opt-in: the trend strategy is off by default and disabled
# for both build and rebalance unless the session opted in at build time.
# --------------------------------------------------------------------------- #


def test_run_build_event_opted_out_ignores_trend_gate(
    db_session: Session,
) -> None:
    # Even with the trend prompt active and gating snapshots stored, a build that
    # did not opt in (the default) applies no gate: every in-scope asset reaches the
    # AI without indicator annotations, and no trend context is recorded.
    provider = _seed_universe(db_session, "AAPL", "MSFT", "GOOG")
    _seed_trend_prompt(db_session)
    _seed_snapshot(db_session, "AAPL", gate_pass=True)
    _seed_snapshot(db_session, "MSFT", gate_pass=False, regime_pass=False)
    # GOOG has no snapshot; it would be dropped as "no snapshot" if gated.

    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL"))
    # No use_technical_indicators -> defaults to opted out.
    event = service.create_build_event(db_session, _params())
    rebalance_event = _run_build_and_opening_rebalance(
        db_session, event.id, agent, StubBroker(), provider
    )

    assert agent.rebalance_calls
    candidates = agent.rebalance_calls[0]["candidates"]
    assert {c["ticker"] for c in candidates} == {"AAPL", "MSFT", "GOOG"}
    assert all("indicators" not in c for c in candidates)

    assert rebalance_event.trend_context is None
    # The opt-out is frozen on the session.
    refreshed = service.get_event(db_session, event.id)
    session_row = paper_service.get_session(db_session, refreshed.session_id)
    assert session_row.use_technical_indicators is False


def test_run_rebalance_event_opted_out_ignores_trend_gate(
    db_session: Session,
) -> None:
    # A session that opted out but is frozen to the trend prompt still performs no
    # gating on rebalance: extra failing/snapshot-less candidates are NOT dropped,
    # holdings carry no indicator/reversal context, and no trend context is recorded.
    provider = _provider()
    broker = StubBroker()
    _seed_universe(db_session, "AAPL", "MSFT", "NVDA")
    _seed_trend_prompt(db_session)
    for ticker in ("AAPL", "MSFT", "NVDA"):
        _seed_snapshot(db_session, ticker, gate_pass=True)

    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT", "NVDA"))
    build_event = service.create_build_event(
        db_session,
        _params(allocated_capital=50_000.0),
    )
    service.run_build_event(db_session, build_event.id, agent, broker, provider)
    session_id = service.get_event(db_session, build_event.id).session_id
    # Seed the opening allocation so the session holds AAPL/MSFT/NVDA (opted out, so
    # the opening rebalance performs no gating).
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, provider)

    # The session froze to the trend prompt version but opted out.
    session_row = paper_service.get_session(db_session, session_id)
    assert session_row.rebalance_prompt_version == TREND_PROMPT_VERSION
    assert session_row.use_technical_indicators is False

    # A gate-failing candidate enters the universe post-build; opted out, it must
    # NOT be dropped from the AI's candidate set.
    assets_service.add_asset(db_session, "TSLA", provider, broker)
    _seed_snapshot(db_session, "TSLA", gate_pass=False, momentum_pass=False)

    rebalance = _noop_rebalance()
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls
    call = rebalance.rebalance_calls[0]
    assert "TSLA" in {c["ticker"] for c in call["candidates"]}
    for candidate in call["candidates"]:
        assert "indicators" not in candidate
    for holding in call["holdings"]:
        assert "indicators" not in holding
        assert "reversal_flags" not in holding

    refreshed = service.get_event(db_session, rb_event.id)
    assert refreshed.trend_context is None


def test_run_build_event_persists_opt_in_flag(db_session: Session) -> None:
    # The opt-in is persisted on the session (frozen at build) and exposed on the
    # read schema; a legacy/default build persists it as False.
    from cadence.api.schemas import PaperTradingSessionRead

    provider = _seed_universe(db_session, "AAPL", "MSFT", "NVDA")
    _seed_trend_prompt(db_session)
    for ticker in ("AAPL", "MSFT", "NVDA"):
        _seed_snapshot(db_session, ticker, gate_pass=True)

    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT", "NVDA"))
    event = service.create_build_event(
        db_session, _params(use_technical_indicators=True)
    )
    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    session_row = paper_service.get_session(
        db_session, service.get_event(db_session, event.id).session_id
    )
    assert session_row.use_technical_indicators is True
    read = PaperTradingSessionRead.model_validate(session_row)
    assert read.use_technical_indicators is True


# --------------------------------------------------------------------------- #
# Company-fundamentals opt-in: off by default; the per-ticker fundamentals block
# attaches to candidates/holdings only for a session that opted in AND is frozen
# on the fundamentals-aware (v4) rebalance prompt.
# --------------------------------------------------------------------------- #


def _seed_fundamentals_prompt(db_session: Session) -> None:
    """Seed the fundamentals-aware (v4) rebalance prompt so builds freeze to it."""
    db_session.add(
        RebalancePrompt(
            version=FUNDAMENTALS_PROMPT_VERSION,
            instructions="v4 fundamentals instructions {max_new_assets}",
            input_template=(
                "v4 {risk_profile} {candidates_json} {holdings_json} "
                "{account_summary_json}"
            ),
        )
    )
    db_session.flush()


def _seed_fundamentals(
    db_session: Session,
    ticker: str,
    *,
    status: FundamentalsStatus = FundamentalsStatus.AVAILABLE,
    figures: dict[str, object] | None = None,
) -> None:
    """Attach an AssetFundamentals row to an existing universe asset."""
    asset = db_session.execute(
        select(Asset).where(Asset.ticker == ticker)
    ).scalar_one()
    db_session.add(
        AssetFundamentals(
            asset_id=asset.id,
            source="sec_edgar",
            status=status.value,
            cik="1",
            document={"figures": figures or {}},
        )
    )
    db_session.flush()


def test_run_build_event_persists_fundamentals_opt_in(db_session: Session) -> None:
    # The fundamentals opt-in is frozen on the session at build and surfaced on the
    # read schema; a default build persists it as False.
    from cadence.api.schemas import PaperTradingSessionRead

    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params(use_fundamentals=True))
    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    session_row = paper_service.get_session(
        db_session, service.get_event(db_session, event.id).session_id
    )
    assert session_row.use_fundamentals is True
    read = PaperTradingSessionRead.model_validate(session_row)
    assert read.use_fundamentals is True


def test_run_build_event_fundamentals_off_by_default(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())
    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    session_row = paper_service.get_session(
        db_session, service.get_event(db_session, event.id).session_id
    )
    assert session_row.use_fundamentals is False


def test_run_build_event_persists_watchlist_opt_in(db_session: Session) -> None:
    # The watchlist-inclusion opt-in is frozen on the session at build and surfaced on
    # the read schema; a default build persists it as False.
    from cadence.api.schemas import PaperTradingSessionRead

    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params(include_watchlist=True))
    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    session_row = paper_service.get_session(
        db_session, service.get_event(db_session, event.id).session_id
    )
    assert session_row.include_watchlist is True
    read = PaperTradingSessionRead.model_validate(session_row)
    assert read.include_watchlist is True


def test_run_build_event_watchlist_off_by_default(db_session: Session) -> None:
    from cadence.api.schemas import PaperTradingSessionRead

    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())
    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    session_row = paper_service.get_session(
        db_session, service.get_event(db_session, event.id).session_id
    )
    assert session_row.include_watchlist is False
    read = PaperTradingSessionRead.model_validate(session_row)
    assert read.include_watchlist is False


def test_run_build_event_freezes_fundamentals_prompt_version(
    db_session: Session,
) -> None:
    # With v4 active, a build freezes rebalance_prompt_version = 4 (task 6.2).
    _seed_fundamentals_prompt(db_session)
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    assert (
        service.get_active_rebalance_prompt(db_session).version
        == FUNDAMENTALS_PROMPT_VERSION
    )
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider, use_fundamentals=True)
    assert (
        paper_service.get_session(db_session, session_id).rebalance_prompt_version
        == FUNDAMENTALS_PROMPT_VERSION
    )


def _seed_fundamentals_session(
    db_session: Session,
    broker: StubBroker,
    provider: FakeMarketDataProvider,
    *,
    use_fundamentals: bool,
) -> object:
    """Build a v4-frozen 3-holding session with per-asset fundamentals seeded."""
    _seed_universe(db_session, "AAPL", "MSFT", "NVDA")
    _seed_fundamentals_prompt(db_session)
    _seed_fundamentals(
        db_session,
        "AAPL",
        figures={"revenue": {"value": 100.0}, "net_income": {"value": 10.0}},
    )
    _seed_fundamentals(db_session, "MSFT", status=FundamentalsStatus.UNAVAILABLE)
    # NVDA intentionally has no fundamentals record -> unavailable marker.
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT", "NVDA"))
    build_event = service.create_build_event(
        db_session,
        _params(
            allocated_capital=50_000.0,
            use_fundamentals=use_fundamentals,
        ),
    )
    service.run_build_event(db_session, build_event.id, agent, broker, provider)
    session_id = service.get_event(db_session, build_event.id).session_id
    # A build now creates only an empty, enrolled shell; seed the opening allocation
    # explicitly so the session holds AAPL/MSFT/NVDA.
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, provider)
    return session_id


def test_run_rebalance_event_attaches_fundamentals_when_opted_in(
    db_session: Session,
) -> None:
    # An opted-in session frozen on v4 gets a per-ticker fundamentals block on both
    # the candidates and the holdings; available -> figures, no/unusable -> marker.
    provider = _provider()
    broker = StubBroker()
    session_id = _seed_fundamentals_session(
        db_session, broker, provider, use_fundamentals=True
    )
    assert (
        paper_service.get_session(db_session, session_id).rebalance_prompt_version
        == FUNDAMENTALS_PROMPT_VERSION
    )

    rebalance = _noop_rebalance()
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls
    call = rebalance.rebalance_calls[0]
    candidates = {c["ticker"]: c for c in call["candidates"]}
    assert candidates["AAPL"]["fundamentals"]["status"] == "available"
    assert candidates["AAPL"]["fundamentals"]["net_margin"] == 0.1
    assert candidates["MSFT"]["fundamentals"] == {"status": "unavailable"}
    assert candidates["NVDA"]["fundamentals"] == {"status": "unavailable"}
    holdings = {h["ticker"]: h for h in call["holdings"]}
    assert holdings["AAPL"]["fundamentals"]["status"] == "available"
    assert holdings["NVDA"]["fundamentals"] == {"status": "unavailable"}


def test_opening_rebalance_attaches_fundamentals_opening_allocation(
    db_session: Session,
) -> None:
    # A rebalance-only enhancement reaches the opening allocation. An opted-in,
    # v4-frozen session attaches the per-ticker fundamentals block on the first
    # rebalance (the opening allocation), just like later rebalances.
    provider = _provider()
    broker = StubBroker()
    _seed_universe(db_session, "AAPL", "MSFT", "NVDA")
    _seed_fundamentals_prompt(db_session)
    _seed_fundamentals(
        db_session,
        "AAPL",
        figures={"revenue": {"value": 100.0}, "net_income": {"value": 10.0}},
    )
    _seed_fundamentals(db_session, "MSFT", status=FundamentalsStatus.UNAVAILABLE)
    # NVDA intentionally has no fundamentals record -> unavailable marker.
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT", "NVDA"))
    event = service.create_build_event(
        db_session,
        _params(allocated_capital=50_000.0, use_fundamentals=True),
    )

    _run_build_and_opening_rebalance(db_session, event.id, agent, broker, provider)

    # The opening allocation is the first rebalance call; its candidates already
    # carry the fundamentals block (available -> figures, missing -> marker).
    assert agent.rebalance_calls
    candidates = {c["ticker"]: c for c in agent.rebalance_calls[0]["candidates"]}
    assert candidates["AAPL"]["fundamentals"]["status"] == "available"
    assert candidates["AAPL"]["fundamentals"]["net_margin"] == 0.1
    assert candidates["MSFT"]["fundamentals"] == {"status": "unavailable"}
    assert candidates["NVDA"]["fundamentals"] == {"status": "unavailable"}


def test_run_rebalance_event_no_fundamentals_when_opted_out_on_v4(
    db_session: Session,
) -> None:
    # A session frozen on v4 that did NOT opt in receives no fundamentals block.
    provider = _provider()
    broker = StubBroker()
    session_id = _seed_fundamentals_session(
        db_session, broker, provider, use_fundamentals=False
    )
    assert (
        paper_service.get_session(db_session, session_id).rebalance_prompt_version
        == FUNDAMENTALS_PROMPT_VERSION
    )

    rebalance = _noop_rebalance()
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    call = rebalance.rebalance_calls[0]
    assert all("fundamentals" not in c for c in call["candidates"])
    assert all("fundamentals" not in h for h in call["holdings"])


def test_run_rebalance_event_no_fundamentals_on_pre_v4_prompt(
    db_session: Session,
) -> None:
    # A session frozen on the conftest v1 prompt never attaches fundamentals, even
    # with the opt-in set and fundamentals rows present.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    _seed_fundamentals(
        db_session,
        "AAPL",
        figures={"revenue": {"value": 100.0}, "net_income": {"value": 10.0}},
    )
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider, use_fundamentals=True)
    assert paper_service.get_session(db_session, session_id).rebalance_prompt_version == 1

    rebalance = _noop_rebalance()
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    call = rebalance.rebalance_calls[0]
    assert all("fundamentals" not in c for c in call["candidates"])
    assert all("fundamentals" not in h for h in call["holdings"])


# --------------------------------------------------------------------------- #
# Stop-loss: build persistence, scan/evaluation/execution, quarantine, notify
# --------------------------------------------------------------------------- #


def _build_stop_loss_session(
    db_session: Session,
    provider: FakeMarketDataProvider,
    *tickers: str,
    pct: float = 0.15,
    broker: _StopLossBroker | None = None,
) -> tuple[object, _StopLossBroker]:
    """Build an opted-in stop-loss session holding ``tickers`` (universe pre-seeded).

    Returns the session id and the broker used, which must be reused for the scan so
    the stub broker's in-memory positions carry over from the build's buys.
    """
    broker = broker or _StopLossBroker()
    agent = FakeAIPortfolioAgent(build_result=_build_result(*tickers))
    event = service.create_build_event(
        db_session, _params(stop_loss_enabled=True, stop_loss_pct=pct)
    )
    service.run_build_event(db_session, event.id, agent, broker, provider)
    session_id = service.get_event(db_session, event.id).session_id
    # A build now creates only an empty, enrolled shell; the opening allocation is
    # produced by the first scheduled daily rebalance. Reproduce that here so the
    # session actually holds ``tickers`` (the fake agent's first rebalance derives
    # its targets from the build picks via ``_opening_allocation_from_build``).
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, provider)
    return session_id, broker


def _stop_loss_session(
    db_session: Session, *tickers: str, pct: float = 0.15
) -> tuple[object, _StopLossBroker]:
    """Seed ``tickers`` into the universe and build one opted-in stop-loss session."""
    provider = _seed_universe(db_session, *tickers)
    return _build_stop_loss_session(db_session, provider, *tickers, pct=pct)


def _below_trigger(entry: object, pct: float) -> float:
    """A quote price just under the stop-loss trigger for ``entry``."""
    return entry.avg_cost * (1 - pct) - 1.0


def _ledger_by_ticker(db_session: Session, session_id: object) -> dict[str, object]:
    return {p.ticker: p for p in paper_service.list_open_positions(db_session, session_id)}


def test_run_build_event_persists_stop_loss_opt_in(db_session: Session) -> None:
    # The stop-loss opt-in and its threshold are frozen onto the session at build.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(
        db_session, _params(stop_loss_enabled=True, stop_loss_pct=0.2)
    )
    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    session_row = paper_service.get_session(
        db_session, service.get_event(db_session, event.id).session_id
    )
    assert session_row.stop_loss_enabled is True
    assert session_row.stop_loss_pct == 0.2


def test_run_build_event_default_disables_stop_loss(db_session: Session) -> None:
    # A default build leaves the stop-loss off and its threshold null.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())
    service.run_build_event(db_session, event.id, agent, StubBroker(), provider)

    session_row = paper_service.get_session(
        db_session, service.get_event(db_session, event.id).session_id
    )
    assert session_row.stop_loss_enabled is False
    assert session_row.stop_loss_pct is None


def test_scan_stop_losses_triggers_below_threshold_only(db_session: Session) -> None:
    session_id, broker = _stop_loss_session(db_session, "AAPL", "MSFT", pct=0.15)
    ledger = _ledger_by_ticker(db_session, session_id)
    broker.set_overrides(
        {
            # AAPL breaches its trigger; MSFT stays at cost (comfortably above).
            "AAPL": _below_trigger(ledger["AAPL"], 0.15),
            "MSFT": ledger["MSFT"].avg_cost,
        }
    )

    outcomes = service.scan_stop_losses(db_session, broker=broker)

    assert {o.ticker for o in outcomes} == {"AAPL"}
    remaining = set(_ledger_by_ticker(db_session, session_id))
    assert "AAPL" not in remaining
    assert "MSFT" in remaining


def test_scan_stop_losses_ignores_non_opted_in_sessions(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = _StopLossBroker()
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "MSFT"))
    event = service.create_build_event(db_session, _params())  # stop-loss OFF
    service.run_build_event(db_session, event.id, agent, broker, provider)
    session_id = service.get_event(db_session, event.id).session_id
    # A build creates only an empty shell; seed the opening allocation explicitly.
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, provider)

    ledger = _ledger_by_ticker(db_session, session_id)
    broker.set_overrides(
        {t: p.avg_cost * 0.1 for t, p in ledger.items()}  # far below trigger
    )

    outcomes = service.scan_stop_losses(db_session, broker=broker)

    assert outcomes == []  # opted-out session is never scanned
    assert set(_ledger_by_ticker(db_session, session_id)) == {"AAPL", "MSFT"}


def test_scan_stop_losses_records_trade_run_closed_and_fee(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A crypto stop-loss sell charges the pct-of-notional fee at record_trade;
    # an equity sell would be free under the asset-class-aware model.
    monkeypatch.setattr(settings, "CRYPTO_FEE_PCT", 0.0025)
    _seed_mixed_universe(db_session)
    broker = _StopLossBroker()
    agent = FakeAIPortfolioAgent(build_result=_build_result("BTC-USD"))
    event = service.create_build_event(
        db_session, _params(stop_loss_enabled=True, stop_loss_pct=0.15)
    )
    service.run_build_event(db_session, event.id, agent, broker, _provider())
    session_id = service.get_event(db_session, event.id).session_id
    # A build creates only an empty shell; seed the opening allocation explicitly.
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, _provider())

    fees_before = paper_service.get_session(db_session, session_id).total_fees
    btc = _ledger_by_ticker(db_session, session_id)["BTC-USD"]
    broker.set_overrides({"BTC-USD": _below_trigger(btc, 0.15)})

    outcomes = service.scan_stop_losses(db_session, broker=broker)
    assert len(outcomes) == 1

    trades = paper_service.get_session_trades(db_session, session_id, limit=100)
    stop_trade = next(t for t in trades if t.signal_type == STOP_LOSS_SIGNAL_TYPE)
    assert stop_trade.side == OrderSide.SELL.value
    assert stop_trade.ai_portfolio_event_id is None

    runs = paper_service.get_session_runs(db_session, session_id, limit=100)
    stop_run = next(r for r in runs if r.run_trigger == STOP_LOSS_RUN_TRIGGER)
    # A deterministic stop-loss run has no producing AI event, so it stays null.
    assert stop_run.ai_portfolio_event_id is None

    closed = paper_service.get_closed_positions(db_session, session_id, limit=100)
    assert any(c.ticker == "BTC-USD" for c in closed)

    executed = (
        stop_trade.filled_price
        if stop_trade.filled_price is not None
        else stop_trade.price
    )
    fees_after = paper_service.get_session(db_session, session_id).total_fees
    assert settings.CRYPTO_FEE_PCT > 0.0
    assert fees_after == pytest.approx(
        fees_before + settings.CRYPTO_FEE_PCT * stop_trade.quantity * executed
    )


def _seed_and_build_mixed_stop_loss(
    db_session: Session, pct: float = 0.15
) -> tuple[object, _StopLossBroker]:
    """Build an opted-in session holding one equity (AAPL) and one crypto (BTC-USD)."""
    _seed_mixed_universe(db_session)
    broker = _StopLossBroker()
    agent = FakeAIPortfolioAgent(build_result=_build_result("AAPL", "BTC-USD"))
    event = service.create_build_event(
        db_session, _params(stop_loss_enabled=True, stop_loss_pct=pct)
    )
    service.run_build_event(db_session, event.id, agent, broker, _provider())
    session_id = service.get_event(db_session, event.id).session_id
    # A build now creates only an empty, enrolled shell; seed the opening allocation
    # explicitly so the session holds AAPL + BTC-USD.
    opening = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, opening.id, agent, broker, _provider())
    return session_id, broker


def test_scan_stop_losses_defers_equity_when_market_closed(
    db_session: Session,
) -> None:
    session_id, broker = _seed_and_build_mixed_stop_loss(db_session, pct=0.15)
    ledger = _ledger_by_ticker(db_session, session_id)
    broker.set_overrides(
        {
            "AAPL": _below_trigger(ledger["AAPL"], 0.15),
            "BTC-USD": _below_trigger(ledger["BTC-USD"], 0.15),
        }
    )
    broker.set_market_open(False)

    outcomes = service.scan_stop_losses(db_session, broker=broker)

    # Equity sell is deferred while the market is closed; crypto stops out anytime.
    assert {o.ticker for o in outcomes} == {"BTC-USD"}
    remaining = set(_ledger_by_ticker(db_session, session_id))
    assert "AAPL" in remaining
    assert "BTC-USD" not in remaining


def test_scan_stop_losses_skips_missing_quote(db_session: Session) -> None:
    session_id, broker = _stop_loss_session(db_session, "AAPL", pct=0.15)
    # A price-less quote leaves the position untouched for the next scan.
    broker.set_overrides({"AAPL": None})

    outcomes = service.scan_stop_losses(db_session, broker=broker)

    assert outcomes == []
    assert "AAPL" in _ledger_by_ticker(db_session, session_id)


def test_scan_stop_losses_isolates_session_failures(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    # Both sessions share one broker so its in-memory positions cover both builds.
    broker = _StopLossBroker()
    s1, _ = _build_stop_loss_session(db_session, provider, "AAPL", pct=0.15, broker=broker)
    s2, _ = _build_stop_loss_session(db_session, provider, "MSFT", pct=0.15, broker=broker)

    original = stop_loss._scan_session_stop_losses

    def flaky(session, session_row, **kwargs):  # type: ignore[no-untyped-def]
        if session_row.id == s1:
            raise RuntimeError("boom")
        return original(session, session_row, **kwargs)

    monkeypatch.setattr(stop_loss, "_scan_session_stop_losses", flaky)

    ledger1 = _ledger_by_ticker(db_session, s1)
    ledger2 = _ledger_by_ticker(db_session, s2)
    broker.set_overrides(
        {
            "AAPL": _below_trigger(ledger1["AAPL"], 0.15),
            "MSFT": _below_trigger(ledger2["MSFT"], 0.15),
        }
    )

    with caplog.at_level("ERROR", logger="cadence.ai_portfolio"):
        outcomes = service.scan_stop_losses(db_session, broker=broker)

    # The failing session is skipped; the healthy one still stops out.
    assert {o.ticker for o in outcomes} == {"MSFT"}
    # Its failure is logged with the traceback.
    [failure] = [r for r in caplog.records if "stop-loss scan failed" in r.getMessage()]
    assert failure.exc_info is not None
    assert "MSFT" not in _ledger_by_ticker(db_session, s2)


def test_scan_stop_losses_quarantines_stopped_ticker(db_session: Session) -> None:
    session_id, broker = _stop_loss_session(db_session, "AAPL", pct=0.15)
    aapl = _ledger_by_ticker(db_session, session_id)["AAPL"]
    broker.set_overrides({"AAPL": _below_trigger(aapl, 0.15)})

    reference = datetime.now(UTC)
    service.scan_stop_losses(db_session, broker=broker)

    quarantined = paper_service.list_active_quarantined_tickers(db_session, session_id)
    assert "AAPL" in quarantined

    rows = list(
        db_session.execute(
            select(StopLossQuarantine).where(
                StopLossQuarantine.session_id == session_id
            )
        ).scalars()
    )
    assert len(rows) == 1
    expected = service._trading_days_ahead(
        reference, settings.STOP_LOSS_COOLDOWN_TRADING_DAYS
    )
    assert rows[0].excluded_until.date() == expected.date()


def test_rebalance_excludes_quarantined_not_held_ticker(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT", "NVDA", "TSLA")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)  # holds AAPL/MSFT/NVDA
    paper_service.add_stop_loss_quarantine(
        db_session,
        session_id=session_id,
        ticker="TSLA",
        excluded_until=datetime.now(UTC) + timedelta(days=5),
    )

    rebalance = FakeAIPortfolioAgent(rebalance_result=_flat_rebalance_result())
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    candidates = {c["ticker"] for c in rebalance.rebalance_calls[0]["candidates"]}
    assert "TSLA" not in candidates  # freshly quarantined, not held → excluded
    assert {"AAPL", "MSFT", "NVDA"} <= candidates


def test_rebalance_includes_expired_quarantine_ticker(db_session: Session) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT", "NVDA", "TSLA")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    paper_service.add_stop_loss_quarantine(
        db_session,
        session_id=session_id,
        ticker="TSLA",
        excluded_until=datetime.now(UTC) - timedelta(days=1),  # already expired
    )

    rebalance = FakeAIPortfolioAgent(rebalance_result=_flat_rebalance_result())
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    candidates = {c["ticker"] for c in rebalance.rebalance_calls[0]["candidates"]}
    assert "TSLA" in candidates  # expired quarantine no longer excludes


def test_scan_stop_losses_notifies_on_stop_out(db_session: Session) -> None:
    session_id, broker = _stop_loss_session(db_session, "AAPL", pct=0.15)
    aapl = _ledger_by_ticker(db_session, session_id)["AAPL"]
    broker.set_overrides({"AAPL": _below_trigger(aapl, 0.15)})
    notifier = RecordingNotifier()

    service.scan_stop_losses(db_session, broker=broker, notifier=notifier)

    assert notifier.sent  # a best-effort push was sent for the stop-out


def test_scan_stop_losses_records_sale_when_notify_fails(db_session: Session) -> None:
    session_id, broker = _stop_loss_session(db_session, "AAPL", pct=0.15)
    aapl = _ledger_by_ticker(db_session, session_id)["AAPL"]
    broker.set_overrides({"AAPL": _below_trigger(aapl, 0.15)})
    notifier = RecordingNotifier(raises=True)  # notifier blows up

    outcomes = service.scan_stop_losses(db_session, broker=broker, notifier=notifier)

    # The sale is still recorded despite the notifier failure.
    assert len(outcomes) == 1
    assert "AAPL" not in _ledger_by_ticker(db_session, session_id)


# --------------------------------------------------------------------------- #
# Build-order readiness gate (defer daily rebalance until build orders fill)
# --------------------------------------------------------------------------- #


class _OrderBroker:
    """Broker double whose ``get_order`` returns pre-seeded orders by id.

    Only ``get_order`` is exercised by build-order reconciliation. An unseeded id
    resolves to ``None`` (unknown order — reconciliation leaves the trade as-is).
    """

    def __init__(self, orders: dict[str, object] | None = None) -> None:
        self._orders = orders or {}

    def get_order(self, order_id: str) -> object | None:
        return self._orders.get(order_id)


def _session_with_build_trades(
    db: Session,
    trades: list[tuple[str | None, OrderStatus]],
    *,
    with_build_event: bool = True,
) -> object:
    """Create an AI session plus a build event and its trades at given statuses.

    ``trades`` is a list of ``(order_id, order_status)``. When ``with_build_event``
    is False no build event is linked (session_metadata carries no build_event_id).
    """
    portfolio = portfolios_service.create_portfolio(db, name="P", stocks=["AAPL"])
    session_row = paper_service.create_session(
        db,
        portfolio_id=portfolio.id,
        strategy_key="ai_buy_hold",
        rebalance_prompt_version=1, crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
        schedule_mode=ScheduleMode.DAILY_REBALANCING,
    )
    if with_build_event:
        event = AIPortfolioEvent(
            event_type=EventType.BUILD.value,
            status=EventStatus.SUCCEEDED.value,
            session_id=session_row.id,
        )
        db.add(event)
        db.commit()
        db.refresh(event)
        session_row.session_metadata = {"build_event_id": str(event.id)}
        db.commit()
        for i, (order_id, status) in enumerate(trades):
            paper_service.record_trade(
                db,
                session_id=session_row.id,
                ticker=f"T{i}",
                side=OrderSide.BUY,
                quantity=1,
                price=10.0,
                signal_type="entry",
                asset_class=AssetClass.EQUITY,
                order_id=order_id,
                order_status=status,
                ai_portfolio_event_id=event.id,
            )
    return session_row


def test_build_orders_settled_all_filled_is_ready(db_session: Session) -> None:
    session_row = _session_with_build_trades(
        db_session, [("o1", OrderStatus.FILLED), ("o2", OrderStatus.FILLED)]
    )
    assert service.build_orders_settled(db_session, _OrderBroker(), session_row)


def test_build_orders_settled_pending_order_defers(db_session: Session) -> None:
    session_row = _session_with_build_trades(
        db_session, [("o1", OrderStatus.FILLED), ("o2", OrderStatus.SUBMITTED)]
    )
    # The broker still reports o2 as unknown/unsettled, so it stays non-terminal.
    assert not service.build_orders_settled(db_session, _OrderBroker(), session_row)


def test_build_orders_settled_no_build_event_is_ready(db_session: Session) -> None:
    session_row = _session_with_build_trades(db_session, [], with_build_event=False)
    assert service.build_orders_settled(db_session, _OrderBroker(), session_row)


def test_build_orders_settled_terminal_non_filled_does_not_strand(
    db_session: Session,
) -> None:
    session_row = _session_with_build_trades(
        db_session, [("o1", OrderStatus.FILLED), ("o2", OrderStatus.CANCELLED)]
    )
    # A cancelled/rejected order will never fill, so it must not defer forever.
    assert service.build_orders_settled(db_session, _OrderBroker(), session_row)


def test_build_orders_settled_no_broker_order_id_is_ready(db_session: Session) -> None:
    # A build trade with no broker order id has nothing to reconcile/wait on.
    session_row = _session_with_build_trades(db_session, [(None, OrderStatus.SUBMITTED)])
    assert service.build_orders_settled(db_session, _OrderBroker(), session_row)


def test_build_orders_settled_fails_safe_when_reconcile_raises(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    session_row = _session_with_build_trades(
        db_session, [("o1", OrderStatus.SUBMITTED)]
    )

    def boom(*_args: object, **_kw: object) -> object:
        raise RuntimeError("broker unreachable")

    monkeypatch.setattr(paper_service, "reconcile_session_orders", boom)
    # Cannot confirm fills -> defer rather than rebalance on unverified state.
    assert not service.build_orders_settled(db_session, _OrderBroker(), session_row)


def test_build_orders_settled_current_session_no_trades_is_ready(
    db_session: Session,
) -> None:
    # Current generation: the build placed no orders and recorded no
    # initial_rebalance_event_id. It falls back to build_event_id, which has zero
    # trades, so the first scheduled rebalance may allocate it right away.
    session_row = _session_with_build_trades(db_session, [], with_build_event=True)
    metadata = session_row.session_metadata or {}
    assert "initial_rebalance_event_id" not in metadata
    assert service.build_orders_settled(db_session, _OrderBroker(), session_row)


def test_build_orders_settled_recent_initial_rebalance_pending_defers(
    db_session: Session,
) -> None:
    # Recent generation: the opening allocation ran as an inline initial rebalance,
    # so unsettled orders live under initial_rebalance_event_id and must defer.
    portfolio = portfolios_service.create_portfolio(db_session, name="P", stocks=["AAPL"])
    session_row = paper_service.create_session(
        db_session,
        portfolio_id=portfolio.id,
        strategy_key="ai_buy_hold",
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
        schedule_mode=ScheduleMode.DAILY_REBALANCING,
    )
    rebalance_event = AIPortfolioEvent(
        event_type=EventType.REBALANCE.value,
        status=EventStatus.SUCCEEDED.value,
        session_id=session_row.id,
    )
    db_session.add(rebalance_event)
    db_session.commit()
    db_session.refresh(rebalance_event)
    session_row.session_metadata = {
        "build_event_id": str(uuid.uuid4()),
        "initial_rebalance_event_id": str(rebalance_event.id),
    }
    db_session.commit()
    paper_service.record_trade(
        db_session,
        session_id=session_row.id,
        ticker="AAPL",
        side=OrderSide.BUY,
        quantity=1,
        price=10.0,
        signal_type="entry",
        asset_class=AssetClass.EQUITY,
        order_id="o1",
        order_status=OrderStatus.SUBMITTED,
        ai_portfolio_event_id=rebalance_event.id,
    )
    assert not service.build_orders_settled(db_session, _OrderBroker(), session_row)


# --------------------------------------------------------------------------- #
# Rebalance: exclude known-unexecutable tickers from the candidate universe
# --------------------------------------------------------------------------- #


def test_exclude_unexecutable_candidates_filters_untradable_only() -> None:
    # A verified asset (stored alpaca_symbol) is kept without re-probing; an
    # unverified legacy row is probed and kept only if the broker trades it.
    verified = Asset(
        ticker="AAPL",
        alpaca_symbol="AAPL",
        category=AssetCategory.STOCK.value,
        currency="USD",
        is_eligible=True,
        criteria_results=[],
    )
    legacy_tradable = Asset(
        ticker="MSFT",
        alpaca_symbol=None,
        category=AssetCategory.STOCK.value,
        currency="USD",
        is_eligible=True,
        criteria_results=[],
    )
    legacy_untradable = Asset(
        ticker="ASML.AS",  # dot-suffixed -> StubBroker.get_asset returns None
        alpaca_symbol=None,
        category=AssetCategory.STOCK.value,
        currency="USD",
        is_eligible=True,
        criteria_results=[],
    )
    classes = {t: AssetClass.EQUITY for t in ("AAPL", "MSFT", "ASML.AS")}

    kept, excluded = service._exclude_unexecutable_candidates(
        [verified, legacy_tradable, legacy_untradable], classes, StubBroker()
    )

    assert {a.ticker for a in kept} == {"AAPL", "MSFT"}
    assert [e["ticker"] for e in excluded] == ["ASML.AS"]


def test_rebalance_excludes_unexecutable_ticker_from_candidates(
    db_session: Session,
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    # A legacy universe row with no verified alpaca_symbol that the broker cannot
    # trade (a dot-suffixed foreign listing). It must never reach the agent.
    db_session.add(
        Asset(
            ticker="ASML.AS",
            name="ASML",
            alpaca_symbol=None,
            category=AssetCategory.STOCK.value,
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db_session.flush()

    rebalance = FakeAIPortfolioAgent(rebalance_result=_flat_rebalance_result())
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert rebalance.rebalance_calls
    candidate_tickers = {
        c["ticker"] for c in rebalance.rebalance_calls[0]["candidates"]
    }
    assert "ASML.AS" not in candidate_tickers
    assert {"AAPL", "MSFT"} <= candidate_tickers


def _targets(*pairs: tuple[str, float]) -> AIRebalanceResult:
    return AIRebalanceResult(
        evaluation_summary="ok",
        target_allocations=[
            AITargetAllocation(
                ticker=ticker,
                company_name=ticker,
                allocation_pct=pct,
                investment_thesis="t",
                confidence=0.9,
            )
            for ticker, pct in pairs
        ],
        portfolio_health="healthy",
    )


def test_run_rebalance_event_cash_pseudo_ticker_is_held_as_cash(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The AI targets the pseudo-ticker CASH for 40%: AAPL is sized at 60%, no CASH
    # buy is placed, and a previously held CASH position is exited.
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.0)
    monkeypatch.setattr(settings, "CRYPTO_FEE_PCT", 0.0)
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    cash_price = broker.get_quote("CASH").last
    broker.buy("CASH", 10)
    paper_service.book_fill(
        db_session,
        session_id=session_id,  # type: ignore[arg-type]
        ticker="CASH",
        side=OrderSide.BUY,
        quantity=10,
        price=cash_price,
        filled_price=cash_price,
        signal_type="entry",
        asset_class=AssetClass.EQUITY,
        order_id=None,
        order_status=OrderStatus.FILLED,
    )

    rebalance = FakeAIPortfolioAgent(
        rebalance_result=_targets(("AAPL", 0.6), ("CASH", 0.4))
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    assert service.get_event(db_session, rb_event.id).status == EventStatus.SUCCEEDED.value
    price = broker.get_quote("AAPL").last
    aapl = paper_service.get_open_position(db_session, session_id, "AAPL")
    assert aapl is not None
    assert aapl.quantity == pytest.approx(int(50_000 * 0.6 / price), abs=2)
    assert paper_service.get_open_position(db_session, session_id, "CASH") is None
    cash_trades = db_session.scalars(
        select(PaperTrade).where(
            PaperTrade.session_id == session_id,
            PaperTrade.ticker == "CASH",
            PaperTrade.ai_portfolio_event_id == rb_event.id,
        )
    ).all()
    assert [t.side for t in cash_trades] == [OrderSide.SELL.value]


@pytest.mark.parametrize(
    ("asset_types", "invested"),
    [("stocks", 0.95), ("both", 0.6)],
)
def test_run_rebalance_event_class_cap_applies_only_to_two_class_scope(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    asset_types: str,
    invested: float,
) -> None:
    # A persisted 60% class cap (as on existing QA sessions) no longer limits a
    # stocks-only session, which invests up to max_invested; a both-scope session
    # is still held to 60% in its single (stock) class.
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.0)
    monkeypatch.setattr(settings, "CRYPTO_FEE_PCT", 0.0)
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(
        db_session,
        broker,
        provider,
        asset_types=asset_types,
        risk_guardrails_enabled=True,
        max_allocation_pct=1.0,
        max_asset_class_pct=0.6,
        min_positions=1,
        max_invested_pct=0.95,
    )

    rebalance = FakeAIPortfolioAgent(
        rebalance_result=_targets(("AAPL", 0.5), ("MSFT", 0.5))
    )
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(db_session, rb_event.id, rebalance, broker, provider)

    for ticker in ("AAPL", "MSFT"):
        price = broker.get_quote(ticker).last
        position = paper_service.get_open_position(db_session, session_id, ticker)
        assert position is not None
        assert position.quantity == pytest.approx(
            int(50_000 * invested / 2 / price), abs=2
        )


# --------------------------------------------------------------------------- #
# Churn control wiring
# --------------------------------------------------------------------------- #


def _capture_churn(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Patch the executor so tests can read the churn inputs the flow passes."""
    captured: dict[str, object] = {}
    real_exec = rebalance.AIPortfolioExecutor

    class _CapturingExecutor(real_exec):  # type: ignore[valid-type, misc]
        def execute_rebalance(self, *args: object, **kwargs: object):  # type: ignore[override, no-untyped-def]
            captured["churn"] = kwargs.get("churn")
            captured["opened_at"] = kwargs.get("opened_at")
            return super().execute_rebalance(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(rebalance, "AIPortfolioExecutor", _CapturingExecutor)
    return captured


def _enable_churn(db_session: Session, session_id: object, **values: object) -> None:
    rules: dict[str, object] = {
        "min_trade_usd": 100.0,
        "drift_band_pct": 0.02,
        "min_holding_days": 5,
    }
    rules.update(values)
    paper_service.change_session_churn_control(
        db_session, session_id, enabled=True, **rules  # type: ignore[arg-type]
    )


def test_run_rebalance_event_passes_churn_for_opted_in_session(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    _enable_churn(db_session, session_id, min_trade_usd=250.0)

    captured = _capture_churn(monkeypatch)
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, _noop_rebalance(), broker, provider
    )

    churn = captured["churn"]
    assert isinstance(churn, ChurnControl)
    assert (churn.min_trade_usd, churn.drift_band, churn.min_holding_days) == (
        250.0,
        0.02,
        5,
    )
    opened_at = captured["opened_at"]
    assert isinstance(opened_at, dict)
    assert set(opened_at) == {"AAPL", "MSFT", "NVDA"}


def test_run_rebalance_event_opted_out_session_passes_no_churn(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)

    captured = _capture_churn(monkeypatch)
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, _noop_rebalance(), broker, provider
    )

    assert captured["churn"] is None
    assert service.get_event(db_session, rb_event.id).churn_holds is None


def test_run_rebalance_event_crypto_only_passes_churn(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker = StubBroker()
    session_id, _ = _seed_mixed_session(db_session, broker)
    _enable_churn(db_session, session_id)

    captured = _capture_churn(monkeypatch)
    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session,
        rb_event.id,
        FakeAIPortfolioAgent(rebalance_result=_single_target("BTC-USD", 1.0)),
        broker,
        _provider(),
        crypto_only=True,
    )

    assert isinstance(captured["churn"], ChurnControl)
    assert set(captured["opened_at"]) == {"BTC-USD"}  # type: ignore[arg-type]


def test_run_rebalance_event_records_churn_holds_and_succeeds(
    db_session: Session,
) -> None:
    # A huge minimum trade size holds the AAPL/MSFT top-ups; the NVDA full exit is
    # exempt and executes, so the run succeeds with the holds in run_stats.
    provider = _seed_universe(db_session, "AAPL", "MSFT")
    broker = StubBroker()
    session_id, _ = _seed_session(db_session, broker, provider)
    _enable_churn(
        db_session,
        session_id,
        min_trade_usd=1_000_000.0,
        drift_band_pct=0.0,
        min_holding_days=0,
    )

    rb_event = service.create_rebalance_event(db_session, session_id)
    service.run_rebalance_event(
        db_session, rb_event.id, _rebalance_to_aapl_msft(), broker, provider
    )

    event = service.get_event(db_session, rb_event.id)
    assert event.status == EventStatus.SUCCEEDED.value
    assert [(a["ticker"], a["side"]) for a in event.actions_taken] == [("NVDA", "sell")]
    churn = event.run_stats["churn"]
    assert {(h["ticker"], h["side"], h["rule"]) for h in churn["holds"]} == {
        ("AAPL", "long", "min_trade_size"),
        ("MSFT", "long", "min_trade_size"),
    }
    assert churn["counts"] == {"min_trade_size": 2}
    assert event.churn_holds == churn["holds"]
    assert event.run_stats["orders"]["total"] == 1
