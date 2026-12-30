"""What an update of the universe would change."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

import pytest
from tests.universe_fixtures import INDEX_DATE, MIDCAP_SECTORS, SECTORS, FakeIndex

from cadence.assets.category import UniverseKey
from cadence.universe.constants import UNIVERSES
from cadence.universe.index import check_lists
from cadence.universe.plan import (
    PlannedChange,
    SectorPlan,
    TrackedStock,
    UniversePlan,
    plan_update,
    sector_shares,
)

STOCKS_PER_SECTOR = {sector: count for sector, (_, count) in SECTORS.items()}

#: Shares for the target 130, in the order of ``SECTORS``.
SHARES_130 = (21, 20, 20, 15, 12, 9, 8, 7, 6, 6, 6)


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        (55, (5,) * 11),
        (100, (16, 15, 15, 12, 9, 6, 6, 6, 5, 5, 5)),
        (130, SHARES_130),
        (150, (25, 23, 23, 18, 14, 10, 9, 9, 7, 6, 6)),
    ],
)
def test_sector_shares(target: int, expected: tuple[int, ...]) -> None:
    shares = sector_shares(target, STOCKS_PER_SECTOR)

    assert shares == dict(zip(SECTORS, expected, strict=True))


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        (55, (5,) * 11),
        (100, (20, 15, 13, 11, 8, 7, 6, 5, 5, 5, 5)),
        (300, (66, 49, 42, 36, 27, 22, 20, 13, 10, 10, 5)),
    ],
)
def test_midcap_sector_shares(target: int, expected: tuple[int, ...]) -> None:
    stocks_per_sector = {sector: count for sector, (_, count) in MIDCAP_SECTORS.items()}

    shares = sector_shares(target, stocks_per_sector)

    assert shares == dict(zip(MIDCAP_SECTORS, expected, strict=True))


def _stocks(*tickers: str, **options: Any) -> list[TrackedStock]:
    return [TrackedStock(0, ticker, f"{ticker} Corp.", **options) for ticker in tickers]


def _balanced(*, without: Iterable[str] = (), **extra: int) -> list[TrackedStock]:
    """The largest stocks of each sector up to its share, or ``extra`` more of a prefix."""
    tickers = [
        f"{prefix}{number}"
        for (prefix, _), share in zip(SECTORS.values(), SHARES_130, strict=True)
        for number in range(1, share + extra.get(prefix, 0) + 1)
    ]
    return _stocks(*(ticker for ticker in tickers if ticker not in set(without)))


def _plan(
    universe: Sequence[TrackedStock],
    *,
    index: FakeIndex | None = None,
    watchlist: Sequence[TrackedStock] = (),
    being_removed: Sequence[str] = (),
) -> UniversePlan:
    universe_500 = UNIVERSES[UniverseKey.SP500]
    return plan_update(
        check_lists((index or FakeIndex()).load(universe_500), universe_500, today=INDEX_DATE),
        130,
        universe=universe,
        watchlist=watchlist,
        tracked_tickers=[stock.ticker for stock in (*universe, *watchlist)] + list(being_removed),
    )


def _tickers(changes: Iterable[PlannedChange]) -> list[str]:
    return [change.stock.ticker for change in changes]


def _sector(plan: UniversePlan, name: str) -> SectorPlan:
    [sector] = [sector for sector in plan.sectors if sector.sector == name]
    return sector


def _additions(plan: UniversePlan) -> list[str]:
    return [stock.symbol for sector in plan.sectors for stock in sector.expected_additions]


def _planned_stocks(plan: UniversePlan) -> int:
    return sum(sector.planned for sector in plan.sectors)


def test_balanced_universe_does_not_change() -> None:
    plan = _plan(_balanced())

    assert (plan.removals, plan.moves, _additions(plan)) == ((), (), [])
    assert _planned_stocks(plan) == 130


# --- Outside the index --------------------------------------------------------------


def test_stocks_outside_the_index_are_removed_without_a_limit() -> None:
    outside = [f"OUT{number}" for number in range(20)]

    plan = _plan([*_balanced(), *_stocks(*outside)])

    assert _tickers(plan.removals) == outside
    assert {change.reason for change in plan.removals} == {"It is not in the S&P 500."}


@pytest.mark.parametrize("missing_in", ["members", "weights"])
def test_stock_missing_in_one_list_only_stays(missing_in: str) -> None:
    index = FakeIndex()
    del getattr(index, missing_in)["IND1"]

    assert _plan(_balanced(), index=index).removals == ()


def test_different_spelling_is_the_same_stock() -> None:
    index = FakeIndex()
    index.replace("FIN1", "BRK.B")

    plan = _plan([*_balanced(without=["FIN1"]), *_stocks("BRK-B")], index=index)

    assert (plan.removals, _additions(plan)) == ((), [])


def test_pinned_stock_outside_the_index_comes_on_top_of_the_target() -> None:
    plan = _plan([*_balanced(), *_stocks("ASML", is_pinned=True)])

    assert (plan.removals, _additions(plan)) == ((), [])
    assert _planned_stocks(plan) == 130


# --- Watchlist ----------------------------------------------------------------------


def test_watchlist_stock_in_the_index_moves_and_fills_its_sector() -> None:
    plan = _plan(_balanced(without=["TEC20"]), watchlist=_stocks("TEC40", "SMALL"))

    assert _tickers(plan.moves) == ["TEC40"]
    assert plan.moves[0].reason == "It is in the S&P 500."
    assert _additions(plan) == []


def test_watchlist_stock_moves_into_a_full_sector_and_another_one_is_trimmed() -> None:
    plan = _plan(_balanced(), watchlist=_stocks("TEC76"))

    assert _tickers(plan.moves) == ["TEC76"]
    assert _tickers(plan.removals) == ["TEC20"]


def test_stock_already_being_removed_neither_moves_nor_is_added() -> None:
    plan = _plan(_balanced(without=["TEC20"]), being_removed=["TEC20"])

    assert plan.moves == ()
    assert _additions(plan) == ["TEC21"]


# --- Filling ------------------------------------------------------------------------


def test_sector_below_its_share_gets_its_largest_missing_stocks() -> None:
    held = [f"IND{number}" for number in range(2, 14)]  # twelve stocks without the largest
    others = [stock for stock in _balanced() if not stock.ticker.startswith("IND")]

    plan = _plan([*others, *_stocks(*held)])

    assert _additions(plan) == ["IND1", *(f"IND{number}" for number in range(14, 22))]
    assert _sector(plan, "Industrials").addition_reason == (
        "Industrials has fewer stocks than its share of 21."
    )


def test_larger_stock_does_not_replace_a_smaller_one_of_the_index() -> None:
    plan = _plan([*_balanced(without=["ENE1"]), *_stocks("ENE22")])

    assert (plan.removals, _additions(plan)) == ((), [])


def test_second_share_class_of_a_universe_company_is_not_added() -> None:
    index = FakeIndex()
    index.replace("COM1", "GOOG", company_id="alphabet")
    index.replace("COM6", "GOOGL", company_id="alphabet")

    plan = _plan([*_balanced(without=["COM1", "COM6"]), *_stocks("GOOG")], index=index)

    assert _additions(plan) == ["COM7"]


def test_only_one_share_class_of_a_missing_company_is_added() -> None:
    index = FakeIndex()
    index.replace("COM1", "GOOG", company_id="alphabet")
    index.replace("COM2", "GOOGL", company_id="alphabet")

    plan = _plan(_balanced(without=["COM1", "COM2"]), index=index)

    assert _additions(plan) == ["GOOG", "COM7"]


def test_stock_missing_in_one_list_is_not_added() -> None:
    index = FakeIndex()
    del index.weights["ENE1"]

    assert _additions(_plan(_balanced(without=["ENE1"]), index=index)) == ["ENE7"]


def _midcap_plan(index: FakeIndex, *held: str) -> UniversePlan:
    midcap = UNIVERSES[UniverseKey.SP_MIDCAP_400]
    return plan_update(
        check_lists(index.load(midcap), midcap, today=INDEX_DATE),
        130,
        universe=_stocks(*held),
        watchlist=(),
        tracked_tickers=held,
    )


def test_a_share_is_never_larger_than_the_companies_of_the_sector() -> None:
    index = FakeIndex(sectors=MIDCAP_SECTORS)
    index.replace("MCOM4", "NEWS", company_id="news")
    index.replace("MCOM5", "NEWSA", company_id="news")

    plan = _midcap_plan(index)

    sector = _sector(plan, "Communication Services")
    assert (sector.share, sector.planned) == (4, 4)


def test_midcap_reasons_name_the_midcap_index() -> None:
    plan = _midcap_plan(FakeIndex(sectors=MIDCAP_SECTORS), "OUT1")

    assert [change.reason for change in plan.removals] == ["It is not in the S&P MidCap 400."]


# --- Trimming -----------------------------------------------------------------------


def test_trimming_stops_at_five_percent_of_the_target() -> None:
    plan = _plan(_balanced(TEC=7, HEA=7, COM=4))

    assert len(plan.removals) == 7
    assert _planned_stocks(plan) == 141


def test_trimming_stops_at_the_share_and_names_it() -> None:
    plan = _plan(_balanced(TEC=2))

    assert _tickers(plan.removals) == ["TEC22", "TEC21"]
    assert {change.reason for change in plan.removals} == {
        "Information Technology has more stocks than its share of 20."
    }


def test_stocks_nobody_must_sell_are_trimmed_first() -> None:
    universe = [
        *_balanced(),
        *_stocks("ENE7", sellers=0),
    ]
    held = [
        TrackedStock(0, stock.ticker, stock.name, sellers=1) if stock.ticker == "ENE7" else stock
        for stock in universe
    ]

    assert _tickers(_plan(held).removals) == ["ENE6"]


def test_stocks_to_sell_are_trimmed_when_no_others_are_left() -> None:
    universe = [
        TrackedStock(0, stock.ticker, stock.name, sellers=1) for stock in _balanced(ENE=1)
    ]

    assert _tickers(_plan(universe).removals) == ["ENE7"]


def test_pinned_stock_is_not_trimmed() -> None:
    universe = [*_balanced(), *_stocks("ENE7", is_pinned=True)]

    assert _tickers(_plan(universe).removals) == ["ENE6"]


def test_first_update_of_the_worked_example() -> None:
    """131 stocks: 2 outside the index, 18 too many in full sectors, 20 places open."""
    universe = [
        *(
            stock
            for stock in _balanced(TEC=6, HEA=6, COM=6)
            if stock.ticker not in {f"IND{number}" for number in range(2, 22)}
        ),
        *_stocks("OUT1", "OUT2", "OUT3"),
    ]

    plan = _plan(universe, watchlist=_stocks("IND30", "IND31", "IND32"))

    assert (len(universe), len(plan.removals), len(plan.moves)) == (131, 3 + 7, 3)
    assert len(_additions(plan)) == 17
    assert _planned_stocks(plan) == 141
