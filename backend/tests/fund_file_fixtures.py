"""The files and the page behind the index lists, as the web would answer."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from datetime import date

import httpx
import pytest
from tests.universe_fixtures import SMALLCAP_SECTORS

FILE_DATE = date(2026, 12, 31)


def fund_file(*rows: list[str | float]) -> bytes:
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


@dataclass
class FundWeb:
    """604 stocks, of which the growth fund holds the first 400 and the value fund the last 300."""

    growth: dict[str, str]
    value: dict[str, str]
    weights: dict[str, float]
    page: dict[str, str]
    dates: dict[str, date] = field(
        default_factory=lambda: dict.fromkeys(("SPSM", "SLYG", "SLYV"), FILE_DATE)
    )
    others: dict[str, list[list[str | float]]] = field(default_factory=dict)
    broken: str | None = None

    def get(self, url: str, **_: object) -> httpx.Response:
        request = httpx.Request("GET", url)
        if "wikipedia" in url:
            if self.broken == "Wikipedia":
                return httpx.Response(503, request=request)
            return httpx.Response(200, text=self._members_page(), request=request)
        fund = url.removesuffix(".xlsx").rsplit("-", 1)[1].upper()
        if fund == self.broken:
            return httpx.Response(503, request=request)
        return httpx.Response(200, content=self._file(fund), request=request)

    def _members_page(self) -> str:
        rows = "".join(
            f"<tr><td>{symbol}</td><td>{symbol} Corp.</td><td>{sector}</td></tr>"
            for symbol, sector in self.page.items()
        )
        header = "<tr><th>Symbol</th><th>Security</th><th>GICS Sector</th></tr>"
        return f'<table id="constituents">{header}{rows}</table>'

    def _file(self, fund: str) -> bytes:
        numbers = {"SLYG": self.growth, "SLYV": self.value}.get(
            fund, {symbol: f"{symbol:0<9}" for symbol in self.weights}
        )
        rows: list[list[str | float]] = [
            [f"{symbol} CORP", symbol, number, "-", self.weights.get(symbol, 0.1)]
            for symbol, number in numbers.items()
        ]
        return fund_file(
            ["Holdings:", f"As of {self.dates[fund]:%d-%b-%Y}"],
            ["Name", "Ticker", "Identifier", "SEDOL", "Weight"],
            *rows,
            *self.others.get(fund, []),
        )

    def forget_sectors(self, count: int) -> list[str]:
        """Remove the first ``count`` stocks from Wikipedia's page."""
        forgotten = list(self.page)[:count]
        for symbol in forgotten:
            del self.page[symbol]
        return forgotten


@pytest.fixture
def fund_web(monkeypatch: pytest.MonkeyPatch) -> FundWeb:
    sectors: dict[str, str] = {}
    numbers: dict[str, str] = {}
    for sector, (prefix, count) in SMALLCAP_SECTORS.items():
        for number in range(count):
            # Tickers consist of letters only.
            symbol = f"{prefix}{chr(65 + number // 26)}{chr(65 + number % 26)}"
            sectors[symbol] = sector
            numbers[symbol] = f"{len(numbers):06}109"
    symbols = list(numbers.items())
    result = FundWeb(
        growth=dict(symbols[:400]),
        value=dict(symbols[304:]),
        weights=dict.fromkeys(numbers, 0.2),
        page=sectors,
    )
    monkeypatch.setattr(httpx, "get", result.get)
    return result
