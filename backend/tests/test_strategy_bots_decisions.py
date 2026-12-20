"""Per-bot tick decision log: what each tick decided per symbol and position, and why."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.assets.models import Asset
from cadence.broker.stub import StubBroker
from cadence.strategy_bots import service
from cadence.strategy_bots.market_data import BarsResult
from cadence.strategy_bots.models import BotPosition, BotSession, BotTickDecision
from cadence.strategy_bots.strategy import Bar

_NOW = datetime(2026, 1, 2, 15, 0, tzinfo=UTC)


def _add_asset(db: Session, ticker: str) -> None:
    db.add(
        Asset(
            ticker=ticker,
            name=ticker,
            sector="technology",
            category="stock",
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db.flush()


class _OpenBroker(StubBroker):
    def is_market_open(self) -> bool:
        return True


class _MarketData:
    """A preset close series per symbol; a missing symbol has no fresh bar."""

    def __init__(self, series: dict[str, list[float]], *, fresh: bool = True) -> None:
        self._series = series
        self._fresh = fresh

    def latest_bars(
        self, symbol: str, timeframe: str, count: int, *, now: datetime
    ) -> BarsResult:
        closes = self._series.get(symbol)
        if closes is None:
            return BarsResult(bars=[], as_of=None, fresh=False)
        bars = [Bar(timestamp=now, open=c, high=c, low=c, close=c, volume=1.0) for c in closes]
        return BarsResult(bars=bars, as_of=now, fresh=self._fresh)


def _bot(db: Session, tickers: list[str], **overrides: Any) -> BotSession:
    for ticker in tickers:
        _add_asset(db, ticker)
    kwargs: dict[str, Any] = {
        "strategy_key": "ma_crossover",
        "tickers": tickers,
        "initial_capital": 100_000.0,
        "benchmark": "SP500",
        "strategy_params": {"fast_period": 2, "slow_period": 3},
        "sizing_method": "all_in",
    }
    kwargs.update(overrides)
    return service.create_bot_session(db, **kwargs)


def _hold(db: Session, bot: BotSession, broker: StubBroker, *, qty: float, avg: float) -> None:
    """Seed an open AAPL position the account holds ``qty`` of."""
    broker.buy(symbol="AAPL", quantity=qty)
    bot.positions.append(
        BotPosition(
            asset_id=bot.symbols[0].asset_id,
            ticker="AAPL",
            alpaca_symbol="AAPL",
            quantity=10.0,
            avg_price=avg,
            opened_at=_NOW,
        )
    )
    bot.cash = bot.initial_capital - 10.0 * avg
    db.flush()


def _tick(db: Session, broker: StubBroker, series: dict[str, list[float]], **kw: Any) -> Any:
    return service.run_tick(db, broker=broker, market_data=_MarketData(series, **kw), now=_NOW)


def _records(db: Session, bot: BotSession) -> list[BotTickDecision]:
    return list(
        db.scalars(select(BotTickDecision).where(BotTickDecision.bot_session_id == bot.id))
    )


def _outcomes(record: BotTickDecision) -> dict[str, str]:
    return {item["ticker"]: item["outcome"] for item in record.items}


def _price(broker: StubBroker, ticker: str = "AAPL") -> float:
    price = broker.get_quote(ticker).last
    assert price is not None
    return price


def _up_cross(price: float) -> list[float]:
    return [price * 0.5] * 4 + [price]


def _down_cross(price: float) -> list[float]:
    return [price * 2] * 4 + [price]


def test_warm_up_hold_and_stale_symbols_are_told_apart(db_session: Session) -> None:
    bot = _bot(db_session, ["AAA", "BBB", "CCC"])

    _tick(db_session, _OpenBroker(), {"AAA": [10.0, 10.0], "BBB": [10.0] * 5})

    [record] = _records(db_session, bot)
    assert record.ticked_at == _NOW
    assert record.skipped is False
    assert _outcomes(record) == {
        "AAA": "warming_up",
        "BBB": "hold",
        "CCC": "no_fresh_data",
    }
    assert record.outcome_counts == {"warming_up": 1, "hold": 1, "no_fresh_data": 1}
    reasons = {item["ticker"]: item["reason"] for item in record.items}
    assert reasons["BBB"] == "no crossover"
    assert {item["phase"] for item in record.items} == {"entry"}


def test_entries_beyond_the_position_limit_are_no_slot(db_session: Session) -> None:
    tickers = ["AAA", "BBB", "CCC"]
    bot = _bot(db_session, tickers, max_positions=2, max_position_pct=0.2)
    broker = _OpenBroker()

    _tick(db_session, broker, {t: _up_cross(_price(broker, t)) for t in tickers})

    [record] = _records(db_session, bot)
    assert _outcomes(record) == {"AAA": "entered", "BBB": "entered", "CCC": "no_slot"}
    assert record.outcome_counts == {"entered": 2, "no_slot": 1}
    assert all("crossed above" in item["reason"] for item in record.items)


def test_stop_loss_exit_is_recorded(db_session: Session) -> None:
    bot = _bot(db_session, ["AAPL"], stop_loss_pct=0.05, drawdown_stop_pct=0.99)
    broker = _OpenBroker()
    price = _price(broker)
    _hold(db_session, bot, broker, qty=10.0, avg=price * 1.5)

    _tick(db_session, broker, {"AAPL": [price] * 5})

    assert bot.is_flat
    [record] = _records(db_session, bot)
    [item] = [i for i in record.items if i["phase"] == "position"]
    assert item["outcome"] == "stop_loss"
    assert item["reason"].startswith("price ")


def test_strategy_exit_is_recorded(db_session: Session) -> None:
    bot = _bot(db_session, ["AAPL"], drawdown_stop_pct=0.99)
    broker = _OpenBroker()
    price = _price(broker)
    _hold(db_session, bot, broker, qty=10.0, avg=price)

    _tick(db_session, broker, {"AAPL": _down_cross(price)})

    assert bot.is_flat
    [record] = _records(db_session, bot)
    position_items = [i for i in record.items if i["phase"] == "position"]
    assert [i["outcome"] for i in position_items] == ["strategy_exit"]
    assert "crossed below" in position_items[0]["reason"]


def test_exit_the_account_cannot_cover_is_exit_blocked(db_session: Session) -> None:
    bot = _bot(db_session, ["AAPL"], drawdown_stop_pct=0.99)
    broker = _OpenBroker()
    price = _price(broker)
    _hold(db_session, bot, broker, qty=4.0, avg=price)  # the account holds 4 of 10

    _tick(db_session, broker, {"AAPL": _down_cross(price)})

    assert len(bot.positions) == 1
    [record] = _records(db_session, bot)
    assert record.outcome_counts == {"exit_blocked": 1}


def test_skipped_session_writes_a_skipped_record(db_session: Session) -> None:
    bot = _bot(db_session, ["AAPL"])

    result = _tick(db_session, _OpenBroker(), {"AAPL": [10.0] * 5}, fresh=False)

    assert result.skipped == 1
    [record] = _records(db_session, bot)
    assert record.skipped is True
    assert record.items == [
        {
            "ticker": "",
            "phase": "session",
            "outcome": "no_fresh_data",
            "reason": "no symbol has fresh bars",
        }
    ]


def test_kill_switch_records_each_liquidated_position(db_session: Session) -> None:
    bot = _bot(db_session, ["AAPL"], drawdown_stop_pct=0.10)
    broker = _OpenBroker()
    price = _price(broker)
    _hold(db_session, bot, broker, qty=10.0, avg=price * 4)
    bot.peak_value = bot.initial_capital
    db_session.flush()

    _tick(db_session, broker, {"AAPL": [price] * 5})

    assert bot.status == "stopped"
    [record] = _records(db_session, bot)
    assert [(i["ticker"], i["phase"], i["outcome"]) for i in record.items] == [
        ("AAPL", "session", "drawdown_kill_switch")
    ]
    assert "from peak" in record.items[0]["reason"]


def test_failed_bot_writes_no_record(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    bot = _bot(db_session, ["AAPL"])
    db_session.commit()  # the failing bot's rollback must not undo the test setup

    def explode(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("value point exploded")

    monkeypatch.setattr(service, "_record_value_point", explode)

    result = _tick(db_session, _OpenBroker(), {"AAPL": [10.0] * 5})

    assert result.failed == 1
    assert _records(db_session, bot) == []


def test_daily_job_prunes_decisions_older_than_a_week(db_session: Session) -> None:
    bot = _bot(db_session, ["AAPL"])
    for days in (8, 6, 0):
        db_session.add(
            BotTickDecision(
                bot_session_id=bot.id,
                ticked_at=_NOW - timedelta(days=days),
                skipped=False,
                outcome_counts={},
                items=[],
            )
        )
    db_session.flush()

    service.run_bot_snapshots(db_session, broker=StubBroker(), now=_NOW)

    ages = sorted((_NOW - r.ticked_at).days for r in _records(db_session, bot))
    assert ages == [0, 6]


# --- entry rejection and event log lines ------------------------------------------


class _RejectingBroker(_OpenBroker):
    """Rejects buys of one symbol, or fails them with a connection error."""

    def __init__(self, symbol: str, exc: Exception) -> None:
        super().__init__()
        self._symbol = symbol
        self._exc = exc

    def buy(self, symbol: str, quantity: float, *args: Any, **kwargs: Any) -> Any:
        if symbol == self._symbol:
            raise self._exc
        return super().buy(symbol, quantity, *args, **kwargs)


def test_rejected_entry_is_recorded_and_other_symbols_still_enter(
    db_session: Session,
) -> None:
    from cadence.broker.base import OrderError

    tickers = ["AAA", "BBB"]
    bot = _bot(db_session, tickers, max_positions=2, max_position_pct=0.2)
    broker = _RejectingBroker("AAA", OrderError("insufficient buying power", status_code=403))

    result = _tick(db_session, broker, {t: _up_cross(_price(broker, t)) for t in tickers})

    assert (result.failed, result.processed) == (0, 1)
    [record] = _records(db_session, bot)
    assert _outcomes(record) == {"AAA": "rejected", "BBB": "entered"}
    [rejected] = [i for i in record.items if i["ticker"] == "AAA"]
    assert rejected["reason"] == "insufficient buying power"
    assert [p.ticker for p in bot.positions] == ["BBB"]


def test_connection_error_on_entry_still_fails_the_bot(db_session: Session) -> None:
    from cadence.broker.base import ConnectionError

    bot = _bot(db_session, ["AAA"])
    db_session.commit()  # the failing bot's rollback must not undo the test setup
    broker = _RejectingBroker("AAA", ConnectionError("timed out"))

    result = _tick(db_session, broker, {"AAA": _up_cross(_price(broker, "AAA"))})

    assert result.failed == 1
    assert _records(db_session, bot) == []


def test_fill_and_tick_summary_are_logged(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    bot = _bot(db_session, ["AAPL"])
    broker = _OpenBroker()

    with caplog.at_level("INFO", logger="cadence"):
        _tick(db_session, broker, {"AAPL": _up_cross(_price(broker))})

    messages = [r.getMessage() for r in caplog.records]
    [fill] = [m for m in messages if "filled buy" in m]
    assert str(bot.id) in fill and "AAPL" in fill and "client_order_id=cad-" in fill
    assert "tick: processed=1 skipped=0 flattened=0 failed=0 reconciled=0" in messages


def test_kill_switch_is_logged_as_a_warning(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    bot = _bot(db_session, ["AAPL"], drawdown_stop_pct=0.10)
    broker = _OpenBroker()
    price = _price(broker)
    _hold(db_session, bot, broker, qty=10.0, avg=price * 4)
    bot.peak_value = bot.initial_capital
    db_session.flush()

    with caplog.at_level("WARNING", logger="cadence.strategy_bots"):
        _tick(db_session, broker, {"AAPL": [price] * 5})

    [line] = [r for r in caplog.records if "kill-switch" in r.getMessage()]
    assert line.levelname == "WARNING"
    assert str(bot.id) in line.getMessage() and "limit 10.0%" in line.getMessage()
