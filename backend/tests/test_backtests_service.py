"""Backtest runs: validation, frozen settings, ranking, cancel, delete and ownership."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.backtest_fixtures import (
    KEYS,
    OTHER_PRESET,
    PRESET,
    TODAY,
    add_result,
    add_stock,
    backtest_request,
    create_run,
)

from cadence.accounts.models import LEGACY_OWNER_ID, User
from cadence.assets.models import Asset
from cadence.backtests import service
from cadence.backtests.constants import BacktestBarSize, BacktestSegment, BacktestStatus
from cadence.backtests.documents import BacktestSettings
from cadence.backtests.errors import (
    BacktestNotFoundError,
    BacktestStateError,
    InvalidBacktestError,
)
from cadence.backtests.models import BacktestResult, BacktestRun, BacktestTrade
from cadence.config import settings
from cadence.credentials.errors import MissingKeysError
from cadence.credentials.service import KeySet

DAY = BacktestBarSize.ONE_DAY


@pytest.fixture(autouse=True)
def stocks(db_session: Session) -> None:
    add_stock(db_session, "AAPL")
    add_stock(db_session, "BRK-B")
    add_stock(db_session, "WEAK", eligible=False)


def _run_count(session: Session) -> int:
    return session.execute(select(func.count()).select_from(BacktestRun)).scalar_one()


def test_a_run_is_queued_with_one_combination_per_preset_and_bar_size(db_session: Session) -> None:
    run = create_run(
        db_session,
        preset_keys=[PRESET, OTHER_PRESET],
        bar_sizes=[DAY, BacktestBarSize.ONE_HOUR],
    )
    assert (run.status, run.combinations_done, run.combinations_total) == ("queued", 0, 4)


def test_the_whole_universe_means_the_stocks_eligible_now(db_session: Session) -> None:
    add_stock(db_session, "WATCHED", membership="watchlist")
    run = create_run(db_session, tickers=None)
    add_stock(db_session, "NVDA")
    stored = BacktestSettings.model_validate(run.settings)
    assert [(stock.ticker, stock.symbol) for stock in stored.stocks] == [
        ("AAPL", "AAPL"),
        ("BRK-B", "BRK.B"),
    ]


def test_a_stock_being_removed_is_not_available(db_session: Session) -> None:
    leaving = db_session.scalars(select(Asset).where(Asset.ticker == "BRK-B")).one()
    leaving.removal_requested_at = datetime(2026, 1, 5, tzinfo=UTC)
    db_session.flush()

    run = create_run(db_session, tickers=None)

    stored = BacktestSettings.model_validate(run.settings)
    assert [stock.ticker for stock in stored.stocks] == ["AAPL"]
    with pytest.raises(InvalidBacktestError, match="Not an eligible stock in the universe: BRK-B"):
        create_run(db_session, tickers=["BRK-B"])


def test_the_sizing_rules_in_force_are_stored(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "BOT_MAX_POSITIONS", 3)
    run = create_run(db_session)
    monkeypatch.setattr(settings, "BOT_MAX_POSITIONS", 8)
    assert BacktestSettings.model_validate(run.settings).sizing.max_positions == 3


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"preset_keys": ["nope"]}, "Unknown preset: nope"),
        ({"preset_keys": []}, "at least one preset"),
        ({"bar_sizes": []}, "at least one preset and one bar size"),
        ({"tickers": []}, "at least one stock"),
        ({"tickers": ["AAPL", "XYZ"]}, "Not an eligible stock in the universe: XYZ"),
        ({"tickers": ["WEAK"]}, "Not an eligible stock in the universe: WEAK"),
        ({"end": TODAY}, "must end before today"),
        ({"start": date(2015, 12, 31)}, "cannot start before 2016-01-01"),
        ({"start": date(2025, 11, 3)}, "test period has"),
        ({"test_share": 0.95}, "selection period has"),
        ({"start": date(2025, 12, 31), "end": date(2025, 1, 1)}, "has 0 trading days"),
    ],
)
def test_an_invalid_run_is_rejected_with_its_reason(
    db_session: Session, changes: dict[str, Any], reason: str
) -> None:
    with pytest.raises(InvalidBacktestError, match=reason):
        create_run(db_session, **changes)
    assert _run_count(db_session) == 0


def test_a_run_above_the_work_limit_names_the_limit_and_its_size(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 2025 had 250 trading days.
    monkeypatch.setattr(settings, "BACKTEST_MAX_BAR_EVALUATIONS", 2_000)
    create_run(db_session, bar_sizes=[BacktestBarSize.ONE_HOUR])
    with pytest.raises(InvalidBacktestError, match=r"needs 4,000 .* limit is 2,000"):
        create_run(db_session, tickers=None, bar_sizes=[DAY, BacktestBarSize.ONE_HOUR])


def test_missing_alpaca_keys_create_no_run(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ALPACA_STUB", False)
    with pytest.raises(MissingKeysError):
        service.create_run(
            db_session,
            backtest_request(),
            owner_user_id=LEGACY_OWNER_ID,
            keys=KeySet(owner=LEGACY_OWNER_ID),
            today=TODAY,
        )
    assert _run_count(db_session) == 0


def test_combinations_are_ranked_by_the_selection_period_only(db_session: Session) -> None:
    run = create_run(db_session, preset_keys=[PRESET, OTHER_PRESET])
    run.buy_and_hold = [
        {
            "bar_size": "1Day",
            "segment": "selection",
            "equal_weight": {"total_return": 0.1, "max_drawdown": 0.0, "daily_values": []},
            "market": None,
        }
    ]
    add_result(db_session, run, preset=PRESET, total_return=0.04)
    add_result(
        db_session, run, preset=PRESET, segment=BacktestSegment.TEST, total_return=0.5
    )
    add_result(db_session, run, preset=OTHER_PRESET, total_return=0.2)
    add_result(
        db_session, run, preset=OTHER_PRESET, segment=BacktestSegment.TEST, total_return=-0.1
    )

    first, second = service.combinations(db_session, [run])[run.id]
    assert (first.preset_key, second.preset_key) == (OTHER_PRESET, PRESET)
    assert first.test is not None and first.test.total_return == -0.1
    assert second.selection_excess == pytest.approx(-0.06)
    assert second.test_excess is None


def test_trades_are_paged_and_filtered_by_stock(db_session: Session) -> None:
    run = create_run(db_session)
    result = add_result(db_session, run, tickers=["AAPL", "BRK-B", "AAPL"])
    page, total = service.list_trades(db_session, result.id, ticker="aapl", limit=1, offset=1)
    assert ([trade.ticker for trade in page], total) == (["AAPL"], 2)


def test_a_result_is_summarised_per_stock(db_session: Session) -> None:
    run = create_run(db_session)
    result = add_result(db_session, run, tickers=["AAPL", "BRK-B", "AAPL"])
    result.trades[0].profit = -4.0
    result.trades[2].exit_at = None
    db_session.flush()
    assert service.stock_summaries(db_session, result.id) == [
        service.StockSummary("AAPL", closed_trades=1, winners=0, profit=6.0),
        service.StockSummary("BRK-B", closed_trades=1, winners=1, profit=10.0),
    ]


def test_a_result_is_only_found_through_its_own_run(db_session: Session) -> None:
    result = add_result(db_session, create_run(db_session))
    with pytest.raises(BacktestNotFoundError):
        service.get_result(db_session, create_run(db_session).id, result.id)


@pytest.mark.parametrize("status", [BacktestStatus.QUEUED, BacktestStatus.RUNNING])
def test_a_live_run_can_be_cancelled_but_not_deleted(
    db_session: Session, status: BacktestStatus
) -> None:
    run = create_run(db_session, status=status)
    with pytest.raises(BacktestStateError):
        service.delete_run(db_session, run.id)
    cancelled = service.cancel_run(db_session, run.id)
    assert cancelled.status == "cancelled"
    assert cancelled.finished_at is not None


def test_an_ended_run_cannot_be_cancelled_or_changed(db_session: Session) -> None:
    run = create_run(db_session, status=BacktestStatus.CANCELLED)
    with pytest.raises(BacktestStateError):
        service.cancel_run(db_session, run.id)
    assert not service.update_live_run(db_session, run.id, status=BacktestStatus.SUCCEEDED)
    db_session.refresh(run)
    assert run.status == "cancelled"


def test_deleting_an_ended_run_removes_its_results_and_trades(db_session: Session) -> None:
    run = create_run(db_session, status=BacktestStatus.SUCCEEDED)
    add_result(db_session, run, tickers=["AAPL"])
    service.delete_run(db_session, run.id)
    db_session.expire_all()
    for model in (BacktestRun, BacktestResult, BacktestTrade):
        assert db_session.execute(select(func.count()).select_from(model)).scalar_one() == 0


def test_a_list_holds_only_the_given_owners_runs(db_session: Session) -> None:
    other = User(keycloak_sub="sub-other", username="other")
    db_session.add(other)
    db_session.flush()
    mine, theirs = create_run(db_session), create_run(db_session, owner=other.id)

    runs, total = service.list_runs(db_session, owner_ids={other.id}, limit=10, offset=0)
    assert ([run.id for run in runs], total) == ([theirs.id], 1)
    runs, total = service.list_runs(db_session, owner_ids=None, limit=10, offset=0)
    assert ({run.id for run in runs}, total) == ({mine.id, theirs.id}, 2)


def test_an_unknown_run_is_not_found(db_session: Session) -> None:
    with pytest.raises(BacktestNotFoundError):
        service.get_run(db_session, uuid.uuid4())


def test_runs_left_by_a_restart_are_failed(db_session: Session) -> None:
    live = create_run(db_session, status=BacktestStatus.RUNNING)
    done = create_run(db_session, status=BacktestStatus.SUCCEEDED)
    assert service.fail_orphaned_runs(db_session) == 1
    db_session.expire_all()
    assert (live.status, live.error) == ("failed", "interrupted by a restart")
    assert done.status == "succeeded"


def test_the_default_period_is_the_last_full_year() -> None:
    assert service.default_period(TODAY) == (date(2025, 1, 1), date(2025, 12, 31))


def test_keys_are_not_stored_with_the_run(db_session: Session) -> None:
    assert KEYS.alpaca is not None
    assert KEYS.alpaca.key_id not in str(create_run(db_session).settings)
