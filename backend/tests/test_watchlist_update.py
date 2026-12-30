"""One weekly update of the watchlist: what it removes, adds and records."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session
from tests.asset_list_fixtures import lists_in
from tests.backtest_fixtures import add_stock
from tests.fakes import FakeBroker, FakeFundamentalsProvider, FakeRecommenderAgent
from tests.test_strategy_bots_service import _add_asset
from tests.watchlist_fixtures import ListedStocks, Listing

from cadence.assets import service as assets_service
from cadence.assets.category import AssetList, UniverseKey
from cadence.broker.base import ConnectionError
from cadence.platform_settings.service import set_universe_target, set_watchlist_target
from cadence.recommendations.errors import RecommendationAgentError
from cadence.recommendations.watchlist_review import StockWithReason, WatchlistReview
from cadence.universe.models import UniverseUpdate
from cadence.watchlist.constants import UpdateStatus
from cadence.watchlist.models import ChangedStock, WatchlistUpdate
from cadence.watchlist.service import list_stocks
from cadence.watchlist.update import UpdateSources, run_update, start_update

NOW = datetime(2026, 3, 2, 16, 30, tzinfo=UTC)
UNIVERSE_SIZE = 20

#: Never enough daily turnover.
ILLIQUID = Listing(daily_volume=1_000.0)


def _named(tickers: Sequence[str]) -> list[StockWithReason]:
    return [StockWithReason(ticker=ticker, reason=f"about {ticker}") for ticker in tickers]


def _update(
    session: Session,
    *,
    target: int,
    watchlist: Sequence[str],
    removals: Sequence[str] = (),
    candidates: Sequence[str] = (),
    listings: dict[str, Listing] | None = None,
    broker: FakeBroker | None = None,
    agent: FakeRecommenderAgent | None = None,
) -> tuple[WatchlistUpdate, FakeRecommenderAgent]:
    """Update a watchlist of the given stocks to a target of ``target`` stocks.

    Every named stock is listed and passes all criteria unless ``listings`` says otherwise.
    """
    for number in range(UNIVERSE_SIZE):
        add_stock(session, f"U{number:02}")
    for ticker in watchlist:
        add_stock(session, ticker, "watchlist")
    set_watchlist_target(session, target * 100 // UNIVERSE_SIZE, updated_by=None)
    agent = agent or FakeRecommenderAgent(
        review=WatchlistReview(removals=_named(removals), candidates=_named(candidates))
    )
    known = dict.fromkeys([*watchlist, *candidates], Listing()) | (listings or {})
    record = start_update(session, now=NOW)
    run_update(
        session,
        record,
        UpdateSources(
            agent, ListedStocks(listings=known), broker or FakeBroker(), FakeFundamentalsProvider()
        ),
    )
    session.refresh(record)
    return record, agent


def _tickers(stocks: Sequence[ChangedStock]) -> list[str]:
    return [stock["ticker"] for stock in stocks]


def _kept(session: Session) -> list[str]:
    return [asset.ticker for asset in list_stocks(session, marked=False)]


def _marked(session: Session) -> list[str]:
    return [asset.ticker for asset in list_stocks(session, marked=True)]


W = [f"W{number}" for number in range(1, 11)]


def test_stock_with_too_little_turnover_is_removed_and_replaced(db_session: Session) -> None:
    record, _ = _update(
        db_session, target=3, watchlist=W[:3], candidates=["NEW"], listings={"W2": ILLIQUID}
    )

    assert record.status == UpdateStatus.SUCCEEDED.value
    assert record.removed == [
        {
            "ticker": "W2",
            "name": "W2",
            "reason": "It no longer meets the minimum average daily turnover.",
        }
    ]
    assert record.added == [{"ticker": "NEW", "name": "NEW Inc.", "reason": "about NEW"}]
    assert _marked(db_session) == ["W2"]
    assert _kept(db_session) == ["NEW", "W1", "W3"]


def test_crypto_does_not_raise_the_target_size(db_session: Session) -> None:
    for number in range(20):
        _add_asset(db_session, f"C{number}-USD", category="crypto")

    record, _ = _update(db_session, target=2, watchlist=W[:2])

    assert record.target_size == 2


def test_stock_the_brokerage_no_longer_trades_is_removed(db_session: Session) -> None:
    record, _ = _update(
        db_session, target=2, watchlist=W[:2], broker=FakeBroker(not_tradable={"W1"})
    )

    assert _tickers(record.removed) == ["W1"]
    assert record.removed[0]["reason"] == "The brokerage no longer trades it."


def test_young_small_and_unknown_stocks_stay(db_session: Session) -> None:
    record, _ = _update(
        db_session,
        target=3,
        watchlist=W[:3],
        listings={
            "W1": Listing(years=0.5),
            "W2": Listing(market_cap=1e8),
            "W3": Listing(price=None),
        },
    )

    assert record.status == UpdateStatus.SUCCEEDED.value
    assert _kept(db_session) == ["W1", "W2", "W3"]


def test_list_that_is_too_long_loses_the_stocks_rated_weakest(db_session: Session) -> None:
    record, agent = _update(
        db_session,
        target=3,
        watchlist=W[:5],
        removals=["w4", "UNKNOWN", "W1", "W2"],
        candidates=["NEW"],
    )

    assert agent.review_requests[0].excess == 2
    assert _tickers(record.removed) == ["W4", "W1"]
    assert record.added == []
    assert _kept(db_session) == ["W2", "W3", "W5"]


def test_stocks_the_ai_did_not_rate_stay_on_a_list_that_is_too_long(db_session: Session) -> None:
    _update(db_session, target=3, watchlist=W[:5], removals=["W4"])

    assert _kept(db_session) == ["W1", "W2", "W3", "W5"]


def test_missing_stocks_are_added_up_to_the_target(db_session: Session) -> None:
    record, agent = _update(
        db_session, target=4, watchlist=W[:2], candidates=["N1", "N2", "N3", "N4"]
    )

    assert agent.review_requests[0].missing == 2
    assert _tickers(record.added) == ["N1", "N2"]
    assert _kept(db_session) == ["N1", "N2", "W1", "W2"]


def test_update_succeeds_with_fewer_valid_candidates_than_missing(db_session: Session) -> None:
    record, _ = _update(
        db_session,
        target=5,
        watchlist=W[:1],
        candidates=["N1", "THIN", "FUND", "FOREIGN", "N2"],
        listings={"THIN": ILLIQUID, "FUND": Listing(quote_type="ETF")},
        broker=FakeBroker(not_found={"FOREIGN"}),
    )

    assert record.status == UpdateStatus.SUCCEEDED.value
    assert _tickers(record.added) == ["N1", "N2"]
    assert _kept(db_session) == ["N1", "N2", "W1"]


def test_at_most_a_fifth_of_the_target_is_replaced(db_session: Session) -> None:
    record, _ = _update(
        db_session,
        target=10,
        watchlist=W,
        removals=["W5", "W4", "W3", "W2"],
        candidates=["N1", "N2", "N3", "N4"],
    )

    assert _tickers(record.removed) == ["W5", "W4"]
    assert _tickers(record.added) == ["N1", "N2"]


def test_replacement_limit_is_rounded_up(db_session: Session) -> None:
    record, _ = _update(
        db_session,
        target=6,
        watchlist=W[:6],
        removals=["W3", "W2", "W1"],
        candidates=["N1", "N2", "N3"],
    )

    assert _tickers(record.removed) == ["W3", "W2"]


def test_stock_stays_when_no_replacement_is_valid(db_session: Session) -> None:
    record, _ = _update(
        db_session,
        target=5,
        watchlist=W[:5],
        removals=["W3"],
        candidates=["THIN"],
        listings={"THIN": ILLIQUID},
    )

    assert record.status == UpdateStatus.SUCCEEDED.value
    assert (record.added, record.removed) == ([], [])
    assert _kept(db_session) == W[:5]


def test_free_places_are_filled_before_anything_is_replaced(db_session: Session) -> None:
    record, _ = _update(
        db_session, target=5, watchlist=W[:4], removals=["W3"], candidates=["N1"]
    )

    assert _tickers(record.added) == ["N1"]
    assert record.removed == []


def test_nothing_better_leaves_the_list_as_it_is(db_session: Session) -> None:
    record, _ = _update(db_session, target=3, watchlist=W[:3], candidates=["N1", "N2"])

    assert record.status == UpdateStatus.SUCCEEDED.value
    assert (record.added, record.removed) == ([], [])


def test_stocks_removed_in_the_last_90_days_are_not_added(db_session: Session) -> None:
    for ticker, days in (("LATELY-A", 21), ("LONGAGO", 91)):
        db_session.add(
            WatchlistUpdate(
                started_at=NOW - timedelta(days=days),
                status=UpdateStatus.SUCCEEDED.value,
                target_size=3,
                removed=[ChangedStock(ticker=ticker, name=ticker, reason="weak")],
            )
        )
    db_session.flush()

    record, agent = _update(
        db_session, target=3, watchlist=W[:1], candidates=["LATELY.A", "LONGAGO"]
    )

    assert "LATELY-A" in agent.review_requests[0].excluded_tickers
    assert "LONGAGO" not in agent.review_requests[0].excluded_tickers
    assert _tickers(record.added) == ["LONGAGO"]


def _universe_update(
    session: Session,
    *,
    days_ago: int,
    status: UpdateStatus = UpdateStatus.SUCCEEDED,
    index: Sequence[str] = (),
    removed: Sequence[str] = (),
) -> None:
    session.add(
        UniverseUpdate(
            started_at=NOW - timedelta(days=days_ago),
            status=status.value,
            target_stocks=130,
            index_symbols=list(index),
            removed=[ChangedStock(ticker=ticker, name=ticker, reason="") for ticker in removed],
        )
    )
    session.flush()


def test_stocks_in_the_index_at_the_last_successful_universe_update_are_not_added(
    db_session: Session,
) -> None:
    set_universe_target(db_session, UniverseKey.SP500, 130, updated_by=None)
    _universe_update(db_session, days_ago=35, index=["FORMER", "BIG.B"])
    _universe_update(db_session, days_ago=5, index=["BIG.B"])
    _universe_update(db_session, days_ago=1, status=UpdateStatus.FAILED)

    record, agent = _update(
        db_session, target=3, watchlist=W[:1], candidates=["BIG-B", "FORMER"]
    )

    assert "BIG.B" in agent.review_requests[0].excluded_tickers
    assert _tickers(record.added) == ["FORMER"]


def test_stocks_removed_from_the_universe_in_the_last_90_days_are_not_added(
    db_session: Session,
) -> None:
    set_universe_target(db_session, UniverseKey.SP500, 130, updated_by=None)
    _universe_update(db_session, days_ago=91, removed=["LONGAGO"])
    _universe_update(db_session, days_ago=30, removed=["LATELY"])

    record, agent = _update(
        db_session, target=3, watchlist=W[:1], candidates=["LATELY", "LONGAGO"]
    )

    assert "LATELY" in agent.review_requests[0].excluded_tickers
    assert _tickers(record.added) == ["LONGAGO"]


def test_universe_updates_do_not_matter_without_a_universe_target(db_session: Session) -> None:
    _universe_update(db_session, days_ago=5, index=["BIG"], removed=["LATELY"])

    record, _ = _update(db_session, target=3, watchlist=W[:1], candidates=["BIG", "LATELY"])

    assert _tickers(record.added) == ["BIG", "LATELY"]


def test_stocks_already_tracked_are_not_added(db_session: Session) -> None:
    record, agent = _update(
        db_session, target=3, watchlist=W[:2], candidates=["U00", "W1", "NEW"]
    )

    assert {"U00", "W1"} <= set(agent.review_requests[0].excluded_tickers)
    assert _tickers(record.added) == ["NEW"]


def test_midcap_stocks_do_not_change_the_size_of_the_watchlist(db_session: Session) -> None:
    for number in range(130):
        add_stock(db_session, f"M{number:03}", "sp_midcap_400")

    record, _ = _update(db_session, target=4, watchlist=W[:3], candidates=["N1", "N2", "N3"])

    assert _tickers(record.added) == ["N1"]
    assert len(_kept(db_session)) == 4


def test_proposed_midcap_stock_joins_the_watchlist_and_stays_in_its_universe(
    db_session: Session,
) -> None:
    add_stock(db_session, "MID1", "sp_midcap_400")

    record, _ = _update(db_session, target=4, watchlist=W[:3], candidates=["MID1"])

    assert _tickers(record.added) == ["MID1"]
    assert lists_in(db_session, "MID1") == {"sp_midcap_400", "watchlist"}


def test_proposed_midcap_stock_with_too_little_turnover_stays_only_in_its_universe(
    db_session: Session,
) -> None:
    add_stock(db_session, "MID1", "sp_midcap_400")

    record, _ = _update(
        db_session,
        target=4,
        watchlist=W[:3],
        candidates=["MID1", "N1"],
        listings={"MID1": Listing(daily_volume=1_000.0)},
    )

    assert _tickers(record.added) == ["N1"]
    assert lists_in(db_session, "MID1") == {"sp_midcap_400"}


def test_midcap_update_excludes_no_candidate(db_session: Session) -> None:
    set_universe_target(db_session, UniverseKey.SP500, 55, updated_by=None)
    set_universe_target(db_session, UniverseKey.SP_MIDCAP_400, 55, updated_by=None)
    db_session.add(
        UniverseUpdate(
            universe="sp_midcap_400",
            status=UpdateStatus.SUCCEEDED.value,
            started_at=NOW - timedelta(days=1),
            target_stocks=55,
            index_symbols=["MID1"],
            removed=[{"ticker": "MID2", "name": "MID2 Corp.", "reason": "Left."}],
        )
    )
    db_session.flush()

    record, _ = _update(db_session, target=4, watchlist=W[:2], candidates=["MID1", "MID2"])

    assert _tickers(record.added) == ["MID1", "MID2"]


def test_added_stock_has_its_evaluation_and_fundamentals(db_session: Session) -> None:
    _update(db_session, target=1, watchlist=[], candidates=["NEW"])

    (asset,) = assets_service.list_assets(db_session, lists=[AssetList.WATCHLIST])
    assert asset.ticker == "NEW"
    assert {criterion["name"] for criterion in asset.criteria_results} >= {"price", "history"}
    assert asset.fundamentals is not None


def test_failed_ai_call_removes_nothing(db_session: Session) -> None:
    record, _ = _update(
        db_session,
        target=3,
        watchlist=W[:3],
        listings={"W2": ILLIQUID},
        agent=FakeRecommenderAgent(error=RecommendationAgentError("The recommender timed out")),
    )

    assert (record.status, record.error) == (
        UpdateStatus.FAILED.value,
        "The recommender timed out",
    )
    assert record.finished_at is not None
    assert record.removed == []
    assert _kept(db_session) == ["W1", "W2", "W3"]


def test_unreachable_brokerage_fails_the_update(db_session: Session) -> None:
    record, agent = _update(
        db_session,
        target=3,
        watchlist=W[:3],
        broker=FakeBroker(connection_error=ConnectionError("Alpaca is not reachable")),
    )

    assert (record.status, record.error) == (UpdateStatus.FAILED.value, "Alpaca is not reachable")
    assert agent.review_requests == []
    assert _kept(db_session) == ["W1", "W2", "W3"]


def test_stocks_added_before_a_failure_are_recorded(db_session: Session) -> None:
    record, _ = _update(
        db_session,
        target=5,
        watchlist=W[:4],
        removals=["W1"],
        candidates=["N1", "BROKEN"],
        broker=FakeBroker(raise_for={"BROKEN"}),
    )

    assert record.status == UpdateStatus.FAILED.value
    assert _tickers(record.added) == ["N1"]
    assert record.removed == []
    assert _kept(db_session) == ["N1", "W1", "W2", "W3", "W4"]
