"""Reading the two index lists, and when they are not believed."""

from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta

import httpx
import pytest
from tests.universe_fixtures import INDEX_DATE, MIDCAP_SECTORS, FakeIndex

from cadence.assets.category import UniverseKey
from cadence.universe.constants import UNIVERSES, Universe
from cadence.universe.index import (
    FundWeights,
    IndexUnavailableError,
    Member,
    WebIndexSource,
    check_lists,
    parse_fund_weights,
    parse_members,
)

SP500 = UNIVERSES[UniverseKey.SP500]
MIDCAP = UNIVERSES[UniverseKey.SP_MIDCAP_400]

MEMBERS_PAGE = """
<html><head><style>table { color: red }</style></head><body>
<table class="infobox"><tr><th>Symbol</th></tr><tr><td>NOT A STOCK</td></tr></table>
<table class="wikitable sortable" id="constituents"><tbody>
<tr><th><a href="/wiki/Ticker_symbol">Symbol</a></th><th>Security</th>
<th><a href="/wiki/GICS">GICS</a> Sector<sup id="cite_ref-4"><a>[4]</a></sup></th>
<th>GICS Sub-Industry</th><th>Headquarters Location</th><th>Date added</th>
<th><a href="/wiki/CIK">CIK</a></th><th>Founded</th></tr>
<tr><td><a rel="nofollow" href="https://example.com">BF.B</a></td>
<td><a href="/wiki/Brown-Forman">Brown&#8211;Forman</a></td><td>Consumer Staples</td>
<td>Distillers &amp; Vintners</td><td>Louisville, Kentucky</td><td>1982-10-31</td>
<td>0000014693</td><td>1870</td></tr>
<tr><td>GOOG
</td><td>Alphabet Inc. (Class C)</td><td>Communication Services</td><td>Media</td>
<td>Mountain View</td><td>2006-04-03</td><td>0001652044</td><td>1998</td></tr>
</tbody></table>
<table><tr><td>OLD</td></tr></table></body></html>
"""


def test_members_are_read_with_company_and_sector() -> None:
    assert parse_members(MEMBERS_PAGE) == [
        Member("BF.B", "Brown–Forman", "Consumer Staples", "0000014693"),
        Member("GOOG", "Alphabet Inc. (Class C)", "Communication Services", "0001652044"),
    ]


@pytest.mark.parametrize(
    "page",
    [
        "<html>Please log in</html>",
        MEMBERS_PAGE.replace(">Security<", ">Company<"),
        MEMBERS_PAGE.replace("<td>Consumer Staples</td>", "<td>Drinks</td>"),
        MEMBERS_PAGE.replace("<td>1998</td>", "").replace("<td>0001652044</td>", ""),
    ],
)
def test_changed_members_page_is_refused(page: str) -> None:
    with pytest.raises(IndexUnavailableError, match="Wikipedia list has an unexpected format"):
        parse_members(page)


def _fund_file(*rows: list[str | float]) -> bytes:
    """An Excel file like the fund's: texts are shared strings, numbers are stored directly."""
    strings: list[str] = []
    lines = []
    for number, row in enumerate(rows, start=1):
        cells = []
        for column, value in zip("ABCDEFGH", row, strict=False):
            if isinstance(value, str):
                strings.append(value)
                cells.append(f'<c r="{column}{number}" t="s"><v>{len(strings) - 1}</v></c>')
            else:
                cells.append(f'<c r="{column}{number}" t="n"><v>{value}</v></c>')
        lines.append(f'<row r="{number}">{"".join(cells)}</row>')
    namespace = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr(
            "xl/sharedStrings.xml",
            f"<sst {namespace}>{''.join(f'<si><t>{text}</t></si>' for text in strings)}</sst>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            f"<worksheet {namespace}><sheetData>{''.join(lines)}</sheetData></worksheet>",
        )
    return content.getvalue()


FUND_HEADER: list[list[str | float]] = [
    ["Fund Name:", "State Street SPDR S&amp;P 500 ETF Trust"],
    ["Ticker Symbol:", "SPY"],
    ["Holdings:", "As of 24-Dec-2026"],
    [],
    ["Name", "Ticker", "Identifier", "SEDOL", "Weight", "Sector", "Shares Held"],
]


def test_without_a_company_number_the_name_without_its_share_class_is_the_company() -> None:
    page = """
    <table id="constituents">
    <tr><th>Symbol</th><th>Security</th><th>GICS Sector</th></tr>
    <tr><td>AAA</td><td>Example Media (Class A)</td><td>Communication Services</td></tr>
    <tr><td>AAB</td><td>Example Media (Series B)</td><td>Communication Services</td></tr>
    <tr><td>ACI</td><td>Albertsons</td><td>Consumer Staples</td></tr>
    </table>
    """

    assert [member.company_id for member in parse_members(page)] == [
        "Example Media",
        "Example Media",
        "Albertsons",
    ]


def test_fund_weights_are_read_without_cash_and_notes() -> None:
    content = _fund_file(
        *FUND_HEADER,
        ["NVIDIA CORP", "NVDA", "67066G104", "2379504", 7.81, "-", 300000.0],
        ["BROWN FORMAN CORP CLASS B", "BF.B", "115637209", "2146838", 0.012, "-", 4000.0],
        ["US DOLLAR", "-", "CASH_USD", "-", 0.05, "-", 100.0],
        [],
        ["Past performance is not a reliable indicator of future performance."],
    )

    assert parse_fund_weights(content, "SPY fund") == FundWeights(
        as_of=date(2026, 12, 24), weights={"NVDA": 7.81, "BF.B": 0.012}
    )


@pytest.mark.parametrize(
    "content",
    [
        b"<html>Not found</html>",
        _fund_file(["Name", "Ticker", "Weight"], ["NVIDIA CORP", "NVDA", 7.81]),
        _fund_file(*FUND_HEADER[:4], ["Name", "Symbol", "Percent"]),
    ],
    ids=["not a file", "no date", "other columns"],
)
def test_changed_fund_file_is_refused(content: bytes) -> None:
    with pytest.raises(IndexUnavailableError, match="SPY fund list has an unexpected format"):
        parse_fund_weights(content, "SPY fund")


def test_unreachable_source_is_reported_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **options: object) -> httpx.Response:
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(httpx, "get", refuse)

    with pytest.raises(IndexUnavailableError, match="The Wikipedia list could not be loaded"):
        WebIndexSource().load(SP500)


# --- When the lists are not believed ------------------------------------------------


@pytest.mark.parametrize(("stocks", "is_accepted"), [(479, False), (480, True)])
def test_smallest_believable_list(stocks: int, is_accepted: bool) -> None:
    index = FakeIndex()
    for symbol in list(index.members)[stocks:]:
        index.drop(symbol)

    _assert_checked(index, is_accepted, "Wikipedia list has 479 stocks")


@pytest.mark.parametrize(("stocks", "is_accepted"), [(520, True), (521, False)])
def test_largest_believable_list(stocks: int, is_accepted: bool) -> None:
    index = FakeIndex()
    for number in range(stocks - len(index.members)):
        index.replace("ENE22", f"NEW{number}")
        index.put("ENE22", "Energy", 0.1, "company-ENE22")

    _assert_checked(index, is_accepted, "Wikipedia list has 521 stocks")


@pytest.mark.parametrize(("days", "is_accepted"), [(14, True), (15, False)])
def test_oldest_believable_fund_file(days: int, is_accepted: bool) -> None:
    index = FakeIndex(as_of=INDEX_DATE - timedelta(days=days))

    _assert_checked(index, is_accepted, "of 2026-02-15 and therefore too old")


@pytest.mark.parametrize(("stocks", "is_accepted"), [(10, True), (11, False)])
def test_largest_believable_difference(stocks: int, is_accepted: bool) -> None:
    index = FakeIndex()
    for symbol in list(index.weights)[:stocks]:
        del index.weights[symbol]

    _assert_checked(index, is_accepted, "differ in 11 stocks")


def test_incomplete_fund_file_is_refused() -> None:
    index = FakeIndex()
    index.weights = dict(list(index.weights.items())[:300])

    _assert_checked(index, False, "SPY fund list has 300 stocks")


def _assert_checked(
    index: FakeIndex, is_accepted: bool, message: str, universe: Universe = SP500
) -> None:
    if is_accepted:
        assert check_lists(index.load(universe), universe, today=INDEX_DATE).stocks
        return
    with pytest.raises(IndexUnavailableError, match=message):
        check_lists(index.load(universe), universe, today=INDEX_DATE)


def test_different_spelling_is_no_difference() -> None:
    index = FakeIndex()
    index.replace("FIN1", "BRK.B")
    index.weights["BRK-B"] = index.weights.pop("BRK.B")

    checked = check_lists(index.load(SP500), SP500, today=INDEX_DATE)

    assert len(checked.keys) == 503
    assert all(stock.weight is not None for stock in checked.stocks.values())


@pytest.mark.parametrize(
    ("stocks", "is_accepted"), [(379, False), (380, True), (420, True), (421, False)]
)
def test_believable_sizes_of_the_midcap_lists(stocks: int, is_accepted: bool) -> None:
    index = FakeIndex(sectors=MIDCAP_SECTORS)
    for symbol in list(index.members)[stocks:]:
        index.drop(symbol)
    for number in range(stocks - len(index.members)):
        index.put(f"NEW{number}", "Energy", 0.1, f"company-NEW{number}")

    _assert_checked(index, is_accepted, f"Wikipedia list has {stocks} stocks", MIDCAP)


def test_list_of_the_wrong_index_is_refused() -> None:
    _assert_checked(
        FakeIndex(),
        False,
        "Wikipedia list has 503 stocks; between 380 and 420 are expected",
        MIDCAP,
    )


def test_midcap_messages_name_its_fund() -> None:
    index = FakeIndex(sectors=MIDCAP_SECTORS, as_of=INDEX_DATE - timedelta(days=15))

    _assert_checked(index, False, "The MDY fund list is of 2026-02-15", MIDCAP)
