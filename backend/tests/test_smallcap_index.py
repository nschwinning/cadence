"""The S&P SmallCap 600 lists: members from two funds, weights from a third, sectors elsewhere."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

import pytest
from tests.fund_file_fixtures import (
    FILE_DATE,
    FundWeb,
    fund_web,  # noqa: F401  (fixture)
)
from tests.watchlist_fixtures import ListedStocks, Listing

from cadence.assets.category import UniverseKey
from cadence.assets.errors import MarketDataUnavailableError
from cadence.assets.market_data import AssetInfo
from cadence.assets.sector import Sector
from cadence.universe.constants import INDEX_SECTOR_OF, INDEX_SECTORS, UNIVERSES
from cadence.universe.index import (
    BaselineIndex,
    IndexUnavailableError,
    WebIndexSource,
    check_lists,
)

SMALLCAP = UNIVERSES[UniverseKey.SP_SMALLCAP_600]


@dataclass
class _Provider(ListedStocks):
    """Notes every question, and can be out of order."""

    is_down: bool = False
    asked: list[str] = field(default_factory=list)

    def fetch_info(self, ticker: str) -> AssetInfo:
        self.asked.append(ticker)
        if self.is_down:
            raise MarketDataUnavailableError("down")
        return super().fetch_info(ticker)


@dataclass
class _Lists:
    web: FundWeb
    provider: _Provider = field(default_factory=_Provider)

    def provider_knows(self, **sectors: str | None) -> None:
        self.provider.listings = {
            ticker: Listing(sector_key=sector) for ticker, sector in sectors.items()
        }

    def load(self) -> BaselineIndex:
        lists = WebIndexSource(self.provider).load(SMALLCAP)
        return check_lists(lists, SMALLCAP, today=FILE_DATE)


@pytest.fixture
def lists(fund_web: FundWeb) -> _Lists:  # noqa: F811
    return _Lists(fund_web)


def test_stock_in_both_halves_counts_once_and_has_its_weight_from_the_third_fund(
    lists: _Lists,
) -> None:
    both = next(symbol for symbol in lists.web.growth if symbol in lists.web.value)
    lists.web.weights[both] = 0.7

    index = lists.load()

    assert (len(index.stocks), len(index.keys)) == (604, 604)
    stock = next(stock for stock in index.stocks.values() if stock.symbol == both)
    assert (stock.weight, stock.sector) == (0.7, lists.web.page[both])
    assert lists.provider.asked == []


def test_two_share_classes_of_a_company_have_the_same_company(lists: _Lists) -> None:
    lists.web.growth |= {"UAA": "904311107", "UA": "904311206"}
    lists.web.weights |= {"UAA": 0.1, "UA": 0.1}
    lists.web.page |= {"UAA": "Consumer Discretionary", "UA": "Consumer Discretionary"}

    stocks = lists.load().stocks.values()

    companies = [stock.company_id for stock in stocks if stock.symbol in ("UA", "UAA")]
    assert companies == ["904311", "904311"]
    assert sum(stock.company_id == "904311" for stock in stocks) == 2


def test_cash_futures_and_rights_are_no_difference(lists: _Lists) -> None:
    lists.web.others["SPSM"] = [
        ["US DOLLAR", "-", "999USDZ92", "-", 0.03],
        *([f"RIGHT {number}", f"22009{number}D", "68218J202", "-", 0.0] for number in range(20)),
        ["E-MINI RUSS 2000  MAR27", "RTYH7", "ADI390486", "-", -0.0001],
    ]

    assert len(lists.load().keys) == 604


@pytest.mark.parametrize("fund", ["SPSM", "SLYG", "SLYV"])
def test_missing_or_old_fund_file_is_named(lists: _Lists, fund: str) -> None:
    lists.web.dates[fund] = FILE_DATE - timedelta(days=20)
    with pytest.raises(IndexUnavailableError, match=rf"^The {fund} fund list is of 2026-12-11"):
        lists.load()

    lists.web.broken = fund
    with pytest.raises(IndexUnavailableError, match=rf"^The {fund} fund list could not be loaded"):
        lists.load()


def test_missing_half_is_refused_with_the_names_of_both_funds(lists: _Lists) -> None:
    lists.web.value.clear()

    with pytest.raises(IndexUnavailableError, match="The SLYG and SLYV fund list has 400 stocks"):
        lists.load()


def test_lists_that_differ_in_more_than_ten_stocks_are_refused(lists: _Lists) -> None:
    for symbol in list(lists.web.weights)[:11]:
        del lists.web.weights[symbol]

    with pytest.raises(IndexUnavailableError, match="differ in 11 stocks"):
        lists.load()


# --- Sectors ------------------------------------------------------------------------


def test_sector_comes_from_the_page_and_otherwise_from_the_provider(lists: _Lists) -> None:
    lists.web.page["OLD"] = "Energy"
    [missing] = lists.web.forget_sectors(1)
    known = next(iter(lists.web.page))
    lists.provider_knows(**{missing: "healthcare", known: "energy"})

    index = lists.load()

    sectors = {stock.symbol: stock.sector for stock in index.stocks.values()}
    assert sectors[missing] == "Health Care"
    assert sectors[known] == lists.web.page[known] != "Energy"
    assert "OLD" not in sectors and "OLD" not in index.keys
    assert lists.provider.asked == [missing]


def test_provider_is_asked_with_its_own_spelling_of_a_share_class(lists: _Lists) -> None:
    lists.web.growth["MOG.A"] = "615394202"
    lists.web.weights["MOG.A"] = 0.1
    lists.provider_knows(**{"MOG-A": "industrials"})

    stocks = lists.load().stocks.values()

    assert [stock.sector for stock in stocks if stock.symbol == "MOG.A"] == ["Industrials"]


@pytest.mark.parametrize("answer", ["unknown stock", "shipping", None])
def test_stock_without_a_known_sector_stays_in_the_index_but_cannot_be_chosen(
    lists: _Lists, answer: str | None
) -> None:
    [missing] = lists.web.forget_sectors(1)
    if answer != "unknown stock":
        lists.provider_knows(**{missing: answer})

    index = lists.load()

    assert (len(index.stocks), len(index.keys)) == (603, 604)
    assert missing not in {stock.symbol for stock in index.stocks.values()}


@pytest.mark.parametrize(("stocks", "is_accepted"), [(100, True), (101, False)])
def test_largest_number_of_stocks_the_page_may_lack(
    lists: _Lists, stocks: int, is_accepted: bool
) -> None:
    missing = lists.web.forget_sectors(stocks)
    lists.provider_knows(**dict.fromkeys(missing, "financial-services"))

    if is_accepted:
        assert len(lists.load().stocks) == 604
        return
    with pytest.raises(IndexUnavailableError, match="Wikipedia list lacks 101 stocks of the S&P"):
        lists.load()
    assert lists.provider.asked == []


@pytest.mark.parametrize(("stocks", "is_accepted"), [(10, True), (11, False)])
def test_largest_number_of_stocks_without_any_sector(
    lists: _Lists, stocks: int, is_accepted: bool
) -> None:
    lists.web.forget_sectors(stocks)

    if is_accepted:
        assert len(lists.load().stocks) == 594
        return
    with pytest.raises(IndexUnavailableError, match="sectors of 11 stocks of the S&P SmallCap 600"):
        lists.load()


def test_silent_provider_is_a_readable_failure(lists: _Lists) -> None:
    lists.web.forget_sectors(26)
    lists.provider.is_down = True

    with pytest.raises(IndexUnavailableError, match="sectors of 26 stocks"):
        lists.load()


def test_unreadable_page_is_a_failure(lists: _Lists) -> None:
    lists.web.broken = "Wikipedia"

    with pytest.raises(IndexUnavailableError, match="The Wikipedia list could not be loaded"):
        lists.load()


def test_every_provider_sector_has_its_own_index_sector() -> None:
    assert INDEX_SECTOR_OF.keys() == set(Sector)
    assert sorted(INDEX_SECTOR_OF.values()) == sorted(INDEX_SECTORS)
