"""Shared builders for the backtest tests."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.orm import Session

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.assets.models import Asset, AssetListEntry
from cadence.backtests import service
from cadence.backtests.constants import BacktestBarSize, BacktestSegment, BacktestStatus
from cadence.backtests.metrics import Costs
from cadence.backtests.models import BacktestResult, BacktestRun, BacktestTrade
from cadence.credentials.service import AlpacaKeys, KeySet
from cadence.strategy_bots.constants import MarketDataFeed

PRESET, OTHER_PRESET = "ma_crossover_algo6", "rsi_mean_reversion_algo16"
TODAY = date(2026, 1, 15)
KEYS = KeySet(owner=LEGACY_OWNER_ID, alpaca=AlpacaKeys(key_id="key-id-1", secret="secret-1"))


def add_stock(
    session: Session, ticker: str, *lists: str, eligible: bool = True
) -> None:
    """Store a stock that is in the given lists, by default in the S&P 500."""
    session.add(
        Asset(
            ticker=ticker,
            name=ticker,
            sector="technology",
            category="stock",
            currency="USD",
            is_eligible=eligible,
            criteria_results=[],
            lists=[AssetListEntry(list=name) for name in lists or ("sp500",)],
        )
    )
    session.flush()


def backtest_request(**changes: Any) -> service.BacktestRequest:
    values: dict[str, Any] = {
        "preset_keys": [PRESET],
        "bar_sizes": [BacktestBarSize.ONE_DAY],
        "tickers": ["AAPL"],
        "start": date(2025, 1, 1),
        "end": date(2025, 12, 31),
        "test_share": 0.3,
        "initial_capital": 10_000.0,
        "costs": Costs(fee_bps=0.0, slippage_bps=3.0),
        "feed": MarketDataFeed.IEX,
        **changes,
    }
    return service.BacktestRequest(**values)


def create_run(
    session: Session,
    *,
    owner: uuid.UUID = LEGACY_OWNER_ID,
    status: BacktestStatus = BacktestStatus.QUEUED,
    **changes: Any,
) -> BacktestRun:
    """A run of a request whose stocks already exist."""
    run = service.create_run(
        session, backtest_request(**changes), owner_user_id=owner, keys=KEYS, today=TODAY
    )
    run.status = status
    session.flush()
    return run


def add_result(
    session: Session,
    run: BacktestRun,
    *,
    preset: str = PRESET,
    segment: BacktestSegment = BacktestSegment.SELECTION,
    total_return: float = 0.1,
    tickers: Sequence[str] = (),
) -> BacktestResult:
    """A stored daily result with one winning trade per ticker."""
    result = BacktestResult(
        run_id=run.id,
        preset_key=preset,
        bar_size=BacktestBarSize.ONE_DAY,
        segment=segment,
        total_return=total_return,
        max_drawdown=0.02,
        closed_trades=len(tickers),
        total_cost=1.5,
        open_positions=0,
        daily_values=[["2025-01-02", 10_000.0], ["2025-01-03", 10_000.0 * (1 + total_return)]],
        trades=[
            BacktestTrade(
                ticker=ticker,
                quantity=10,
                entry_at=datetime(2025, 1, 2, 14, 30, tzinfo=UTC),
                entry_price=100.0,
                entry_reason="entry_signal",
                exit_at=datetime(2025, 1, 3, 14, 30, tzinfo=UTC),
                exit_price=101.0,
                exit_reason="take_profit",
                cost=0.6,
                profit=10.0,
            )
            for ticker in tickers
        ],
    )
    session.add(result)
    session.flush()
    return result
