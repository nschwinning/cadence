"""Starting a portfolio backtest: defaults, validation and frozen settings."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session
from tests.backtest_fixtures import TODAY, add_stock
from tests.portfolio_backtest_fixtures import (
    TICKERS,
    add_stocks,
    create_portfolio_run,
    portfolio_request,
)

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.assets.models import Asset
from cadence.backtests import portfolio_service
from cadence.backtests.errors import InvalidBacktestError
from cadence.backtests.metrics import Costs
from cadence.backtests.models import BacktestRun
from cadence.backtests.portfolio_documents import PortfolioSettings
from cadence.backtests.portfolio_simulator import TradingLimits
from cadence.config import settings
from cadence.credentials.errors import MissingKeysError
from cadence.credentials.service import KeySet
from cadence.portfolio_rules.rules import VARIANTS
from cadence.strategy_bots.constants import MarketDataFeed


@pytest.fixture(autouse=True)
def stocks(db_session: Session) -> None:
    add_stocks(db_session)


def _run_count(session: Session) -> int:
    return session.execute(select(func.count()).select_from(BacktestRun)).scalar_one()


def _settings(run: BacktestRun) -> PortfolioSettings:
    return PortfolioSettings.model_validate(run.settings)


def _create_default(session: Session, **changes: Any) -> PortfolioSettings:
    defaults = vars(portfolio_request())
    return _settings(create_portfolio_run(session, **{**defaults, **changes}))


def test_the_defaults_cover_the_longest_period_with_sip_prices() -> None:
    assert portfolio_service.default_request(TODAY) == portfolio_service.PortfolioRequest(
        start=date(2017, 2, 1),
        end=date(2026, 1, 14),
        initial_capital=10_000.0,
        costs=Costs(fee_bps=0.0, slippage_bps=3.0),
        feed=MarketDataFeed.SIP,
    )


def test_the_default_end_skips_closed_days() -> None:
    # Tuesday after Martin Luther King Day; the last trading day was the Friday before.
    assert portfolio_service.default_request(date(2026, 1, 20)).end == date(2026, 1, 16)


def test_a_run_is_queued_with_its_simulations(db_session: Session) -> None:
    run = create_portfolio_run(db_session)
    assert (run.kind, run.status, run.combinations_done, run.combinations_total) == (
        "portfolio",
        "queued",
        0,
        17,
    )


def test_the_stocks_eligible_now_are_stored(db_session: Session) -> None:
    add_stock(db_session, "BRK-B")
    add_stock(db_session, "WEAK", eligible=False)
    add_stock(db_session, "WATCHED", membership="watchlist")
    add_stock(db_session, "LEAVING")
    db_session.execute(
        update(Asset)
        .where(Asset.ticker == "LEAVING")
        .values(removal_requested_at=datetime(2026, 1, 5, tzinfo=UTC))
    )
    run = create_portfolio_run(db_session)
    add_stock(db_session, "ZZZ")
    stored = [(stock.ticker, stock.symbol) for stock in _settings(run).stocks]
    assert stored == [("BRK-B", "BRK.B"), *((ticker, ticker) for ticker in TICKERS)]


def test_the_variants_and_the_live_limits_are_stored(db_session: Session) -> None:
    stored = _settings(create_portfolio_run(db_session))
    assert stored.variants == dict(VARIANTS)
    assert stored.higher_slippage_bps == 10.0
    assert stored.limits == TradingLimits(cash_reserve=0.015, drift_band=0.02, min_trade_usd=100.0)


def test_a_run_with_the_default_values_is_marked_as_default(db_session: Session) -> None:
    assert _create_default(db_session).is_default


@pytest.mark.parametrize(
    "changes",
    [
        {"start": date(2017, 2, 2)},
        {"end": date(2026, 1, 13)},
        {"start": date(2021, 8, 2), "feed": MarketDataFeed.IEX},
        {"initial_capital": 20_000.0},
        {"costs": Costs(fee_bps=1.0, slippage_bps=3.0)},
        {"costs": Costs(fee_bps=0.0, slippage_bps=5.0)},
    ],
)
def test_a_run_with_any_other_value_is_not_marked_as_default(
    db_session: Session, changes: dict[str, Any]
) -> None:
    assert not _create_default(db_session, **changes).is_default


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"start": date(2016, 6, 1)}, "cannot start before 2017-02-01"),
        ({"start": date(2017, 1, 31)}, "cannot start before 2017-02-01"),
        (
            {"start": date(2021, 8, 1), "end": date(2023, 1, 3), "feed": MarketDataFeed.IEX},
            "cannot start before 2021-08-02",
        ),
        ({"end": TODAY}, "must end before today"),
        ({"start": date(2024, 1, 1), "end": date(2024, 12, 30)}, "at least 12 months"),
        ({"start": date(2024, 2, 29), "end": date(2025, 2, 27)}, "at least 12 months"),
        ({"start": date(2025, 1, 2), "end": date(2024, 1, 2)}, "at least 12 months"),
        ({"initial_capital": 1_000.0}, "at least 5,000 USD"),
        ({"initial_capital": 4_999.99}, "at least 5,000 USD"),
    ],
)
def test_an_invalid_run_is_rejected_with_its_reason(
    db_session: Session, changes: dict[str, Any], reason: str
) -> None:
    with pytest.raises(InvalidBacktestError, match=reason):
        create_portfolio_run(db_session, **changes)
    assert _run_count(db_session) == 0


@pytest.mark.parametrize(
    "changes",
    [
        {"start": date(2024, 1, 1), "end": date(2024, 12, 31)},
        {"start": date(2024, 2, 29), "end": date(2025, 2, 28)},
        {"start": date(2021, 8, 2), "end": date(2023, 1, 3), "feed": MarketDataFeed.IEX},
        {"initial_capital": 5_000.0},
    ],
)
def test_values_at_the_limits_are_accepted(db_session: Session, changes: dict[str, Any]) -> None:
    assert create_portfolio_run(db_session, **changes).status == "queued"


def test_too_few_eligible_stocks_are_rejected(db_session: Session) -> None:
    db_session.execute(delete(Asset).where(Asset.ticker == TICKERS[0]))
    with pytest.raises(InvalidBacktestError, match="Only 29 stocks are eligible; at least 30"):
        create_portfolio_run(db_session)
    assert _run_count(db_session) == 0


def test_missing_alpaca_keys_create_no_run(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ALPACA_STUB", False)
    with pytest.raises(MissingKeysError):
        portfolio_service.create_run(
            db_session,
            portfolio_request(),
            owner_user_id=LEGACY_OWNER_ID,
            keys=KeySet(owner=LEGACY_OWNER_ID),
            today=TODAY,
        )
    assert _run_count(db_session) == 0
