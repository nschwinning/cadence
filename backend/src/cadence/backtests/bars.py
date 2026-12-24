"""Historical bars: download from Alpaca, storage per trading day, and reading them back.

Bars are split-adjusted and kept per symbol, bar size and feed, so a later run downloads
only what is missing. Before stored bars are reused, one stored close per symbol is
compared with a fresh request: a split since the download changes the whole series, which
is then downloaded again.
"""

from __future__ import annotations

import hashlib
import logging
import math
import random
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as day_time
from itertools import batched, groupby
from typing import Any, Protocol, cast

import requests
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from cadence.backtests.calendar import (
    MARKET_OPEN,
    MARKET_TIMEZONE,
    market_time,
    trading_days,
)
from cadence.backtests.constants import BARS_PER_DAY, BacktestBarSize
from cadence.backtests.models import HistoricalBarDay, HistoricalBarRange
from cadence.broker.alpaca import DATA_BASE_URL
from cadence.strategy_bots.constants import MarketDataFeed
from cadence.strategy_bots.strategy import Bar

logger = logging.getLogger(__name__)

#: One request per second leaves the live bots most of Alpaca's 200 per minute.
_SECONDS_BETWEEN_REQUESTS = 1.0
_PAGE_LIMIT = 10_000
_MAX_RATE_LIMIT_WAITS = 5
_RATE_LIMIT_WAIT_SECONDS = 60.0
_SYMBOLS_PER_REQUEST = 10
_DAYS_PER_INSERT = 500
_SPLIT_TOLERANCE = 0.005

DateRange = tuple[date, date]


class HistoricalBars(Protocol):
    """Source of past split-adjusted bars."""

    def fetch(
        self,
        symbols: Sequence[str],
        bar_size: BacktestBarSize,
        feed: MarketDataFeed,
        start: date,
        end: date,
    ) -> Iterator[tuple[str, Bar]]:
        """Yield ``(symbol, bar)`` for the days ``start`` to ``end``, both included.

        A symbol's bars come together, oldest first.
        """
        ...


class _HttpSession(Protocol):
    def request(self, method: str, url: str, **kwargs: Any) -> Any: ...


class AlpacaHistoricalBars:
    """Alpaca's multi-symbol bar endpoint, throttled and paged."""

    def __init__(
        self,
        *,
        api_key: str,
        secret_key: str,
        session: _HttpSession | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._headers = {"APCA-API-KEY-ID": api_key, "APCA-API-SECRET-KEY": secret_key}
        self._session: _HttpSession = session or cast("_HttpSession", requests)
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None

    def fetch(
        self,
        symbols: Sequence[str],
        bar_size: BacktestBarSize,
        feed: MarketDataFeed,
        start: date,
        end: date,
    ) -> Iterator[tuple[str, Bar]]:
        params: dict[str, Any] = {
            "symbols": ",".join(symbols),
            "timeframe": bar_size.value,
            "start": market_time(start, day_time.min).isoformat(),
            "end": market_time(end, day_time(23, 59, 59)).isoformat(),
            "feed": feed.value,
            "adjustment": "split",
            "limit": _PAGE_LIMIT,
        }
        while True:
            payload = self._get(params)
            for symbol, raw_bars in (payload.get("bars") or {}).items():
                for raw in raw_bars:
                    yield symbol, _parse_bar(raw)
            token = payload.get("next_page_token")
            if not token:
                return
            params = {**params, "page_token": token}

    def _get(self, params: dict[str, Any]) -> dict[str, Any]:
        for _ in range(_MAX_RATE_LIMIT_WAITS):
            self._throttle()
            response = self._session.request(
                "GET",
                f"{DATA_BASE_URL}/v2/stocks/bars",
                headers=self._headers,
                params=params,
                timeout=60,
            )
            if response.status_code != 429:
                break
            logger.warning("Alpaca rate limit reached, waiting before the next bar request")
            self._sleep(_RATE_LIMIT_WAIT_SECONDS)
        response.raise_for_status()
        return cast("dict[str, Any]", response.json())

    def _throttle(self) -> None:
        if self._last_request_at is not None:
            wait = self._last_request_at + _SECONDS_BETWEEN_REQUESTS - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()


def _parse_bar(raw: dict[str, Any]) -> Bar:
    return Bar(
        timestamp=datetime.fromisoformat(raw["t"]).astimezone(UTC),
        open=float(raw["o"]),
        high=float(raw["h"]),
        low=float(raw["l"]),
        close=float(raw["c"]),
        volume=float(raw["v"]),
    )


_STUB_BASE_DAY = date(2022, 1, 1)


class StubHistoricalBars:
    """Repeatable random price series without network access, for DEV and tests.

    A day's bars depend only on symbol, bar size and date, so any two requests agree.
    """

    def fetch(
        self,
        symbols: Sequence[str],
        bar_size: BacktestBarSize,
        feed: MarketDataFeed,
        start: date,
        end: date,
    ) -> Iterator[tuple[str, Bar]]:
        for symbol in symbols:
            for day in trading_days(start, end):
                for bar in self._day(symbol, bar_size, day):
                    yield symbol, bar

    def _day(self, symbol: str, bar_size: BacktestBarSize, day: date) -> Iterator[Bar]:
        count = BARS_PER_DAY[bar_size]
        first = {
            BacktestBarSize.FIVE_MIN: MARKET_OPEN,
            BacktestBarSize.ONE_HOUR: day_time(9, 0),
            BacktestBarSize.ONE_DAY: day_time(0, 0),
        }[bar_size]
        step = timedelta(minutes=5) if bar_size is BacktestBarSize.FIVE_MIN else timedelta(hours=1)
        noise = _seeded(symbol, bar_size.value, day.isoformat())
        opening, closing = self._level(symbol, day), self._level(symbol, day + timedelta(days=1))
        price = opening
        for index in range(count):
            target = opening + (closing - opening) * (index + 1) / count
            close = target * (1 + noise.gauss(0, 0.002))
            high = max(price, close) * (1 + abs(noise.gauss(0, 0.001)))
            low = min(price, close) * (1 - abs(noise.gauss(0, 0.001)))
            timestamp = market_time(day, first) + step * index
            yield Bar(timestamp.astimezone(UTC), price, high, low, close, 1_000.0)
            price = close

    @staticmethod
    def _level(symbol: str, day: date) -> float:
        """A smooth yearly and monthly swing around a steady trend per symbol."""
        seed = _seeded(symbol)
        base, phase = seed.uniform(40, 400), seed.uniform(0, 2 * math.pi)
        position = day.toordinal()
        base *= math.exp(seed.uniform(-0.2, 0.4) * (day - _STUB_BASE_DAY).days / 365)
        swing = 0.2 * math.sin(2 * math.pi * position / 365 + phase)
        ripple = 0.05 * math.sin(2 * math.pi * position / 23 + phase)
        return base * (1 + swing + ripple)


def _seeded(*parts: str) -> random.Random:
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return random.Random(int.from_bytes(digest[:8]))


# Storage -------------------------------------------------------------------------------
@dataclass(frozen=True)
class BarStore:
    """The stored bars of one bar size and feed."""

    session: Session
    bar_size: BacktestBarSize
    feed: MarketDataFeed

    def ensure(
        self,
        source: HistoricalBars,
        symbols: Sequence[str],
        start: date,
        end: date,
        *,
        on_progress: Callable[[int, int], None] = lambda done, total: None,
    ) -> None:
        """Make sure every day of ``symbols`` in the period has been requested and stored.

        Commits after each request group, so an interrupted download is not repeated.
        """
        for symbol in self._changed_by_split(source, symbols):
            logger.info("%s: split adjustment changed, downloading its bars again", symbol)
            self._forget(symbol)
        self.session.commit()

        by_gap: defaultdict[DateRange, list[str]] = defaultdict(list)
        for symbol in symbols:
            for gap in missing_ranges(self._requested(symbol), start, end):
                by_gap[gap].append(symbol)
        requests_needed = [
            (gap, group)
            for gap, gap_symbols in by_gap.items()
            for group in batched(gap_symbols, _SYMBOLS_PER_REQUEST)
        ]
        for done, (gap, group) in enumerate(requests_needed):
            on_progress(done, len(requests_needed))
            self._save(source.fetch(group, self.bar_size, self.feed, *gap))
            for symbol in group:
                self._mark_requested(symbol, gap)
            self.session.commit()

    def read(
        self, tickers: dict[str, str], start: date, end: date
    ) -> Iterator[tuple[str, Bar]]:
        """Yield ``(ticker, bar)`` in the order the bars end, loading one month at a time.

        ``tickers`` maps each stored symbol to the ticker to report it under.
        """
        for month_start, month_end in _months(start, end):
            rows = self.session.execute(
                self._select(HistoricalBarDay).where(
                    HistoricalBarDay.symbol.in_(tickers),
                    HistoricalBarDay.trading_day.between(month_start, month_end),
                )
            ).scalars()
            bars = [(tickers[row.symbol], bar) for row in rows for bar in _bars_of(row)]
            self.session.expunge_all()
            bars.sort(key=lambda item: (item[1].timestamp, item[0]))
            yield from bars

    def coverage(
        self, symbols: Sequence[str], start: date, end: date
    ) -> dict[str, tuple[date, date, int, int]]:
        """First day, last day, days and bars stored per symbol within the period."""
        rows = self.session.execute(
            select(
                HistoricalBarDay.symbol,
                func.min(HistoricalBarDay.trading_day),
                func.max(HistoricalBarDay.trading_day),
                func.count(),
                func.sum(func.cardinality(HistoricalBarDay.times)),
            )
            .where(
                HistoricalBarDay.bar_size == self.bar_size,
                HistoricalBarDay.feed == self.feed,
                HistoricalBarDay.symbol.in_(symbols),
                HistoricalBarDay.trading_day.between(start, end),
            )
            .group_by(HistoricalBarDay.symbol)
        )
        return {symbol: (first, last, days, int(bars)) for symbol, first, last, days, bars in rows}

    def _select[T: (HistoricalBarDay, HistoricalBarRange)](self, model: type[T]) -> Any:
        return select(model).where(model.bar_size == self.bar_size, model.feed == self.feed)

    def _requested(self, symbol: str) -> list[DateRange]:
        rows = self.session.execute(
            self._select(HistoricalBarRange).where(HistoricalBarRange.symbol == symbol)
        ).scalars()
        return [(row.start_date, row.end_date) for row in rows]

    def _forget(self, symbol: str) -> None:
        for model in (HistoricalBarDay, HistoricalBarRange):
            self.session.execute(
                delete(model).where(
                    model.symbol == symbol,
                    model.bar_size == self.bar_size,
                    model.feed == self.feed,
                )
            )

    def _mark_requested(self, symbol: str, gap: DateRange) -> None:
        merged = merge_ranges([*self._requested(symbol), gap])
        self.session.execute(
            delete(HistoricalBarRange).where(
                HistoricalBarRange.symbol == symbol,
                HistoricalBarRange.bar_size == self.bar_size,
                HistoricalBarRange.feed == self.feed,
            )
        )
        self.session.execute(
            insert(HistoricalBarRange),
            [
                {
                    "symbol": symbol,
                    "bar_size": self.bar_size,
                    "feed": self.feed,
                    "start_date": start,
                    "end_date": end,
                }
                for start, end in merged
            ],
        )

    def _save(self, bars: Iterable[tuple[str, Bar]]) -> None:
        days = (
            self._row(symbol, day, [bar for _, bar in group])
            for (symbol, day), group in groupby(
                bars, key=lambda item: (item[0], _trading_day(item[1]))
            )
        )
        for rows in batched(days, _DAYS_PER_INSERT):
            statement = insert(HistoricalBarDay)
            self.session.execute(
                statement.on_conflict_do_update(
                    index_elements=["symbol", "bar_size", "feed", "trading_day"],
                    set_={
                        name: statement.excluded[name]
                        for name in ("times", "opens", "highs", "lows", "closes", "volumes")
                    },
                ),
                list(rows),
            )

    def _row(self, symbol: str, day: date, bars: list[Bar]) -> dict[str, Any]:
        return {
            "symbol": symbol,
            "bar_size": self.bar_size,
            "feed": self.feed,
            "trading_day": day,
            "times": [int(bar.timestamp.timestamp()) for bar in bars],
            "opens": [bar.open for bar in bars],
            "highs": [bar.high for bar in bars],
            "lows": [bar.low for bar in bars],
            "closes": [bar.close for bar in bars],
            "volumes": [bar.volume for bar in bars],
        }

    def _changed_by_split(self, source: HistoricalBars, symbols: Sequence[str]) -> list[str]:
        """Symbols whose oldest stored close no longer matches a fresh request."""
        oldest = (
            self._select(HistoricalBarDay)
            .where(HistoricalBarDay.symbol.in_(symbols))
            .distinct(HistoricalBarDay.symbol)
            .order_by(HistoricalBarDay.symbol, HistoricalBarDay.trading_day)
        )
        stored = {row.symbol: row for row in self.session.execute(oldest).scalars()}
        by_day: defaultdict[date, list[str]] = defaultdict(list)
        for symbol, row in stored.items():
            by_day[row.trading_day].append(symbol)

        changed = []
        for day, day_symbols in by_day.items():
            fresh = {
                (symbol, int(bar.timestamp.timestamp())): bar.close
                for symbol, bar in source.fetch(day_symbols, self.bar_size, self.feed, day, day)
            }
            for symbol in day_symbols:
                old_close = stored[symbol].closes[0]
                new_close = fresh.get((symbol, stored[symbol].times[0]))
                if new_close is None:
                    logger.warning("%s: no fresh bar to check its split adjustment", symbol)
                elif abs(new_close / old_close - 1) > _SPLIT_TOLERANCE:
                    changed.append(symbol)
        return changed


def merge_ranges(ranges: Iterable[DateRange]) -> list[DateRange]:
    """Join overlapping and adjacent date ranges."""
    merged: list[DateRange] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1] + timedelta(days=1):
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def missing_ranges(requested: Iterable[DateRange], start: date, end: date) -> list[DateRange]:
    """The parts of ``start`` to ``end`` that no requested range covers."""
    gaps: list[DateRange] = []
    cursor = start
    for known_start, known_end in merge_ranges(requested):
        if known_end < cursor:
            continue
        if known_start > end:
            break
        if known_start > cursor:
            gaps.append((cursor, known_start - timedelta(days=1)))
        cursor = known_end + timedelta(days=1)
    if cursor <= end:
        gaps.append((cursor, end))
    return gaps


def _trading_day(bar: Bar) -> date:
    return bar.timestamp.astimezone(MARKET_TIMEZONE).date()


def _months(start: date, end: date) -> Iterator[DateRange]:
    cursor = start
    while cursor <= end:
        next_month = (cursor.replace(day=1) + timedelta(days=32)).replace(day=1)
        yield cursor, min(next_month - timedelta(days=1), end)
        cursor = next_month


def _bars_of(row: HistoricalBarDay) -> Iterator[Bar]:
    for timestamp, open_, high, low, close, volume in zip(
        row.times, row.opens, row.highs, row.lows, row.closes, row.volumes, strict=True
    ):
        yield Bar(datetime.fromtimestamp(timestamp, UTC), open_, high, low, close, volume)
