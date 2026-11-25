"""Tests for the deterministic in-memory :class:`StubBroker`."""

from __future__ import annotations

import pytest

from cadence.broker import Broker, StubBroker
from cadence.broker.base import OrderError
from cadence.broker.models import AssetClass, OrderStatus


def test_stub_satisfies_broker_protocol() -> None:
    assert isinstance(StubBroker(), Broker)


def test_get_asset_returns_tradable_for_plain_equity() -> None:
    asset = StubBroker().get_asset("AAPL")
    assert asset is not None
    assert asset.symbol == "AAPL"
    assert asset.asset_class == AssetClass.EQUITY
    assert asset.tradable is True
    assert asset.fractionable is False


def test_get_asset_crypto_uses_slash_symbol_and_is_fractionable() -> None:
    asset = StubBroker().get_asset("BTC-USD", AssetClass.CRYPTO)
    assert asset is not None
    assert asset.symbol == "BTC/USD"
    assert asset.asset_class == AssetClass.CRYPTO
    assert asset.tradable is True
    assert asset.fractionable is True


@pytest.mark.parametrize("symbol", ["BAYN.DE", "AIR.PA", "SHEL.L"])
def test_get_asset_returns_none_for_dotted_equity(symbol: str) -> None:
    # The stub mirrors Alpaca not listing foreign equities (exchange suffix).
    assert StubBroker().get_asset(symbol) is None


def test_get_asset_accepts_us_class_share_with_alpaca_dot_symbol() -> None:
    # A US class share arrives in yfinance dash form (no exchange-suffix dot) and
    # is tradable; its Alpaca symbol uses the dot separator (BRK-B -> BRK.B).
    asset = StubBroker().get_asset("BRK-B")
    assert asset is not None
    assert asset.symbol == "BRK.B"
    assert asset.tradable is True


def test_deterministic_quotes_are_stable() -> None:
    broker = StubBroker()
    first = broker.get_quote("AAPL")
    second = broker.get_quote("AAPL")
    assert first.last == second.last
    assert first.last is not None and first.last > 0
    # Distinct symbols generally differ; the price is purely symbol-derived.
    assert broker.get_quote("AAPL").last != broker.get_quote("ZZZZ").last


def test_is_market_open_always_true() -> None:
    assert StubBroker().is_market_open() is True


def test_get_quotes_multi_symbol_returns_priced_quote_per_symbol() -> None:
    """A batched multi-symbol call returns a usable quote for every symbol."""
    quotes = StubBroker().get_quotes(["AAPL", "MSFT", "BTC-USD"])

    assert set(quotes) == {"AAPL", "MSFT", "BTC-USD"}
    for symbol, quote in quotes.items():
        assert quote.symbol == symbol
        assert quote.last is not None and quote.last > 0


def test_buy_updates_positions_and_cash_deterministically() -> None:
    broker = StubBroker(initial_cash=100_000.0)
    price = broker.get_quote("AAPL").last
    assert price is not None

    order = broker.buy("AAPL", 10)

    assert order.status == OrderStatus.FILLED
    assert order.filled_quantity == 10
    assert order.filled_price == price

    position = broker.get_position("AAPL")
    assert position is not None
    assert position.quantity == 10
    assert position.avg_cost == price

    account = broker.get_account_info()
    assert account.cash_balance == pytest.approx(100_000.0 - 10 * price)


def test_sell_reduces_position_and_returns_cash() -> None:
    broker = StubBroker(initial_cash=100_000.0)
    price = broker.get_quote("MSFT").last
    assert price is not None

    broker.buy("MSFT", 10)
    broker.sell("MSFT", 4)

    position = broker.get_position("MSFT")
    assert position is not None
    assert position.quantity == 6

    account = broker.get_account_info()
    # Bought 10, sold 4 at the same deterministic price -> net 6 held.
    assert account.cash_balance == pytest.approx(100_000.0 - 6 * price)


def test_sell_more_than_held_raises() -> None:
    broker = StubBroker()
    broker.buy("TSLA", 1)
    with pytest.raises(OrderError):
        broker.sell("TSLA", 5)


def test_buy_beyond_buying_power_raises() -> None:
    broker = StubBroker(initial_cash=100.0)
    with pytest.raises(OrderError):
        broker.buy("AAPL", 1_000)


def test_broker_for_returns_stub_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    from cadence import config
    from cadence.credentials.resolver import broker_for
    from cadence.credentials.service import KeySet

    monkeypatch.setattr(config.settings, "ALPACA_STUB", True)
    assert isinstance(broker_for(KeySet(owner=None)), StubBroker)


def test_stub_every_day_is_a_trading_day() -> None:
    from datetime import date

    assert StubBroker().is_trading_day(date(2026, 11, 26)) is True


def test_stub_refuses_a_duplicate_client_order_id() -> None:
    broker = StubBroker()
    broker.buy("AAPL", 1, client_order_id="cad-x-1")

    with pytest.raises(OrderError):
        broker.buy("AAPL", 1, client_order_id="cad-x-1")
    assert broker.get_order_by_client_id("cad-x-1") is not None
    assert broker.get_order_by_client_id("cad-x-2") is None
