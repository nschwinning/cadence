"""Historical bars: Alpaca requests, the stub, storage, reuse and the split check."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime
from typing import Any

import pytest
import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.backtests.bars import (
    AlpacaHistoricalBars,
    BarStore,
    StubHistoricalBars,
    missing_ranges,
)
from cadence.backtests.calendar import trading_days
from cadence.backtests.constants import BacktestBarSize
from cadence.backtests.models import HistoricalBarRange
from cadence.strategy_bots.constants import MarketDataFeed
from cadence.strategy_bots.strategy import Bar

DAY = BacktestBarSize.ONE_DAY
IEX = MarketDataFeed.IEX


class _Response:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> dict[str, Any]:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class _FakeHttp:
    def __init__(self, *responses: _Response) -> None:
        self._responses = list(responses)
        self.params: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> _Response:
        self.params.append(kwargs["params"])
        return self._responses.pop(0)


class _Clock:
    """A clock that only moves when someone sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _raw(timestamp: str, close: float = 10.0) -> dict[str, Any]:
    return {"t": timestamp, "o": 10.0, "h": 11.0, "l": 9.0, "c": close, "v": 100}


def _loader(http: _FakeHttp, clock: _Clock) -> AlpacaHistoricalBars:
    return AlpacaHistoricalBars(
        api_key="key", secret_key="secret", session=http, sleep=clock.sleep, clock=clock
    )


def _fetch(loader: AlpacaHistoricalBars) -> list[tuple[str, Bar]]:
    return list(
        loader.fetch(
            ["AAPL", "MSFT"], BacktestBarSize.FIVE_MIN, IEX, date(2025, 1, 2), date(2025, 1, 3)
        )
    )


# Alpaca loader -------------------------------------------------------------------------
def test_loader_requests_split_adjusted_bars_of_the_feed_for_whole_new_york_days() -> None:
    http = _FakeHttp(_Response({"bars": {}, "next_page_token": None}))

    _fetch(_loader(http, _Clock()))

    params = http.params[0]
    assert params["symbols"] == "AAPL,MSFT"
    assert params["timeframe"] == "5Min"
    assert params["feed"] == "iex"
    assert params["adjustment"] == "split"
    assert params["start"] == "2025-01-02T00:00:00-05:00"
    assert params["end"] == "2025-01-03T23:59:59-05:00"


def test_loader_follows_page_tokens_and_waits_a_second_between_requests() -> None:
    http = _FakeHttp(
        _Response({"bars": {"AAPL": [_raw("2025-01-02T14:30:00Z")]}, "next_page_token": "next"}),
        _Response({"bars": {"MSFT": [_raw("2025-01-02T14:30:00Z")]}, "next_page_token": None}),
    )
    clock = _Clock()

    bars = _fetch(_loader(http, clock))

    assert [symbol for symbol, _ in bars] == ["AAPL", "MSFT"]
    assert bars[0][1].timestamp == datetime(2025, 1, 2, 14, 30, tzinfo=UTC)
    assert "page_token" not in http.params[0]
    assert http.params[1]["page_token"] == "next"
    assert clock.sleeps == [1.0]


def test_loader_waits_and_repeats_the_request_after_429() -> None:
    http = _FakeHttp(
        _Response({}, status_code=429),
        _Response({"bars": {"AAPL": [_raw("2025-01-02T14:30:00Z")]}, "next_page_token": None}),
    )
    clock = _Clock()

    bars = _fetch(_loader(http, clock))

    assert len(bars) == 1
    assert http.params[0] == http.params[1]
    assert 60.0 in clock.sleeps


def test_loader_gives_up_after_repeated_429() -> None:
    http = _FakeHttp(*[_Response({}, status_code=429) for _ in range(5)])

    with pytest.raises(requests.HTTPError):
        _fetch(_loader(http, _Clock()))


# Stub ----------------------------------------------------------------------------------
@pytest.mark.parametrize(("bar_size", "count"), [("5Min", 78), ("1Hour", 7), ("1Day", 1)])
def test_stub_returns_the_same_full_day_whatever_the_requested_period(
    bar_size: str, count: int
) -> None:
    size = BacktestBarSize(bar_size)
    stub = StubHistoricalBars()

    one_day = list(stub.fetch(["AAPL"], size, IEX, date(2025, 1, 3), date(2025, 1, 3)))
    longer = list(stub.fetch(["AAPL"], size, IEX, date(2025, 1, 2), date(2025, 1, 3)))

    assert len(one_day) == count
    assert longer[-count:] == one_day


# Calendar ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("year", "count"), [(2018, 251), (2021, 252), (2022, 251), (2023, 250), (2024, 252), (2025, 250)]
)
def test_trading_days_match_the_exchange_year(year: int, count: int) -> None:
    assert len(trading_days(date(year, 1, 1), date(year, 12, 31))) == count


# Store ---------------------------------------------------------------------------------
class _RecordedBars:
    """Daily bars from a price per symbol, remembering what was requested."""

    def __init__(self, closes: dict[str, float], *, closed_days: frozenset[date] = frozenset()):
        self.closes = closes
        self.closed_days = closed_days
        self.requests: list[tuple[tuple[str, ...], MarketDataFeed, date, date]] = []

    def fetch(
        self,
        symbols: Sequence[str],
        bar_size: BacktestBarSize,
        feed: MarketDataFeed,
        start: date,
        end: date,
    ) -> Iterator[tuple[str, Bar]]:
        self.requests.append((tuple(symbols), feed, start, end))
        for symbol in symbols:
            for day in trading_days(start, end):
                if day in self.closed_days or symbol not in self.closes:
                    continue
                close = self.closes[symbol]
                at = datetime(day.year, day.month, day.day, 5, tzinfo=UTC)
                yield symbol, Bar(at, close, close, close, close, 1.0)


def _store(db_session: Session, feed: MarketDataFeed = IEX) -> BarStore:
    return BarStore(db_session, DAY, feed)


def _downloads(source: _RecordedBars) -> list[tuple[date, date]]:
    """Requested periods, without the one-day split checks."""
    return [(start, end) for _, _, start, end in source.requests if start != end]


def test_second_run_over_the_same_period_downloads_nothing(db_session: Session) -> None:
    source = _RecordedBars({"AAPL": 10.0})
    store = _store(db_session)
    period = (date(2025, 2, 3), date(2025, 2, 14))
    store.ensure(source, ["AAPL"], *period)
    source.requests.clear()

    store.ensure(source, ["AAPL"], *period)

    assert _downloads(source) == []
    assert len(list(store.read({"AAPL": "AAPL"}, *period))) == 10


def test_only_missing_days_are_downloaded_and_ranges_are_joined(db_session: Session) -> None:
    source = _RecordedBars({"AAPL": 10.0})
    store = _store(db_session)
    store.ensure(source, ["AAPL"], date(2025, 2, 10), date(2025, 2, 14))
    source.requests.clear()

    store.ensure(source, ["AAPL"], date(2025, 2, 3), date(2025, 2, 21))

    assert _downloads(source) == [
        (date(2025, 2, 3), date(2025, 2, 9)),
        (date(2025, 2, 15), date(2025, 2, 21)),
    ]
    ranges = db_session.execute(select(HistoricalBarRange)).scalars().all()
    assert [(row.start_date, row.end_date) for row in ranges] == [
        (date(2025, 2, 3), date(2025, 2, 21))
    ]


def test_feeds_are_stored_separately(db_session: Session) -> None:
    period = (date(2025, 2, 3), date(2025, 2, 7))
    _store(db_session).ensure(_RecordedBars({"AAPL": 10.0}), ["AAPL"], *period)
    sip = _store(db_session, MarketDataFeed.SIP)

    sip.ensure(_RecordedBars({"AAPL": 20.0}), ["AAPL"], *period)

    assert {bar.close for _, bar in sip.read({"AAPL": "AAPL"}, *period)} == {20.0}
    assert {bar.close for _, bar in _store(db_session).read({"AAPL": "AAPL"}, *period)} == {10.0}


def test_a_day_without_trades_is_not_requested_again(db_session: Session) -> None:
    source = _RecordedBars({"AAPL": 10.0}, closed_days=frozenset({date(2025, 2, 5)}))
    store = _store(db_session)
    period = (date(2025, 2, 3), date(2025, 2, 7))
    store.ensure(source, ["AAPL", "NEW"], *period)
    source.requests.clear()

    store.ensure(source, ["AAPL", "NEW"], *period)

    assert _downloads(source) == []
    assert store.coverage(["AAPL", "NEW"], *period) == {
        "AAPL": (date(2025, 2, 3), date(2025, 2, 7), 4, 4)
    }


def test_a_split_replaces_all_stored_bars_of_that_stock_only(db_session: Session) -> None:
    store = _store(db_session)
    first, second = (date(2025, 2, 3), date(2025, 2, 7)), (date(2025, 2, 3), date(2025, 2, 14))
    store.ensure(_RecordedBars({"AAPL": 400.0, "MSFT": 50.0}), ["AAPL", "MSFT"], *first)
    after_split = _RecordedBars({"AAPL": 100.0, "MSFT": 50.0})

    store.ensure(after_split, ["AAPL", "MSFT"], *second)

    bars = list(store.read({"AAPL": "AAPL", "MSFT": "MSFT"}, *second))
    assert {bar.close for ticker, bar in bars if ticker == "AAPL"} == {100.0}
    downloads = {(symbols, start) for symbols, _, start, end in after_split.requests if start != end}
    assert downloads == {(("AAPL",), date(2025, 2, 3)), (("MSFT",), date(2025, 2, 8))}


def test_reading_across_months_is_ordered_by_time_then_ticker(db_session: Session) -> None:
    store = _store(db_session)
    period = (date(2025, 1, 30), date(2025, 2, 4))
    store.ensure(_RecordedBars({"BRK.B": 5.0, "AAPL": 10.0}), ["BRK.B", "AAPL"], *period)

    read = [
        (bar.timestamp.date(), ticker)
        for ticker, bar in store.read({"BRK.B": "BRK-B", "AAPL": "AAPL"}, *period)
    ]

    days = trading_days(*period)
    assert read == [(day, ticker) for day in days for ticker in ("AAPL", "BRK-B")]


def test_missing_ranges_without_any_request_is_the_whole_period() -> None:
    period = (date(2025, 1, 1), date(2025, 1, 31))

    assert missing_ranges([], *period) == [period]
