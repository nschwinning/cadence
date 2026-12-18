"""Tests for the dashboard holdings overlap (pure computation, service + HTTP)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from cadence.accounts.models import LEGACY_OWNER_ID, User
from cadence.assets.models import Asset
from cadence.broker.base import ConnectionError as BrokerConnectionError
from cadence.broker.stub import StubBroker
from cadence.dashboard import service
from cadence.dashboard.service import PortfolioHoldings, compute_holdings_overlap
from cadence.paper_trading import service as paper_trading_service
from cadence.paper_trading.constants import Benchmark, SessionStatus
from cadence.paper_trading.models import PaperTradingSession, SessionPosition
from cadence.portfolios import service as portfolios_service
from cadence.strategy_bots import service as bot_service


def _p(pid: str, positions: dict[str, float], label: str | None = None) -> PortfolioHoldings:
    return PortfolioHoldings(id=pid, label=label or pid, positions=positions)


# --- pure computation -------------------------------------------------------


def test_identical_portfolios_overlap_fully() -> None:
    result = compute_holdings_overlap(
        [_p("x", {"A": 600.0, "B": 400.0}), _p("y", {"A": 60.0, "B": 40.0})]
    )
    [pair] = result.pairs
    assert pair.overlap == pytest.approx(1.0)
    assert pair.shared_count == 2
    assert pair.shared_tickers == ["A", "B"]


def test_disjoint_portfolios_pair_present_with_zero() -> None:
    result = compute_holdings_overlap([_p("x", {"A": 1.0, "B": 1.0}), _p("y", {"C": 5.0})])
    [pair] = result.pairs
    assert pair.overlap == 0.0
    assert pair.shared_count == 0
    assert pair.shared_tickers == []


def test_partial_overlap_uses_smaller_weight() -> None:
    result = compute_holdings_overlap(
        [_p("x", {"A": 60.0, "B": 40.0}), _p("y", {"A": 30.0, "C": 70.0})]
    )
    [pair] = result.pairs
    assert pair.overlap == pytest.approx(0.3)
    assert pair.shared_tickers == ["A"]


def test_cash_does_not_dilute_overlap() -> None:
    # Holdings carry only invested value; a half-cash portfolio holds A at 500 of 1000.
    result = compute_holdings_overlap([_p("x", {"A": 500.0}), _p("y", {"A": 1000.0})])
    assert result.pairs[0].overlap == pytest.approx(1.0)


def test_empty_portfolio_counted_but_excluded() -> None:
    result = compute_holdings_overlap(
        [_p("x", {"A": 1.0}), _p("y", {"A": 2.0}), _p("z", {})]
    )
    assert result.portfolio_count == 3
    assert result.invested_portfolio_count == 2
    assert len(result.pairs) == 1
    assert {result.pairs[0].a_id, result.pairs[0].b_id} == {"x", "y"}


def test_fewer_than_two_invested_returns_empty_lists() -> None:
    result = compute_holdings_overlap([_p("x", {"A": 1.0}), _p("y", {})])
    assert (result.portfolio_count, result.invested_portfolio_count) == (2, 1)
    assert result.pairs == []
    assert result.common_holdings == []


def test_pairs_ordered_by_overlap_then_shared_count_then_labels() -> None:
    result = compute_holdings_overlap(
        [
            _p("1", {"A": 1.0, "B": 1.0}, label="Gamma"),
            _p("2", {"A": 1.0, "B": 1.0}, label="Alpha"),
            _p("3", {"C": 1.0}, label="Beta"),
        ]
    )
    assert [(p.a_label, p.b_label) for p in result.pairs] == [
        ("Alpha", "Gamma"),
        ("Alpha", "Beta"),
        ("Beta", "Gamma"),
    ]
    assert result.pairs[0].overlap == pytest.approx(1.0)


def test_common_holdings_ranked_by_holders_then_value_then_ticker() -> None:
    result = compute_holdings_overlap(
        [
            _p("1", {"A": 10.0, "B": 50.0, "C": 1.0, "D": 5.0, "E": 5.0}),
            _p("2", {"A": 10.0, "B": 50.0, "D": 5.0, "E": 5.0}),
            _p("3", {"A": 10.0}),
        ]
    )
    assert [(c.ticker, c.holder_count) for c in result.common_holdings] == [
        ("A", 3),
        ("B", 2),
        ("D", 2),
        ("E", 2),
    ]
    assert result.common_holdings[0].combined_market_value == pytest.approx(30.0)
    assert result.common_holdings[1].combined_market_value == pytest.approx(100.0)


def test_common_holdings_capped_at_top_n() -> None:
    names = {f"T{i:02d}": float(i + 1) for i in range(15)}
    result = compute_holdings_overlap([_p("x", names), _p("y", names)])
    assert len(result.common_holdings) == 10
    assert result.common_holdings[0].ticker == "T14"


def test_tickers_normalised_and_merged() -> None:
    result = compute_holdings_overlap(
        [_p("x", {"aapl": 50.0, " AAPL ": 50.0}), _p("y", {"AAPL": 10.0})]
    )
    pair = result.pairs[0]
    assert pair.shared_tickers == ["AAPL"]
    assert pair.overlap == pytest.approx(1.0)
    assert result.common_holdings[0].combined_market_value == pytest.approx(110.0)


def test_non_positive_values_dropped() -> None:
    result = compute_holdings_overlap(
        [_p("x", {"A": 1.0, "B": 0.0}), _p("y", {"B": 3.0, "C": -1.0})]
    )
    assert result.pairs[0].shared_count == 0


# --- service ----------------------------------------------------------------


def _make_session(
    db_session: Session,
    *,
    name: str,
    positions: dict[str, float],
    owner_user_id: uuid.UUID | None = None,
) -> PaperTradingSession:
    kwargs = {"owner_user_id": owner_user_id} if owner_user_id is not None else {}
    portfolio = portfolios_service.create_portfolio(
        db_session, name=name, stocks=["TECH"], **kwargs
    )
    row = paper_trading_service.create_session(
        db_session,
        portfolio_id=portfolio.id,
        strategy_key=f"s-{name}",
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        allocated_capital=10_000.0,
        benchmark=Benchmark.SP500,
    )
    for ticker, cost in positions.items():
        db_session.add(
            SessionPosition(
                session_id=row.id,
                ticker=ticker,
                quantity=1.0,
                avg_cost=cost,
                opened_at=datetime(2026, 6, 1, tzinfo=UTC),
            )
        )
    db_session.flush()
    return row


class _OutageBroker(StubBroker):
    def is_market_open(self) -> bool:
        raise BrokerConnectionError("Alpaca unreachable")

    def get_quotes(self, symbols: list[str]):  # type: ignore[no-untyped-def]
        raise BrokerConnectionError("Alpaca unreachable")


def test_service_covers_only_callers_active_ai_portfolios(db_session: Session) -> None:
    other = User(id=uuid.uuid4(), username="bob")
    db_session.add(other)
    db_session.flush()
    mine_a = _make_session(db_session, name="Mine A", positions={"AAPL": 100.0})
    mine_b = _make_session(db_session, name="Mine B", positions={"AAPL": 100.0})
    _make_session(db_session, name="Theirs", positions={"AAPL": 100.0}, owner_user_id=other.id)
    stopped = _make_session(db_session, name="Stopped", positions={"AAPL": 100.0})
    stopped.status = SessionStatus.STOPPED.value
    archived = _make_session(db_session, name="Archived", positions={"AAPL": 100.0})
    archived.archived_at = datetime(2026, 6, 2, tzinfo=UTC)
    db_session.flush()

    result = service.get_holdings_overlap(
        db_session, broker=StubBroker(), owner_ids={LEGACY_OWNER_ID}
    )

    assert result.portfolio_count == 2
    [pair] = result.pairs
    assert {pair.a_id, pair.b_id} == {str(mine_a.id), str(mine_b.id)}
    assert {pair.a_label, pair.b_label} == {"Mine A", "Mine B"}
    assert pair.overlap == pytest.approx(1.0)


def test_service_excludes_strategy_bots(db_session: Session) -> None:
    db_session.add(
        Asset(
            ticker="AAPL",
            name="Apple",
            sector="technology",
            category="stock",
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db_session.flush()
    bot_service.create_bot_session(
        db_session,
        strategy_key="ma_crossover",
        tickers=["AAPL"],
        initial_capital=100_000.0,
        benchmark="SP500",
        strategy_params={"fast_period": 2, "slow_period": 3},
    )
    _make_session(db_session, name="Only", positions={"AAPL": 100.0})

    result = service.get_holdings_overlap(db_session, broker=StubBroker())

    assert result.portfolio_count == 1
    assert result.pairs == []


def test_service_values_at_avg_cost_when_broker_unreachable(db_session: Session) -> None:
    _make_session(db_session, name="X", positions={"A": 60.0, "B": 40.0})
    _make_session(db_session, name="Y", positions={"A": 30.0, "C": 70.0})

    result = service.get_holdings_overlap(db_session, broker=_OutageBroker())

    [pair] = result.pairs
    assert pair.overlap == pytest.approx(0.3)
    assert [(c.ticker, c.holder_count) for c in result.common_holdings] == [("A", 2)]
    assert result.common_holdings[0].combined_market_value == pytest.approx(90.0)


# --- HTTP -------------------------------------------------------------------


def test_endpoint_empty_system(client: TestClient) -> None:
    response = client.get("/api/v1/dashboard/holdings-overlap")
    assert response.status_code == 200
    assert response.json() == {
        "portfolio_count": 0,
        "invested_portfolio_count": 0,
        "pairs": [],
        "common_holdings": [],
    }


def test_endpoint_returns_pairs_and_common_holdings(
    client: TestClient, db_session: Session
) -> None:
    a = _make_session(db_session, name="A", positions={"AAPL": 100.0, "MSFT": 100.0})
    b = _make_session(db_session, name="B", positions={"AAPL": 100.0})

    body = client.get("/api/v1/dashboard/holdings-overlap").json()

    assert body["portfolio_count"] == 2
    assert body["invested_portfolio_count"] == 2
    [pair] = body["pairs"]
    assert {pair["a_id"], pair["b_id"]} == {str(a.id), str(b.id)}
    assert set(pair) == {
        "a_id",
        "a_label",
        "b_id",
        "b_label",
        "overlap",
        "shared_count",
        "shared_tickers",
    }
    assert pair["shared_tickers"] == ["AAPL"]
    assert 0.0 < pair["overlap"] <= 1.0
    [common] = body["common_holdings"]
    assert common["ticker"] == "AAPL"
    assert common["holder_count"] == 2
    assert common["combined_market_value"] > 0
