"""Tests for the range-scoped dashboard overview (service + HTTP).

The overview aggregates over active paper-trading sessions: per-session value
series windowed to the range, range-relative pnl/fees, the AI-automation summary,
the recent-activity feed, the range-independent universe balance, and best/worst
performers from stored price history. These tests seed snapshots, trades, AI
events, and price history directly so each range window is deterministic.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from tests.fakes import FakeBroker, FakeMarketDataProvider

from cadence.ai_portfolio.constants import EventStatus, EventType
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.assets import service as assets_service
from cadence.assets.category import AssetMembership
from cadence.assets.market_data import AssetInfo, HistoryBar
from cadence.broker.base import ConnectionError as BrokerConnectionError
from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.dashboard import service
from cadence.dashboard.constants import RECENT_ACTIVITY_LIMIT, DashboardRange
from cadence.paper_trading import service as paper_trading_service
from cadence.paper_trading.constants import Benchmark, SessionStatus
from cadence.paper_trading.models import (
    BenchmarkPrice,
    PaperTrade,
    PaperTradingSession,
    SessionCapitalEvent,
    SessionValueSnapshot,
)
from cadence.portfolios import service as portfolios_service
from cadence.price_history import service as price_history_service

_TODAY = date(2026, 6, 15)
_NOW = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)


def _broker() -> FakeBroker:
    return FakeBroker()


def _provider(
    *,
    quote_type: str = "EQUITY",
    sector_key: str | None = "technology",
    country: str | None = "USA",
    market_cap: float = 5_000_000_000.0,
) -> FakeMarketDataProvider:
    return FakeMarketDataProvider(
        info=AssetInfo(
            company_name="Co",
            exchange="NASDAQ",
            currency="USD",
            price=50.0,
            market_cap=market_cap,
            quote_type=quote_type,
            sector_key=sector_key,
            country=country,
        ),
        history=[
            HistoryBar(date=date(2005, 1, 1), close=50.0, volume=1_000_000.0),
            HistoryBar(date=date(2024, 1, 1), close=50.0, volume=1_000_000.0),
        ],
    )


def _make_session(
    db_session: Session,
    *,
    name: str,
    strategy_key: str,
    allocated: float = 10_000.0,
) -> PaperTradingSession:
    portfolio = portfolios_service.create_portfolio(
        db_session, name=name, stocks=["TECH"]
    )
    return paper_trading_service.create_session(
        db_session,
        portfolio_id=portfolio.id,
        strategy_key=strategy_key,
        rebalance_prompt_version=1, crypto_rebalance_prompt_version=1,
        allocated_capital=allocated,
        benchmark=Benchmark.SP500,
    )


def _add_snapshot(
    db_session: Session,
    session_id: uuid.UUID,
    *,
    on: date,
    total_value: float,
) -> None:
    db_session.add(
        SessionValueSnapshot(
            session_id=session_id,
            snapshot_date=on,
            total_value=total_value,
            cash_value=total_value,
            positions_value=0.0,
            daily_pnl=0.0,
            daily_pnl_pct=0.0,
            positions=[],
        )
    )
    db_session.flush()


def _add_trade(
    db_session: Session,
    session_id: uuid.UUID,
    *,
    executed_at: datetime,
    ticker: str = "TECH",
    quantity: float = 1.0,
    price: float = 10.0,
) -> None:
    db_session.add(
        PaperTrade(
            session_id=session_id,
            ticker=ticker,
            side="buy",
            quantity=quantity,
            price=price,
            notional=quantity * price,
            signal_type="entry",
            executed_at=executed_at,
        )
    )
    db_session.flush()


def _add_benchmark_price(
    db_session: Session,
    *,
    benchmark: Benchmark,
    on: date,
    close: float,
) -> None:
    db_session.add(
        BenchmarkPrice(benchmark=benchmark.value, price_date=on, close=close)
    )
    db_session.flush()


def _add_event(
    db_session: Session,
    *,
    event_type: EventType,
    status: EventStatus,
    created_at: datetime,
    session_id: uuid.UUID | None = None,
) -> AIPortfolioEvent:
    event = AIPortfolioEvent(
        session_id=session_id,
        event_type=event_type.value,
        status=status.value,
        created_at=created_at,
    )
    db_session.add(event)
    db_session.flush()
    return event


# --- empty system -----------------------------------------------------------


def test_overview_empty_system_is_zeroed(db_session: Session) -> None:
    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    assert overview.sessions == []
    assert overview.recent_activity == []
    assert overview.universe_performers.best == []
    assert overview.universe_performers.worst == []
    assert overview.universe_balance.total == 0
    assert overview.universe_balance.top_sector_key is None
    assert overview.universe_balance.top_sector_share == 0.0
    assert overview.automation.latest_run is None
    assert overview.automation.in_flight is False
    assert overview.automation.failed_in_range == 0
    assert overview.automation.next_run_is_approximate is True


# --- per-session performance ------------------------------------------------


def test_session_series_windowed_and_range_relative_pnl(db_session: Session) -> None:
    session_row = _make_session(
        db_session, name="Alpha", strategy_key="s1", allocated=10_000.0
    )
    # One snapshot before the 1M window start (today-30 = 2026-05-16), one inside.
    _add_snapshot(db_session, session_row.id, on=date(2026, 5, 1), total_value=9_000.0)
    _add_snapshot(db_session, session_row.id, on=date(2026, 6, 5), total_value=11_000.0)

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    assert len(overview.sessions) == 1
    perf = overview.sessions[0]
    assert perf.label == "Alpha"
    assert perf.allocated_capital == 10_000.0
    # No open positions/pnl/fees -> current value equals allocated capital.
    assert perf.current_value == 10_000.0
    # Series is windowed to the range: the pre-window snapshot is dropped.
    assert [p.date for p in perf.points] == [date(2026, 6, 5)]
    # Range pnl = current value - value at the range start (the 9_000 snapshot).
    assert perf.pnl == 1_000.0


def test_session_starting_within_range_baselines_on_allocated(
    db_session: Session,
) -> None:
    session_row = _make_session(
        db_session, name="Beta", strategy_key="s2", allocated=10_000.0
    )
    # Only snapshot is inside the window -> no value before the range start.
    _add_snapshot(db_session, session_row.id, on=date(2026, 6, 10), total_value=12_000.0)

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    assert [p.date for p in perf.points] == [date(2026, 6, 10)]
    # Baselines on allocated capital (current value - allocated).
    assert perf.pnl == 0.0


def test_session_contributions_include_opening_capital_and_increases(
    db_session: Session,
) -> None:
    session_row = _make_session(
        db_session, name="Gamma", strategy_key="s3", allocated=15_000.0
    )
    # Opening snapshot on 2026-05-20 (the contribution baseline date), then a
    # $5,000 capital increase effective 2026-06-01 (allocated now 15,000).
    _add_snapshot(db_session, session_row.id, on=date(2026, 5, 20), total_value=10_000.0)
    _add_snapshot(db_session, session_row.id, on=date(2026, 6, 5), total_value=16_000.0)
    db_session.add(
        SessionCapitalEvent(
            session_id=session_row.id,
            amount=5_000.0,
            effective_date=date(2026, 6, 1),
        )
    )
    db_session.flush()

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    # Opening capital (allocated − increases) at the first snapshot date, then the
    # increase on its effective date — NOT windowed to the range (opening predates it).
    assert [(c.effective_date, c.amount) for c in perf.contributions] == [
        (date(2026, 5, 20), 10_000.0),
        (date(2026, 6, 1), 5_000.0),
    ]


def test_session_without_snapshots_reports_baseline_contribution(
    db_session: Session,
) -> None:
    # A freshly built session (no snapshot yet) must still report its allocated
    # capital as a contribution and a live anchor point at the as-of date, so its
    # fresh cash is not mistaken for profit (which inflated lifetime P&L / total
    # return by the whole allocation).
    _make_session(db_session, name="Delta", strategy_key="s4", allocated=10_000.0)

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    assert len(perf.contributions) == 1
    assert perf.contributions[0].amount == 10_000.0
    assert perf.contributions[0].effective_date == _TODAY
    assert len(perf.points) == 1
    assert perf.points[0].date == _TODAY
    assert perf.points[0].value == perf.current_value
    # All cash, no gain yet: value equals contributed capital, so no P&L.
    assert perf.pnl == 0.0


def test_range_fees_sum_crypto_notional_within_window(db_session: Session) -> None:
    session_row = _make_session(db_session, name="Gamma", strategy_key="s3")
    # Catalogue the traded tickers so the fee join can classify them. Only crypto
    # notional is charged a fee; equities are commission-free.
    assets_service.add_asset(
        db_session, "TECH", _provider(sector_key="technology"), _broker()
    )
    assets_service.add_asset(
        db_session,
        "BTC-USD",
        _provider(quote_type="CRYPTOCURRENCY", sector_key=None),
        _broker(),
    )
    # Two crypto trades inside the 1M window, one crypto trade before it, plus an
    # in-window equity trade (contributes no fee).
    _add_trade(
        db_session, session_row.id, ticker="BTC-USD", quantity=1.0, price=100.0,
        executed_at=datetime(2026, 5, 1, tzinfo=UTC),  # before window
    )
    _add_trade(
        db_session, session_row.id, ticker="BTC-USD", quantity=1.0, price=200.0,
        executed_at=datetime(2026, 6, 1, tzinfo=UTC),  # in window
    )
    _add_trade(
        db_session, session_row.id, ticker="BTC-USD", quantity=2.0, price=300.0,
        executed_at=datetime(2026, 6, 10, tzinfo=UTC),  # in window
    )
    _add_trade(
        db_session, session_row.id, ticker="TECH", quantity=10.0, price=50.0,
        executed_at=datetime(2026, 6, 10, tzinfo=UTC),  # in window, equity -> no fee
    )

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    # Only the two in-window crypto trades count: 0.0025 × (200 + 600).
    in_window_crypto_notional = 1.0 * 200.0 + 2.0 * 300.0
    assert overview.sessions[0].fees == pytest.approx(
        settings.CRYPTO_FEE_PCT * in_window_crypto_notional
    )


def test_only_active_sessions_are_included(db_session: Session) -> None:
    active = _make_session(db_session, name="Active", strategy_key="a")
    closed = _make_session(db_session, name="Closed", strategy_key="c")
    paper_trading_service.update_session_status(
        db_session, closed.id, SessionStatus.STOPPED
    )

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    assert [p.id for p in overview.sessions] == [active.id]


# --- automation summary -----------------------------------------------------


def test_automation_summary_reports_each_field(db_session: Session) -> None:
    session_row = _make_session(db_session, name="Auto", strategy_key="auto")
    # Latest rebalance run (newest) and an older one.
    _add_event(
        db_session,
        event_type=EventType.REBALANCE,
        status=EventStatus.SUCCEEDED,
        created_at=datetime(2026, 5, 1, tzinfo=UTC),
    )
    latest = _add_event(
        db_session,
        event_type=EventType.REBALANCE,
        status=EventStatus.PARTIAL,
        created_at=datetime(2026, 6, 10, tzinfo=UTC),
    )
    # A failed run inside the range and one before it.
    _add_event(
        db_session,
        event_type=EventType.REBALANCE,
        status=EventStatus.FAILED,
        created_at=datetime(2026, 6, 2, tzinfo=UTC),
    )
    _add_event(
        db_session,
        event_type=EventType.REBALANCE,
        status=EventStatus.FAILED,
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    # An in-flight rebalance tied to the active session (older than the latest run
    # so the "latest" assertion still points at the PARTIAL run).
    _add_event(
        db_session,
        event_type=EventType.REBALANCE,
        status=EventStatus.RUNNING,
        created_at=datetime(2026, 6, 5, tzinfo=UTC),
        session_id=session_row.id,
    )

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    automation = overview.automation
    assert automation.latest_run is not None
    assert automation.latest_run.id == latest.id
    assert automation.latest_run.status == EventStatus.PARTIAL.value
    assert automation.in_flight is True
    # Only the in-range failed run counts (the January one is outside 1M).
    assert automation.failed_in_range == 1
    # Next run is the same-day 16:15 ET slot (after the 12:00 UTC = 08:00 ET now).
    assert automation.next_run_approx > _NOW
    assert automation.next_run_is_approximate is True


# --- recent activity --------------------------------------------------------


def test_recent_activity_ordered_capped_and_labeled(db_session: Session) -> None:
    session_row = _make_session(db_session, name="Feed", strategy_key="feed")
    # One event outside the range (must be excluded).
    _add_event(
        db_session,
        event_type=EventType.BUILD,
        status=EventStatus.SUCCEEDED,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        session_id=session_row.id,
    )
    # More in-range events than the cap, ascending in time.
    for i in range(RECENT_ACTIVITY_LIMIT + 3):
        _add_event(
            db_session,
            event_type=EventType.REBALANCE,
            status=EventStatus.SUCCEEDED,
            created_at=datetime(2026, 6, 1, tzinfo=UTC) + timedelta(hours=i),
            session_id=session_row.id,
        )

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    activity = overview.recent_activity
    assert len(activity) == RECENT_ACTIVITY_LIMIT
    # Newest first.
    times = [entry.created_at for entry in activity]
    assert times == sorted(times, reverse=True)
    # Session label resolved from the portfolio name.
    assert activity[0].session_label == "Feed"
    assert activity[0].kind == EventType.REBALANCE.value


# --- universe balance & performers ------------------------------------------


def _seed_assets(db_session: Session) -> dict[str, int]:
    """Seed TECH + FIN (eligible) and BTC-USD (crypto, no sector); return ids."""
    ids: dict[str, int] = {}
    tech = assets_service.add_asset(
        db_session, "TECH", _provider(sector_key="technology"), _broker()
    )
    fin = assets_service.add_asset(
        db_session, "FIN", _provider(sector_key="financial-services"), _broker()
    )
    btc = assets_service.add_asset(
        db_session,
        "BTC-USD",
        _provider(quote_type="CRYPTOCURRENCY", sector_key=None),
        _broker(),
    )
    ids["TECH"] = tech.id
    ids["FIN"] = fin.id
    ids["BTC-USD"] = btc.id
    return ids


def test_universe_balance_reflects_current_composition(db_session: Session) -> None:
    _seed_assets(db_session)

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    balance = overview.universe_balance
    assert balance.total == 3
    assert balance.eligible == 3
    assert balance.ineligible == 0
    # technology, financial-services, and the "no sector" bucket for crypto.
    assert balance.sectors_count == 3
    assert balance.top_category_key == "stock"
    assert balance.top_category_share == 2 / 3


def test_universe_balance_leaves_out_watchlist_assets(db_session: Session) -> None:
    _seed_assets(db_session)
    assets_service.add_asset(
        db_session,
        "WATCH",
        _provider(sector_key="energy"),
        _broker(),
        membership=AssetMembership.WATCHLIST,
    )

    balance = _overview(db_session).universe_balance

    assert (balance.total, balance.eligible, balance.ineligible) == (3, 3, 0)
    assert balance.sectors_count == 3
    assert balance.top_category_share == 2 / 3


def test_universe_balance_is_range_independent(db_session: Session) -> None:
    _seed_assets(db_session)

    month = service.get_dashboard_overview(
        db_session, range_=DashboardRange.MONTH, broker=StubBroker(), today=_TODAY
    )
    year = service.get_dashboard_overview(
        db_session, range_=DashboardRange.YEAR, broker=StubBroker(), today=_TODAY
    )

    assert month.universe_balance == year.universe_balance


def test_performers_ranked_and_exclude_insufficient_history(
    db_session: Session,
) -> None:
    ids = _seed_assets(db_session)
    # TECH: +20% over the window; FIN: -10%; BTC-USD: only one close -> excluded.
    price_history_service.store_closes(
        db_session,
        ids["TECH"],
        [(date(2026, 6, 1), 100.0), (date(2026, 6, 10), 120.0)],
    )
    price_history_service.store_closes(
        db_session,
        ids["FIN"],
        [(date(2026, 6, 1), 100.0), (date(2026, 6, 10), 90.0)],
    )
    price_history_service.store_closes(
        db_session, ids["BTC-USD"], [(date(2026, 6, 10), 100.0)]
    )
    db_session.flush()

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    performers = overview.universe_performers
    best_tickers = [e.ticker for e in performers.best]
    worst_tickers = [e.ticker for e in performers.worst]
    # Only TECH and FIN have enough history; BTC-USD is excluded.
    assert best_tickers == ["TECH", "FIN"]
    assert worst_tickers == ["FIN", "TECH"]
    assert performers.best[0].ticker == "TECH"
    assert abs(performers.best[0].return_pct - 0.2) < 1e-9


# --- benchmark overlay series -----------------------------------------------


def test_benchmark_series_windowed_with_anchor_and_names(
    db_session: Session,
) -> None:
    session_row = _make_session(db_session, name="Alpha", strategy_key="s1")
    # Plotted session era (1M window start = 2026-05-16): one snapshot inside.
    _add_snapshot(db_session, session_row.id, on=date(2026, 6, 5), total_value=10_000.0)
    # S&P 500 closes: one strictly before the floor (anchor), two on/after it.
    _add_benchmark_price(
        db_session, benchmark=Benchmark.SP500, on=date(2026, 6, 1), close=100.0
    )
    _add_benchmark_price(
        db_session, benchmark=Benchmark.SP500, on=date(2026, 6, 5), close=110.0
    )
    _add_benchmark_price(
        db_session, benchmark=Benchmark.SP500, on=date(2026, 6, 10), close=121.0
    )

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    # One entry per catalog benchmark, in catalog order, each carrying its name.
    assert [s.benchmark_id for s in overview.benchmark_series] == [
        b.value for b in Benchmark
    ]
    sp500 = next(
        s for s in overview.benchmark_series if s.benchmark_id == Benchmark.SP500.value
    )
    assert sp500.name == "S&P 500"
    # Floor is the earliest plotted session date (2026-06-05): the pre-floor close
    # is prepended as the rebasing anchor, then every close on/after the floor.
    assert [(p.date, p.price) for p in sp500.points] == [
        (date(2026, 6, 1), 100.0),
        (date(2026, 6, 5), 110.0),
        (date(2026, 6, 10), 121.0),
    ]


def test_benchmark_series_prices_contribution_before_range_start(
    db_session: Session,
) -> None:
    # Two active sessions; "Alpha" opened BEFORE the 1M window start (2026-05-16):
    # its first snapshot (2026-05-01) is its opening-contribution date, which
    # precedes the earliest range-windowed value point (2026-06-05). The benchmark
    # overlay floor must reach back to price that early contribution so Alpha's
    # capital is not dropped from the benchmark line.
    alpha = _make_session(db_session, name="Alpha", strategy_key="s1")
    _add_snapshot(db_session, alpha.id, on=date(2026, 5, 1), total_value=10_000.0)
    _add_snapshot(db_session, alpha.id, on=date(2026, 6, 5), total_value=10_500.0)
    beta = _make_session(db_session, name="Beta", strategy_key="s2")
    _add_snapshot(db_session, beta.id, on=date(2026, 6, 5), total_value=10_000.0)

    # Alpha's earliest contribution date (its first snapshot).
    earliest_contribution = date(2026, 5, 1)

    # S&P 500 closes. Under the OLD (too-narrow) floor the anchor would be the
    # 2026-05-10 close — AFTER Alpha's 2026-05-01 contribution — so that
    # contribution would be unpriceable and dropped. The fix lowers the floor to
    # the contribution date, so the 2026-04-20 close is prepended as the anchor.
    for on, close in [
        (date(2026, 4, 20), 100.0),
        (date(2026, 5, 10), 105.0),
        (date(2026, 6, 5), 110.0),
        (date(2026, 6, 10), 121.0),
    ]:
        _add_benchmark_price(db_session, benchmark=Benchmark.SP500, on=on, close=close)

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    sp500 = next(
        s for s in overview.benchmark_series if s.benchmark_id == Benchmark.SP500.value
    )
    # The series includes a close on/before Alpha's earliest contribution, so the
    # client can price it. (Under the old floor the earliest point was 2026-05-10,
    # after the contribution, and Alpha was dropped.)
    assert min(p.date for p in sp500.points) <= earliest_contribution
    assert [(p.date, p.price) for p in sp500.points] == [
        (date(2026, 4, 20), 100.0),
        (date(2026, 5, 10), 105.0),
        (date(2026, 6, 5), 110.0),
        (date(2026, 6, 10), 121.0),
    ]


def test_benchmark_series_contribution_floor_is_noop_for_max_range(
    db_session: Session,
) -> None:
    # For the Max range, value points are not windowed, so the floor already sits
    # at the earliest snapshot (= the opening-contribution date). Folding
    # contribution dates into the floor cannot move it: the overlay is unchanged.
    alpha = _make_session(db_session, name="Alpha", strategy_key="s1")
    _add_snapshot(db_session, alpha.id, on=date(2026, 5, 1), total_value=10_000.0)
    _add_snapshot(db_session, alpha.id, on=date(2026, 6, 5), total_value=10_500.0)

    for on, close in [
        (date(2026, 4, 20), 100.0),
        (date(2026, 5, 1), 104.0),
        (date(2026, 6, 5), 110.0),
    ]:
        _add_benchmark_price(db_session, benchmark=Benchmark.SP500, on=on, close=close)

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MAX,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    sp500 = next(
        s for s in overview.benchmark_series if s.benchmark_id == Benchmark.SP500.value
    )
    # Floor is the earliest snapshot (2026-05-01); the 2026-04-20 close is the
    # prepended anchor. Identical to pre-fix behavior for Max.
    assert [(p.date, p.price) for p in sp500.points] == [
        (date(2026, 4, 20), 100.0),
        (date(2026, 5, 1), 104.0),
        (date(2026, 6, 5), 110.0),
    ]


def test_benchmark_without_prices_is_present_but_empty(
    db_session: Session,
) -> None:
    session_row = _make_session(db_session, name="Alpha", strategy_key="s1")
    _add_snapshot(db_session, session_row.id, on=date(2026, 6, 5), total_value=10_000.0)
    _add_benchmark_price(
        db_session, benchmark=Benchmark.SP500, on=date(2026, 6, 5), close=100.0
    )

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    # Every catalog benchmark is represented; those with no stored prices have an
    # empty points list rather than being omitted or raising.
    assert len(overview.benchmark_series) == len(list(Benchmark))
    djia = next(
        s for s in overview.benchmark_series if s.benchmark_id == Benchmark.DJIA.value
    )
    assert djia.points == []


def test_benchmark_series_empty_system_lists_catalog_with_empty_points(
    db_session: Session,
) -> None:
    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    assert [s.benchmark_id for s in overview.benchmark_series] == [
        b.value for b in Benchmark
    ]
    assert all(s.points == [] for s in overview.benchmark_series)


# --- per-session since-inception benchmark value ----------------------------


def test_session_benchmark_value_is_contribution_buy_and_hold(
    db_session: Session,
) -> None:
    # One session opening at 10,000 on 2026-06-05; its own benchmark (S&P 500) runs
    # 100 at the opening date to a latest close of 121. The since-inception value is
    # the contribution-aware buy-and-hold at today's as_of: 10,000 * 121/100 = 12,100.
    session_row = _make_session(db_session, name="Alpha", strategy_key="s1")
    _add_snapshot(db_session, session_row.id, on=date(2026, 6, 5), total_value=10_000.0)
    _add_benchmark_price(
        db_session, benchmark=Benchmark.SP500, on=date(2026, 6, 5), close=100.0
    )
    _add_benchmark_price(
        db_session, benchmark=Benchmark.SP500, on=date(2026, 6, 10), close=121.0
    )

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    assert perf.benchmark_value == pytest.approx(12_100.0)


def test_session_benchmark_value_sums_contributions(db_session: Session) -> None:
    # Opening 10,000 at 2026-05-20 (S&P 500 = 100) plus a 5,000 increase effective
    # 2026-06-01 (S&P 500 = 110). Latest close is 121 at 2026-06-10. The buy-and-hold
    # value is 10,000*121/100 + 5,000*121/110 = 12,100 + 5,500 = 17,600.
    session_row = _make_session(
        db_session, name="Gamma", strategy_key="s3", allocated=15_000.0
    )
    _add_snapshot(db_session, session_row.id, on=date(2026, 5, 20), total_value=10_000.0)
    _add_snapshot(db_session, session_row.id, on=date(2026, 6, 5), total_value=16_000.0)
    db_session.add(
        SessionCapitalEvent(
            session_id=session_row.id,
            amount=5_000.0,
            effective_date=date(2026, 6, 1),
        )
    )
    db_session.flush()
    for on, close in [
        (date(2026, 5, 20), 100.0),
        (date(2026, 6, 1), 110.0),
        (date(2026, 6, 10), 121.0),
    ]:
        _add_benchmark_price(db_session, benchmark=Benchmark.SP500, on=on, close=close)

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    assert perf.benchmark_value == pytest.approx(17_600.0)


def test_session_benchmark_value_is_none_when_unpriceable(
    db_session: Session,
) -> None:
    # The session has a contribution but no stored benchmark closes, so the
    # buy-and-hold cannot be priced and the value degrades to None.
    session_row = _make_session(db_session, name="Alpha", strategy_key="s1")
    _add_snapshot(db_session, session_row.id, on=date(2026, 6, 5), total_value=10_000.0)

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    assert perf.benchmark_value is None


def test_session_benchmark_value_is_none_without_prices(
    db_session: Session,
) -> None:
    # The session has a baseline contribution, but with no stored benchmark prices
    # there is nothing to value the buy-and-hold against, so benchmark_value is None.
    _make_session(db_session, name="Delta", strategy_key="s4")

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    assert len(perf.contributions) == 1
    assert perf.benchmark_value is None


# --- HTTP layer -------------------------------------------------------------


def test_overview_endpoint_returns_payload(
    client: TestClient, db_session: Session
) -> None:
    _make_session(db_session, name="Alpha", strategy_key="s1")

    response = client.get("/api/v1/dashboard/overview", params={"range": "1M"})

    assert response.status_code == 200
    body = response.json()
    assert body["range"] == "1M"
    assert isinstance(body["sessions"], list)
    # The since-inception benchmark value is serialised per session (nullable).
    assert all("benchmark_value" in s for s in body["sessions"])
    assert "automation" in body
    assert "universe_balance" in body
    assert "universe_performers" in body
    # Every catalog benchmark is present for the combined-equity overlay.
    assert isinstance(body["benchmark_series"], list)
    assert len(body["benchmark_series"]) == len(list(Benchmark))
    # The market-state indicator serialises as a boolean on the payload.
    assert isinstance(body["market_open"], bool)


def test_overview_endpoint_rejects_unsupported_range(client: TestClient) -> None:
    response = client.get("/api/v1/dashboard/overview", params={"range": "7D"})

    assert response.status_code == 422


def test_overview_endpoint_requires_range(client: TestClient) -> None:
    response = client.get("/api/v1/dashboard/overview")

    assert response.status_code == 422


# --- range realised / unrealised triple -------------------------------------


def _add_closed_position(
    db_session: Session,
    session_id: uuid.UUID,
    *,
    pnl: float,
    exit_on: datetime,
) -> None:
    # record_closed_position derives realized_pnl = (exit - entry) * qty; use qty 1
    # with entry 100 so exit = 100 + pnl yields exactly `pnl`.
    paper_trading_service.record_closed_position(
        db_session,
        session_id=session_id,
        ticker="TECH",
        quantity=1.0,
        entry_price=100.0,
        exit_price=100.0 + pnl,
        entry_date=exit_on - timedelta(days=1),
        exit_date=exit_on,
    )


def _add_baseline_snapshot(
    db_session: Session,
    session_id: uuid.UUID,
    *,
    on: date,
    unrealized: float,
) -> None:
    db_session.add(
        SessionValueSnapshot(
            session_id=session_id,
            snapshot_date=on,
            total_value=10_000.0,
            cash_value=9_000.0,
            positions_value=1_000.0,
            daily_pnl=0.0,
            daily_pnl_pct=0.0,
            positions=[{"unrealized_pnl": unrealized}],
        )
    )
    db_session.flush()


def test_session_range_realised_and_unrealised_emitted(db_session: Session) -> None:
    session_row = _make_session(
        db_session, name="Triple", strategy_key="s5", allocated=10_000.0
    )
    # Range (1M) starts 2026-05-16. One closed lot inside the window, one before it:
    # only the in-window lot's realised P&L counts toward the range figure.
    _add_closed_position(
        db_session, session_row.id, pnl=500.0, exit_on=datetime(2026, 6, 1, tzinfo=UTC)
    )
    _add_closed_position(
        db_session, session_row.id, pnl=999.0, exit_on=datetime(2026, 5, 1, tzinfo=UTC)
    )
    # Baseline snapshot on/before the range start carries +300 unrealised. With no
    # open positions the current live unrealised is 0, so the range figure nets to
    # 0 − 300 = −300.
    _add_baseline_snapshot(
        db_session, session_row.id, on=date(2026, 5, 10), unrealized=300.0
    )

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    assert perf.realised_pnl == pytest.approx(500.0)
    assert perf.unrealised_pnl == pytest.approx(-300.0)


def test_session_max_range_realised_cumulative_unrealised_live(
    db_session: Session,
) -> None:
    session_row = _make_session(
        db_session, name="MaxTriple", strategy_key="s6", allocated=10_000.0
    )
    # Cumulative realised lives on the session row; an in-window-only sum would miss
    # the pre-window lot. Max must report the cumulative total_pnl.
    paper_trading_service.update_session_last_run(
        db_session, session_row.id, pnl_delta=1_234.0
    )
    # A baseline snapshot exists, but Max has no range start so it must be ignored:
    # unrealised collapses to the current live figure (0 with no open positions).
    _add_baseline_snapshot(
        db_session, session_row.id, on=date(2026, 5, 10), unrealized=300.0
    )

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MAX,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    assert perf.realised_pnl == pytest.approx(1_234.0)
    assert perf.unrealised_pnl == pytest.approx(0.0)


def test_session_without_activity_has_zero_realised_unrealised(
    db_session: Session,
) -> None:
    _make_session(db_session, name="Zeroed", strategy_key="s7", allocated=10_000.0)

    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=StubBroker(),
        today=_TODAY,
        now=_NOW,
    )

    perf = overview.sessions[0]
    assert perf.realised_pnl == pytest.approx(0.0)
    assert perf.unrealised_pnl == pytest.approx(0.0)


# --- market-state indicator -------------------------------------------------


class _ClockBroker(StubBroker):
    """A stub whose ``is_market_open`` is fixed, or raises to exercise fallback."""

    def __init__(self, *, open_: bool = True, raises: bool = False) -> None:
        super().__init__()
        self._open = open_
        self._raises = raises

    def is_market_open(self) -> bool:
        if self._raises:
            raise RuntimeError("clock unreachable")
        return self._open


@pytest.mark.parametrize("is_open", [True, False])
def test_overview_reports_market_state_from_broker(
    db_session: Session, is_open: bool
) -> None:
    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=_ClockBroker(open_=is_open),
        today=_TODAY,
        now=_NOW,
    )

    assert overview.market_open is is_open


def test_overview_market_state_defaults_open_on_clock_failure(
    db_session: Session,
) -> None:
    # A broker whose clock call raises must not fail the overview; the market
    # state falls back to open, matching the valuation layer's convention.
    overview = service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=_ClockBroker(raises=True),
        today=_TODAY,
        now=_NOW,
    )

    assert overview.market_open is True


# --- rebalance failures, retired models, broker outage ------------------------


def _rebalance_event(
    db_session: Session,
    row: PaperTradingSession,
    *,
    status: EventStatus,
    at: datetime,
    error: str | None = None,
) -> None:
    db_session.add(
        AIPortfolioEvent(
            session_id=row.id,
            portfolio_id=row.portfolio_id,
            event_type=EventType.REBALANCE.value,
            status=status.value,
            model=row.model,
            error=error,
            created_at=at,
        )
    )
    db_session.flush()


def _overview(db_session: Session, broker: StubBroker | None = None):
    return service.get_dashboard_overview(
        db_session,
        range_=DashboardRange.MONTH,
        broker=broker or _ClockBroker(),
        today=_TODAY,
        now=_NOW,
    )


def test_failing_session_listed_with_model_and_error(db_session: Session) -> None:
    row = _make_session(db_session, name="Old", strategy_key="fail-1")
    row.model = "gpt-5-mini"
    _rebalance_event(
        db_session,
        row,
        status=EventStatus.FAILED,
        at=_NOW - timedelta(hours=3),
        error="model gpt-5-mini not found",
    )

    failing = _overview(db_session).automation.failing_sessions

    assert [f.id for f in failing] == [row.id]
    assert failing[0].model == "gpt-5-mini"
    assert failing[0].model_retired is True
    assert failing[0].error == "model gpt-5-mini not found"


def test_recovered_session_not_listed_as_failing(db_session: Session) -> None:
    row = _make_session(db_session, name="Ok", strategy_key="fail-2")
    _rebalance_event(
        db_session, row, status=EventStatus.FAILED, at=_NOW - timedelta(days=2)
    )
    _rebalance_event(
        db_session, row, status=EventStatus.SUCCEEDED, at=_NOW - timedelta(hours=3)
    )

    assert _overview(db_session).automation.failing_sessions == []


def test_failing_sessions_ignore_the_range(db_session: Session) -> None:
    row = _make_session(db_session, name="Long", strategy_key="fail-3")
    _rebalance_event(
        db_session, row, status=EventStatus.FAILED, at=_NOW - timedelta(days=200)
    )

    failing = _overview(db_session).automation.failing_sessions

    assert [f.id for f in failing] == [row.id]


def test_retired_model_sessions_listed(db_session: Session) -> None:
    old_a = _make_session(db_session, name="A", strategy_key="ret-a")
    old_b = _make_session(db_session, name="B", strategy_key="ret-b")
    _make_session(db_session, name="C", strategy_key="ret-c")
    old_a.model = "gpt-5-mini"
    old_b.model = "gpt-5-mini"
    db_session.flush()

    retired = _overview(db_session).automation.retired_model_sessions

    assert {r.id for r in retired} == {old_a.id, old_b.id}
    assert all(r.model == "gpt-5-mini" for r in retired)


class _OutageBroker(StubBroker):
    """A broker that is unreachable: every call fails like a connection error."""

    def is_market_open(self) -> bool:
        raise BrokerConnectionError("Alpaca unreachable")

    def get_quotes(self, symbols: list[str]):
        raise BrokerConnectionError("Alpaca unreachable")


def test_overview_degrades_to_snapshot_values_when_broker_unreachable(
    db_session: Session,
) -> None:
    row = _make_session(db_session, name="Snap", strategy_key="out-1")
    _add_snapshot(
        db_session, row.id, on=_TODAY - timedelta(days=1), total_value=12_345.0
    )

    overview = _overview(db_session, _OutageBroker())

    assert overview.broker_reachable is False
    perf = next(p for p in overview.sessions if p.id == row.id)
    assert perf.current_value == pytest.approx(12_345.0)


def test_overview_reports_reachable_broker(db_session: Session) -> None:
    assert _overview(db_session).broker_reachable is True


def test_overview_endpoint_exposes_new_fields(client: TestClient) -> None:
    body = client.get("/api/v1/dashboard/overview?range=1M").json()

    assert body["broker_reachable"] is True
    assert body["automation"]["failing_sessions"] == []
    assert body["automation"]["retired_model_sessions"] == []
