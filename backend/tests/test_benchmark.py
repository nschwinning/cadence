"""Tests for the benchmark catalog, price ingestion, and comparison math."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.fakes import FakeMarketDataProvider

from cadence.assets.market_data import HistoryBar
from cadence.paper_trading.benchmark import (
    BenchmarkSeries,
    Contribution,
    benchmark_return_fraction,
    ingest_benchmark_prices,
    load_benchmark_series,
    rebased_benchmark_value,
)
from cadence.paper_trading.constants import (
    BENCHMARK_DISPLAY_NAMES,
    BENCHMARK_SYMBOLS,
    Benchmark,
    benchmark_symbol,
)
from cadence.paper_trading.models import BenchmarkPrice

# --------------------------------------------------------------------------- #
# 1.1 Catalog
# --------------------------------------------------------------------------- #


def test_every_benchmark_has_name_and_symbol() -> None:
    for member in Benchmark:
        assert BENCHMARK_DISPLAY_NAMES[member]
        assert BENCHMARK_SYMBOLS[member]
    # The catalog maps exactly the enum members, nothing extra or missing.
    assert set(BENCHMARK_DISPLAY_NAMES) == set(Benchmark)
    assert set(BENCHMARK_SYMBOLS) == set(Benchmark)


def test_sp500_maps_to_gspc() -> None:
    assert benchmark_symbol(Benchmark.SP500) == "^GSPC"


def test_catalog_has_the_index_of_every_universe_among_the_ten_benchmarks() -> None:
    assert set(BENCHMARK_DISPLAY_NAMES.values()) == {
        "S&P 500",
        "Dow Jones Industrial Average",
        "NYSE Composite",
        "Nasdaq Composite",
        "Nasdaq-100",
        "Russell 2000",
        "S&P 100",
        "S&P MidCap 400",
        "S&P SmallCap 600",
        "Wilshire 5000",
    }
    assert benchmark_symbol(Benchmark.SP_MIDCAP_400) == "^MID"
    assert benchmark_symbol(Benchmark.SP_SMALLCAP_600) == "^SP600"


# --------------------------------------------------------------------------- #
# 4.1 BenchmarkSeries.close_on_or_before
# --------------------------------------------------------------------------- #


def _series() -> BenchmarkSeries:
    return BenchmarkSeries(
        dates=[date(2026, 1, 3), date(2026, 1, 6)],
        closes=[100.0, 106.0],
    )


def test_close_on_or_before_exact_date() -> None:
    assert _series().close_on_or_before(date(2026, 1, 6)) == 106.0


def test_close_on_or_before_prior_trading_day() -> None:
    # Jan 5 is not stored -> resolves to the last close on or before it (Jan 3).
    assert _series().close_on_or_before(date(2026, 1, 5)) == 100.0


def test_close_on_or_before_pre_series_is_none() -> None:
    assert _series().close_on_or_before(date(2026, 1, 1)) is None
    assert BenchmarkSeries(dates=[], closes=[]).empty is True


# --------------------------------------------------------------------------- #
# 4.2 rebased_benchmark_value
# --------------------------------------------------------------------------- #


def test_rebased_value_first_snapshot_equals_allocated() -> None:
    series = _series()
    start = date(2026, 1, 3)
    baseline = [Contribution(effective_date=start, amount=100_000.0)]
    # Valued at the start date the buy-and-hold equals the allocated capital.
    assert rebased_benchmark_value(
        series, contributions=baseline, as_of=start
    ) == 100_000.0
    # +6% by Jan 6.
    assert rebased_benchmark_value(
        series, contributions=baseline, as_of=date(2026, 1, 6)
    ) == 106_000.0


def test_rebased_value_null_when_no_prices() -> None:
    empty = BenchmarkSeries(dates=[], closes=[])
    assert (
        rebased_benchmark_value(
            empty,
            contributions=[Contribution(effective_date=date(2026, 1, 3), amount=100_000.0)],
            as_of=date(2026, 1, 6),
        )
        is None
    )


def test_rebased_value_later_contribution_steps_line_up() -> None:
    # A second contribution buys units at its effective date's close, so the dollar
    # line steps up on and after that date but not before it.
    series = _series()  # Jan 3 -> 100.0, Jan 6 -> 106.0
    start = date(2026, 1, 3)
    contributions = [
        Contribution(effective_date=start, amount=100_000.0),
        Contribution(effective_date=date(2026, 1, 6), amount=50_000.0),
    ]
    # On the start date only the baseline is in effect (the later contribution is
    # ignored), so the value equals the baseline alone.
    assert rebased_benchmark_value(
        series, contributions=contributions, as_of=start
    ) == 100_000.0
    # By Jan 6 the baseline has grown +6% and the fresh 50k is added at Jan 6's close.
    assert rebased_benchmark_value(
        series, contributions=contributions, as_of=date(2026, 1, 6)
    ) == pytest.approx(106_000.0 + 50_000.0)


def test_benchmark_return_fraction_matches_price_move() -> None:
    series = _series()
    assert benchmark_return_fraction(
        series, start_date=date(2026, 1, 3), as_of=date(2026, 1, 6)
    ) == pytest.approx(0.06)
    # No close on or before the start -> null.
    assert (
        benchmark_return_fraction(
            series, start_date=date(2026, 1, 1), as_of=date(2026, 1, 6)
        )
        is None
    )


# --------------------------------------------------------------------------- #
# 3.1 Ingestion (idempotent, one failure does not abort the batch)
# --------------------------------------------------------------------------- #


def _bars() -> list[HistoryBar]:
    return [
        HistoryBar(date=date(2026, 1, 3), close=100.0, volume=1_000.0),
        HistoryBar(date=date(2026, 1, 6), close=106.0, volume=1_000.0),
    ]


def _row_count(db_session: Session) -> int:
    return db_session.execute(
        select(func.count()).select_from(BenchmarkPrice)
    ).scalar_one()


def test_ingest_upserts_all_benchmarks(db_session: Session) -> None:
    provider = FakeMarketDataProvider(history=_bars())
    counts = ingest_benchmark_prices(db_session, provider)
    # Every catalog benchmark got its two bars stored.
    assert set(counts) == {b.value for b in Benchmark}
    assert all(c == 2 for c in counts.values())
    assert _row_count(db_session) == 2 * len(Benchmark)


def test_ingest_is_idempotent_on_rerun(db_session: Session) -> None:
    provider = FakeMarketDataProvider(history=_bars())
    ingest_benchmark_prices(db_session, provider)
    ingest_benchmark_prices(db_session, provider)
    # A re-run updates the same (benchmark, date) rows rather than duplicating.
    assert _row_count(db_session) == 2 * len(Benchmark)
    series = load_benchmark_series(db_session, Benchmark.SP500.value)
    assert series.dates == [date(2026, 1, 3), date(2026, 1, 6)]
    assert series.closes == [100.0, 106.0]


def test_ingest_chunks_history_exceeding_param_limit(db_session: Session) -> None:
    # A full-history fetch (SP500 period="max" ≈ 24.8k bars) binds >65,535
    # params if inserted in one statement; ingestion must chunk. Feed one
    # benchmark a history spanning multiple chunks and assert every bar lands.
    big = [
        HistoryBar(date=date(2000, 1, 1) + timedelta(days=i), close=100.0 + i, volume=1.0)
        for i in range(12_345)
    ]
    sp500 = benchmark_symbol(Benchmark.SP500)
    provider = FakeMarketDataProvider(history=[], history_by_ticker={sp500: big})
    counts = ingest_benchmark_prices(db_session, provider)

    assert counts[Benchmark.SP500.value] == 12_345
    series = load_benchmark_series(db_session, Benchmark.SP500.value)
    assert len(series.dates) == 12_345
    assert series.dates[0] == date(2000, 1, 1)
    assert series.closes[-1] == 100.0 + 12_344


def test_ingest_one_failing_benchmark_does_not_abort_others(
    db_session: Session,
) -> None:
    failing = benchmark_symbol(Benchmark.DJIA)
    provider = FakeMarketDataProvider(
        history=_bars(),
        history_error_by_ticker={failing: RuntimeError("boom")},
    )
    counts = ingest_benchmark_prices(db_session, provider)
    # The failing benchmark is skipped (count 0); every other still upserts.
    assert counts[Benchmark.DJIA.value] == 0
    assert load_benchmark_series(db_session, Benchmark.DJIA.value).empty
    others = [c for b, c in counts.items() if b != Benchmark.DJIA.value]
    assert all(c == 2 for c in others)
    assert _row_count(db_session) == 2 * (len(Benchmark) - 1)
