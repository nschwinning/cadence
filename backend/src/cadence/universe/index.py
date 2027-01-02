"""The members of an index, read from two separately published lists that check each other.

One list names the members with their sector and company, the index fund's file their weight.
The members come from Wikipedia or from the files of other funds, which contain no sectors.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections.abc import Collection, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from typing import Protocol, runtime_checkable
from xml.etree import ElementTree

import httpx

from cadence.assets.errors import MarketDataUnavailableError, UnknownTickerError
from cadence.assets.market_data import MarketDataProvider
from cadence.assets.sector import classify_sector
from cadence.broker.symbols import symbol_key
from cadence.universe.constants import (
    INDEX_SECTOR_OF,
    INDEX_SECTORS,
    MAX_LIST_AGE,
    MAX_LIST_DIFFERENCE,
    MAX_STOCKS_WITHOUT_PAGE_SECTOR,
    MAX_STOCKS_WITHOUT_SECTOR,
    MemberFunds,
    Universe,
)

logger = logging.getLogger(__name__)

_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Cadence)"}
_TIMEOUT_SECONDS = 30
_FUND_FILE = (
    "https://www.ssga.com/library-content/products/fund-data/etfs/us/"
    "holdings-daily-us-en-{fund}.xlsx"
)
_WIKIPEDIA = "Wikipedia"
_MEMBERS_TABLE_ID = "constituents"
_SHARE_CLASS = re.compile(r"\s*\((?:Class|Series) \w+\)$")
#: Letters with an optional share class; futures, cash and leftover rights look different.
_STOCK_TICKER = re.compile(r"[A-Z]+(?:[.-][A-Z]+)?")
#: The first characters of a security number (CUSIP) identify the company.
_COMPANY_NUMBER_LENGTH = 6
_XLSX = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class IndexUnavailableError(Exception):
    """An index list could not be loaded or is not believable; the message is for users."""


@dataclass(frozen=True)
class Member:
    """A stock in the list of members; ``sector`` is ``None`` when no source knows it."""

    symbol: str
    name: str
    sector: str | None
    company_id: str


@dataclass(frozen=True)
class FundHoldings:
    """The fund's stocks, their weight in percent by symbol, and the date of the file."""

    as_of: date
    stocks: list[Member]
    weights: dict[str, float]


@dataclass(frozen=True)
class IndexLists:
    """Both lists as loaded, before any check, with the names messages use for them.

    ``dates`` has the date of every file by the file's name; Wikipedia has none.
    """

    members_name: str
    members: list[Member]
    weights_name: str
    weights: dict[str, float]
    dates: dict[str, date]


@runtime_checkable
class IndexSource(Protocol):
    """Loads both lists of a universe's index."""

    def load(self, universe: Universe) -> IndexLists:
        """Return both lists, or raise :class:`IndexUnavailableError`."""
        ...


@dataclass(frozen=True)
class IndexStock:
    """A stock of the index; ``weight`` is ``None`` when the fund's file lacks it."""

    symbol: str
    name: str
    sector: str
    company_id: str
    weight: float | None


@dataclass(frozen=True)
class BaselineIndex:
    """The checked index: its stocks by symbol key, and the keys found in either list.

    A stock without a known sector has only a key, so that it is neither added nor removed.
    """

    name: str
    stocks: dict[str, IndexStock]
    keys: frozenset[str]


def check_lists(lists: IndexLists, universe: Universe, *, today: date) -> BaselineIndex:
    """Combine both lists, or raise :class:`IndexUnavailableError` when they look wrong."""
    members = {symbol_key(member.symbol): member for member in lists.members}
    weights = {symbol_key(symbol): weight for symbol, weight in lists.weights.items()}
    _check_size(lists.members_name, members, universe)
    _check_size(lists.weights_name, weights, universe)
    for name, as_of in lists.dates.items():
        if today - as_of > MAX_LIST_AGE:
            raise IndexUnavailableError(
                f"The {name} list is of {as_of:%Y-%m-%d} and therefore too old."
            )
    difference = len(members.keys() ^ weights.keys())
    if difference > MAX_LIST_DIFFERENCE:
        raise IndexUnavailableError(
            f"The two index lists differ in {difference} stocks; "
            f"at most {MAX_LIST_DIFFERENCE} are expected."
        )
    return BaselineIndex(
        name=universe.index,
        stocks={
            key: IndexStock(
                symbol=member.symbol,
                name=member.name,
                sector=member.sector,
                company_id=member.company_id,
                weight=weights.get(key),
            )
            for key, member in members.items()
            if member.sector is not None
        },
        keys=frozenset(members.keys() | weights.keys()),
    )


def _check_size(name: str, stocks: Collection[str], universe: Universe) -> None:
    if not universe.min_index_stocks <= len(stocks) <= universe.max_index_stocks:
        raise IndexUnavailableError(
            f"The {name} list has {len(stocks)} stocks; "
            f"between {universe.min_index_stocks} and {universe.max_index_stocks} are expected."
        )


class WebIndexSource:
    """Reads both lists from the web; the market data provider knows sectors they lack."""

    def __init__(self, market_data: MarketDataProvider) -> None:
        self._market_data = market_data

    def load(self, universe: Universe) -> IndexLists:
        source = universe.members
        if isinstance(source, MemberFunds):
            return self._load_from_funds(universe, source)
        members = _load_members(source.url)
        weights_name = _fund_name(universe.fund)
        holdings = _load_holdings(universe.fund)
        return IndexLists(
            members_name=_WIKIPEDIA,
            members=members,
            weights_name=weights_name,
            weights=holdings.weights,
            dates={weights_name: holdings.as_of},
        )

    def _load_from_funds(self, universe: Universe, source: MemberFunds) -> IndexLists:
        holdings = {fund: _load_holdings(fund) for fund in (*source.funds, universe.fund)}
        members = {
            symbol_key(stock.symbol): stock
            for fund in source.funds
            for stock in holdings[fund].stocks
        }
        return IndexLists(
            members_name=_fund_name(" and ".join(source.funds)),
            members=self._with_sectors(members, source.sectors_url, universe),
            weights_name=_fund_name(universe.fund),
            weights=holdings[universe.fund].weights,
            dates={_fund_name(fund): file.as_of for fund, file in holdings.items()},
        )

    def _with_sectors(
        self, members: dict[str, Member], sectors_url: str, universe: Universe
    ) -> list[Member]:
        sectors = {
            symbol_key(member.symbol): member.sector for member in _load_members(sectors_url)
        }
        missing = members.keys() - sectors.keys()
        if len(missing) > MAX_STOCKS_WITHOUT_PAGE_SECTOR:
            raise IndexUnavailableError(
                f"The {_WIKIPEDIA} list lacks {len(missing)} stocks of the {universe.index}; "
                f"at most {MAX_STOCKS_WITHOUT_PAGE_SECTOR} are expected."
            )
        sectors |= {key: self._provider_sector(members[key].symbol) for key in missing}
        unknown = sorted(member.symbol for key, member in members.items() if not sectors[key])
        if len(unknown) > MAX_STOCKS_WITHOUT_SECTOR:
            raise IndexUnavailableError(
                f"The sectors of {len(unknown)} stocks of the {universe.index} are unknown; "
                f"at most {MAX_STOCKS_WITHOUT_SECTOR} are expected."
            )
        if unknown:
            logger.warning("%s: no sector is known for %s", universe.index, ", ".join(unknown))
        return [replace(member, sector=sectors[key]) for key, member in members.items()]

    def _provider_sector(self, symbol: str) -> str | None:
        try:
            # The market data provider writes share classes with a dash.
            info = self._market_data.fetch_info(symbol.replace(".", "-"))
        except (MarketDataUnavailableError, UnknownTickerError) as exc:
            logger.warning("loading the sector of %s failed: %s", symbol, exc)
            return None
        sector = classify_sector(info.sector_key)
        return INDEX_SECTOR_OF[sector] if sector is not None else None


def _fund_name(fund: str) -> str:
    return f"{fund} fund"


def _load_members(url: str) -> list[Member]:
    return parse_members(_download(_WIKIPEDIA, url).decode("utf-8", "replace"))


def _load_holdings(fund: str) -> FundHoldings:
    name = _fund_name(fund)
    return parse_holdings(_download(name, _FUND_FILE.format(fund=fund.lower())), name)


def _download(name: str, url: str) -> bytes:
    try:
        response = httpx.get(
            url, headers=_HEADERS, timeout=_TIMEOUT_SECONDS, follow_redirects=True
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("loading the %s list failed: %s", name, exc)
        raise IndexUnavailableError(f"The {name} list could not be loaded.") from exc
    return response.content


def parse_members(html: str) -> list[Member]:
    """Read the stocks from Wikipedia's page.

    Without a column for the company number, the name without its share class identifies
    the company.
    """
    parser = _TableParser(_MEMBERS_TABLE_ID)
    parser.feed(html)
    parser.close()
    if not parser.rows:
        raise _unexpected_format(_WIKIPEDIA)
    header, *rows = parser.rows
    try:
        symbol_column, name_column, sector_column = (
            header.index(name) for name in ("Symbol", "Security", "GICS Sector")
        )
        company_column = header.index("CIK") if "CIK" in header else None
        members = [
            Member(
                symbol=row[symbol_column],
                name=row[name_column],
                sector=row[sector_column],
                company_id=(
                    _SHARE_CLASS.sub("", row[name_column])
                    if company_column is None
                    else row[company_column]
                ),
            )
            for row in rows
        ]
    except (ValueError, IndexError) as exc:
        raise _unexpected_format(_WIKIPEDIA) from exc
    if any(member.sector not in INDEX_SECTORS or not member.symbol for member in members):
        raise _unexpected_format(_WIKIPEDIA)
    return members


class _TableParser(HTMLParser):
    """Collects the cell texts of the table with the given id, without footnote marks."""

    def __init__(self, table_id: str) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._table_id = table_id
        self._in_table = False
        self._in_cell = False
        self._ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table" and dict(attrs).get("id") == self._table_id:
            self._in_table = True
        elif not self._in_table:
            return
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th") and self.rows:
            self.rows[-1].append("")
            self._in_cell = True
        elif tag in ("sup", "style"):
            self._ignored_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if not self._in_table:
            return
        if tag == "table":
            self._in_table = False
        elif tag in ("td", "th"):
            self._in_cell = False
        elif tag in ("sup", "style"):
            self._ignored_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_table and self._in_cell and not self._ignored_depth:
            self.rows[-1][-1] += data

    def close(self) -> None:
        super().close()
        self.rows = [[" ".join(cell.split()) for cell in row] for row in self.rows if row]


def parse_holdings(content: bytes, name: str) -> FundHoldings:
    """Read the stocks from the Excel file of the fund called ``name``."""
    try:
        rows = list(_sheet_rows(content))
        as_of = next(
            datetime.strptime(match[1], "%d-%b-%Y").replace(tzinfo=UTC).date()
            for row in rows
            for cell in row.values()
            if (match := re.search(r"As of (\d{1,2}-[A-Za-z]{3}-\d{4})", cell))
        )
        header_index = next(
            index
            for index, row in enumerate(rows)
            if {"Name", "Ticker", "Identifier", "Weight"} <= set(row.values())
        )
    except (
        KeyError,
        IndexError,
        ValueError,
        StopIteration,
        zipfile.BadZipFile,
        ElementTree.ParseError,
    ) as exc:
        raise _unexpected_format(name) from exc
    columns = {title: column for column, title in rows[header_index].items()}
    stocks: list[Member] = []
    weights: dict[str, float] = {}
    for row in rows[header_index + 1 :]:
        ticker = row.get(columns["Ticker"], "")
        weight = _as_float(row.get(columns["Weight"], ""))
        # The notes below the stocks have no weight.
        if weight is None or not _STOCK_TICKER.fullmatch(ticker):
            continue
        number = row.get(columns["Identifier"], "")
        stocks.append(
            Member(
                symbol=ticker,
                name=row.get(columns["Name"], ""),
                sector=None,
                company_id=number[:_COMPANY_NUMBER_LENGTH],
            )
        )
        weights[ticker] = weight
    return FundHoldings(as_of=as_of, stocks=stocks, weights=weights)


def _sheet_rows(content: bytes) -> Iterator[dict[str, str]]:
    """The first sheet's rows as text by column letter."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            strings = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = [_text(item) for item in strings.iter(f"{_XLSX}si")]
        sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    for row in sheet.iter(f"{_XLSX}row"):
        yield {
            cell.get("r", "").rstrip("0123456789"): _cell_text(cell, shared)
            for cell in row.iter(f"{_XLSX}c")
        }


def _cell_text(cell: ElementTree.Element, shared: list[str]) -> str:
    if cell.get("t") == "inlineStr":
        return _text(cell)
    value = cell.findtext(f"{_XLSX}v") or ""
    return shared[int(value)] if cell.get("t") == "s" and value else value.strip()


def _text(element: ElementTree.Element) -> str:
    return "".join(part.text or "" for part in element.iter(f"{_XLSX}t")).strip()


def _as_float(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _unexpected_format(name: str) -> IndexUnavailableError:
    return IndexUnavailableError(f"The {name} list has an unexpected format.")
