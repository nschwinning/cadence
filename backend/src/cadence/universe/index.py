"""The members of an index, read from two independent lists that check each other.

Wikipedia knows the sector and the company of each stock, the index fund's file its weight.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from typing import Protocol, runtime_checkable
from xml.etree import ElementTree

import httpx

from cadence.broker.symbols import symbol_key
from cadence.universe.constants import (
    INDEX_SECTORS,
    MAX_LIST_AGE,
    MAX_LIST_DIFFERENCE,
    Universe,
)

logger = logging.getLogger(__name__)

_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Cadence)"}
_TIMEOUT_SECONDS = 30
_MEMBERS_TABLE_ID = "constituents"
_SHARE_CLASS = re.compile(r"\s*\((?:Class|Series) \w+\)$")
_XLSX = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class IndexUnavailableError(Exception):
    """An index list could not be loaded or is not believable; the message is for users."""


@dataclass(frozen=True)
class Member:
    """A stock in Wikipedia's list."""

    symbol: str
    name: str
    sector: str
    company_id: str


@dataclass(frozen=True)
class FundWeights:
    """The fund's stocks with their weight in percent, and the date of the file."""

    as_of: date
    weights: dict[str, float]


@dataclass(frozen=True)
class IndexLists:
    """Both lists as loaded, before any check."""

    members: list[Member]
    fund: FundWeights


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
    """The checked index: its stocks by symbol key, and the keys found in either list."""

    name: str
    stocks: dict[str, IndexStock]
    keys: frozenset[str]


def check_lists(lists: IndexLists, universe: Universe, *, today: date) -> BaselineIndex:
    """Combine both lists, or raise :class:`IndexUnavailableError` when they look wrong."""
    members = {symbol_key(member.symbol): member for member in lists.members}
    weights = {symbol_key(symbol): weight for symbol, weight in lists.fund.weights.items()}
    fund = _fund_name(universe)
    _check_size("Wikipedia", members, universe)
    _check_size(fund, weights, universe)
    if today - lists.fund.as_of > MAX_LIST_AGE:
        raise IndexUnavailableError(
            f"The {fund} list is of {lists.fund.as_of:%Y-%m-%d} and therefore too old."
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
        },
        keys=frozenset(members.keys() | weights.keys()),
    )


def _check_size(name: str, stocks: Collection[str], universe: Universe) -> None:
    if not universe.min_index_stocks <= len(stocks) <= universe.max_index_stocks:
        raise IndexUnavailableError(
            f"The {name} list has {len(stocks)} stocks; "
            f"between {universe.min_index_stocks} and {universe.max_index_stocks} are expected."
        )


def _fund_name(universe: Universe) -> str:
    return f"{universe.fund} fund"


class WebIndexSource:
    """Reads both lists from the web."""

    def load(self, universe: Universe) -> IndexLists:
        fund = _fund_name(universe)
        page = _download("Wikipedia", universe.members_url).decode("utf-8", "replace")
        return IndexLists(
            members=parse_members(page),
            fund=parse_fund_weights(_download(fund, universe.weights_url), fund),
        )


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
        raise _unexpected_format("Wikipedia")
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
        raise _unexpected_format("Wikipedia") from exc
    if any(member.sector not in INDEX_SECTORS or not member.symbol for member in members):
        raise _unexpected_format("Wikipedia")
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


def parse_fund_weights(content: bytes, name: str) -> FundWeights:
    """Read the stocks and their weights from the Excel file of the fund called ``name``."""
    try:
        rows = list(_sheet_rows(content))
        as_of = next(
            datetime.strptime(match[1], "%d-%b-%Y").replace(tzinfo=UTC).date()
            for row in rows
            for cell in row.values()
            if (match := re.search(r"As of (\d{1,2}-[A-Za-z]{3}-\d{4})", cell))
        )
        header_index = next(
            index for index, row in enumerate(rows) if {"Ticker", "Weight"} <= set(row.values())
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
    weights: dict[str, float] = {}
    for row in rows[header_index + 1 :]:
        ticker = row.get(columns["Ticker"], "")
        weight = _as_float(row.get(columns["Weight"], ""))
        # The fund's cash has "-" as ticker; the notes below the stocks have no weight.
        if ticker.strip("- ") and weight is not None:
            weights[ticker] = weight
    return FundWeights(as_of=as_of, weights=weights)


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
