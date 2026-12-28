"""Evaluating the criteria of a stored stock again."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.backtest_fixtures import add_stock
from tests.fakes import FakeBroker
from tests.watchlist_fixtures import ListedStocks, Listing

from cadence.assets.models import Asset
from cadence.assets.service import RefreshedEvaluation, refresh_evaluation


def _evaluate(
    session: Session, listings: dict[str, Listing], broker: FakeBroker | None = None
) -> tuple[RefreshedEvaluation, Asset]:
    add_stock(session, "NEW", membership="watchlist")
    asset = session.scalars(select(Asset).where(Asset.ticker == "NEW")).one()
    result = refresh_evaluation(
        session, asset, ListedStocks(listings=listings), broker or FakeBroker()
    )
    session.refresh(asset)
    return result, asset


def test_dropped_turnover_is_reported_and_stored(db_session: Session) -> None:
    result, asset = _evaluate(db_session, {"NEW": Listing(daily_volume=1_000.0)})

    assert result == RefreshedEvaluation(True, frozenset({"avg_daily_turnover"}))
    assert asset.is_eligible is False
    assert asset.avg_daily_turnover_usd == 50_000.0
    turnover = next(c for c in asset.criteria_results if c["name"] == "avg_daily_turnover")
    assert turnover["passed"] is False


def test_untradable_stock_is_reported(db_session: Session) -> None:
    result, _ = _evaluate(db_session, {"NEW": Listing()}, FakeBroker(not_tradable={"NEW"}))

    assert result == RefreshedEvaluation(False, frozenset())


def test_young_small_company_fails_only_history_and_market_cap(db_session: Session) -> None:
    result, _ = _evaluate(db_session, {"NEW": Listing(market_cap=5e8, years=1.0)})

    assert result == RefreshedEvaluation(True, frozenset({"history", "market_cap"}))


def test_unknown_ticker_keeps_the_stored_results(db_session: Session) -> None:
    result, asset = _evaluate(db_session, {})

    assert result == RefreshedEvaluation(True, frozenset())
    assert (asset.is_eligible, asset.criteria_results) == (True, [])


def test_missing_metric_is_no_failure_and_keeps_the_stored_results(db_session: Session) -> None:
    result, asset = _evaluate(db_session, {"NEW": Listing(price=None)})

    assert result == RefreshedEvaluation(True, frozenset())
    assert (asset.is_eligible, asset.criteria_results) == (True, [])
