"""Cash pseudo-tickers, declared-cash folding, and scope-aware class caps."""

from __future__ import annotations

from typing import Any

import pytest

from cadence.ai_portfolio import _helpers
from cadence.ai_portfolio._helpers import (
    _add_discovered_assets,
    _candidates_from_universe,
    _guardrail_caps,
    _guardrail_instruction,
    _split_cash_targets,
    is_cash_pseudo_ticker,
)
from cadence.ai_portfolio.agent import AITargetAllocation
from cadence.assets.category import AssetScope
from cadence.assets.models import Asset


def _target(ticker: str, alloc: float) -> AITargetAllocation:
    return AITargetAllocation(
        ticker=ticker,
        company_name=ticker,
        allocation_pct=alloc,
        investment_thesis="t",
        confidence=0.5,
    )


def _asset(ticker: str) -> Asset:
    return Asset(
        ticker=ticker,
        name=ticker,
        sector="financials",
        category="stock",
        is_eligible=True,
    )


@pytest.mark.parametrize("ticker", ["CASH", "usd", "$Cash", "$USD", " cash "])
def test_cash_pseudo_tickers_are_recognised(ticker: str) -> None:
    assert is_cash_pseudo_ticker(ticker)


@pytest.mark.parametrize("ticker", ["AAPL", "CASHX", "USDC", "BTC-USD"])
def test_real_tickers_are_not_cash(ticker: str) -> None:
    assert not is_cash_pseudo_ticker(ticker)


def test_cash_universe_asset_is_not_a_candidate() -> None:
    candidates, dropped = _candidates_from_universe(
        [_asset("AAPL"), _asset("CASH")], {}, apply_gate=False
    )
    assert [c["ticker"] for c in candidates] == ["AAPL"]
    assert dropped == []


def test_discovery_never_adds_a_cash_pseudo_ticker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_add(_session: Any, ticker: str, *_args: Any, **_kw: Any) -> None:
        calls.append(ticker)

    monkeypatch.setattr(_helpers.assets_service, "add_asset", fake_add)
    added = _add_discovered_assets(
        object(),  # type: ignore[arg-type]
        ["USD", "NVDA"],
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
    )
    assert calls == ["NVDA"]
    assert added == ["NVDA"]


def test_split_cash_folds_pseudo_ticker_weight_into_cash() -> None:
    kept, cash = _split_cash_targets([_target("A", 0.6), _target("CASH", 0.4)], 0.0)
    assert [t.ticker for t in kept] == ["A"]
    assert cash == pytest.approx(0.4)


def test_split_cash_combines_declared_cash_and_pseudo_ticker() -> None:
    # (0.1 declared + 0.2 dropped) / (0.7 + 0.2 + 0.1)
    kept, cash = _split_cash_targets([_target("A", 0.7), _target("USD", 0.2)], 0.1)
    assert [t.ticker for t in kept] == ["A"]
    assert cash == pytest.approx(0.3)


def test_split_cash_without_pseudo_tickers_renormalises_declared_cash() -> None:
    kept, cash = _split_cash_targets([_target("A", 0.5), _target("B", 0.3)], 0.2)
    assert len(kept) == 2
    assert cash == pytest.approx(0.2)


def test_split_cash_empty_targets_and_no_cash_is_zero() -> None:
    assert _split_cash_targets([], 0.0) == ([], 0.0)


_CAP_KW: dict[str, Any] = {
    "enabled": True,
    "max_asset_pct": 0.2,
    "max_asset_class_pct": 0.6,
    "max_invested_pct": 0.95,
}


@pytest.mark.parametrize("scope", [AssetScope.STOCKS.value, AssetScope.CRYPTO.value])
def test_single_class_scope_neutralises_class_cap(scope: str) -> None:
    caps = _guardrail_caps(**_CAP_KW, asset_scope=scope)
    assert caps is not None
    assert caps.max_per_class == 1.0
    assert caps.max_per_asset == 0.2
    assert caps.max_invested == 0.95
    instruction = _guardrail_instruction(
        **_CAP_KW, min_positions=4, asset_scope=scope
    )
    assert instruction is not None
    assert instruction.max_per_class is None


def test_both_scope_keeps_class_cap() -> None:
    caps = _guardrail_caps(**_CAP_KW, asset_scope=AssetScope.BOTH.value)
    assert caps is not None
    assert caps.max_per_class == 0.6
    instruction = _guardrail_instruction(
        **_CAP_KW, min_positions=4, asset_scope=AssetScope.BOTH.value
    )
    assert instruction is not None
    assert instruction.max_per_class == 0.6


def test_scope_defaults_to_both() -> None:
    caps = _guardrail_caps(**_CAP_KW)
    assert caps is not None
    assert caps.max_per_class == 0.6
