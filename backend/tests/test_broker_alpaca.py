"""Tests for :class:`AlpacaBroker` using a fake ``requests`` session.

No real network calls are made: a fake session records requests and returns
canned JSON, letting us assert URL/auth selection and response parsing.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from cadence.broker import AlpacaBroker
from cadence.broker.base import BrokerError, ConnectionError
from cadence.broker.models import AssetClass, OrderSide, OrderStatus, OrderType


class FakeResponse:
    """Minimal stand-in for a ``requests.Response``."""

    def __init__(self, payload: Any) -> None:
        self._payload = payload
        self.text = "{}" if payload is not None else ""

    def raise_for_status(self) -> None:
        return None

    def json(self) -> Any:
        return self._payload


class FakeSession:
    """Records calls and returns queued/mapped canned responses."""

    def __init__(self, routes: dict[tuple[str, str], Any]) -> None:
        # Keyed by (method, endpoint-suffix) -> payload.
        self._routes = routes
        self.calls: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        for (route_method, suffix), payload in self._routes.items():
            if route_method == method and url.endswith(suffix):
                return FakeResponse(payload)
        raise AssertionError(f"Unexpected request: {method} {url}")


def _make_broker(routes: dict[tuple[str, str], Any]) -> tuple[AlpacaBroker, FakeSession]:
    session = FakeSession(routes)
    broker = AlpacaBroker(
        api_key="test-key",
        secret_key="test-secret",
        paper=True,
        session=session,
    )
    return broker, session


def test_missing_api_key_raises() -> None:
    with pytest.raises(ConnectionError):
        AlpacaBroker(api_key="", secret_key="secret", session=object())


def test_blank_secret_key_raises() -> None:
    with pytest.raises(ConnectionError):
        AlpacaBroker(api_key="key", secret_key="   ", session=object())


def test_paper_selects_paper_base_url() -> None:
    broker, session = _make_broker({("GET", "/v2/clock"): {"is_open": True}})
    broker.is_market_open()
    assert session.calls[0]["url"].startswith("https://paper-api.alpaca.markets")


def test_live_selects_live_base_url() -> None:
    session = FakeSession({("GET", "/v2/clock"): {"is_open": False}})
    broker = AlpacaBroker(
        api_key="k", secret_key="s", paper=False, session=session
    )
    broker.is_market_open()
    assert session.calls[0]["url"].startswith("https://api.alpaca.markets")


def test_auth_headers_are_sent() -> None:
    broker, session = _make_broker({("GET", "/v2/clock"): {"is_open": True}})
    broker.is_market_open()
    headers = session.calls[0]["headers"]
    assert headers["APCA-API-KEY-ID"] == "test-key"
    assert headers["APCA-API-SECRET-KEY"] == "test-secret"


def test_is_market_open_reads_clock() -> None:
    broker, _ = _make_broker({("GET", "/v2/clock"): {"is_open": True}})
    assert broker.is_market_open() is True

    broker2, _ = _make_broker({("GET", "/v2/clock"): {"is_open": False}})
    assert broker2.is_market_open() is False


def test_submit_order_maps_response_to_order() -> None:
    order_response = {
        "id": "abc-123",
        "symbol": "AAPL",
        "side": "buy",
        "qty": "10",
        "type": "market",
        "time_in_force": "day",
        "status": "filled",
        "submitted_at": "2026-09-14T10:00:00Z",
        "filled_qty": "10",
        "filled_avg_price": "150.25",
    }
    broker, session = _make_broker({("POST", "/v2/orders"): order_response})

    order = broker.buy("AAPL", 10)

    assert order.order_id == "abc-123"
    assert order.broker_order_id == "abc-123"
    assert order.status == OrderStatus.FILLED
    assert order.side == OrderSide.BUY
    assert order.order_type == OrderType.MARKET
    assert order.filled_quantity == 10
    assert order.filled_price == 150.25
    assert order.submitted_at is not None

    # The submitted payload carried the expected order fields.
    payload = session.calls[0]["json"]
    assert payload["symbol"] == "AAPL"
    assert payload["qty"] == "10"
    assert payload["side"] == "buy"
    assert payload["type"] == "market"
    assert payload["time_in_force"] == "day"


def test_get_account_info_parses_fields() -> None:
    account_response = {
        "id": "acct-9",
        "cash": "5000.50",
        "buying_power": "10000.00",
        "portfolio_value": "15000.00",
        "unrealized_pl": "250.00",
        "realized_pl": "100.00",
        "currency": "USD",
    }
    broker, _ = _make_broker({("GET", "/v2/account"): account_response})

    info = broker.get_account_info()
    assert info.account_id == "acct-9"
    assert info.cash_balance == 5000.50
    assert info.buying_power == 10000.00
    assert info.portfolio_value == 15000.00
    assert info.is_paper is True


def test_get_quote_uses_data_host_and_parses_bid_ask() -> None:
    quote_response = {"quote": {"bp": 149.9, "ap": 150.1, "t": "2026-09-14T10:00:00Z"}}
    broker, session = _make_broker(
        {("GET", "/v2/stocks/AAPL/quotes/latest"): quote_response}
    )

    quote = broker.get_quote("AAPL")
    assert quote.symbol == "AAPL"
    assert quote.bid == 149.9
    assert quote.ask == 150.1
    assert session.calls[0]["url"].startswith("https://data.alpaca.markets")


# --------------------------------------------------------------------------- #
# Crypto routing
# --------------------------------------------------------------------------- #


def test_crypto_buy_posts_slash_symbol_gtc_and_fractional_qty() -> None:
    order_response = {
        "id": "crypto-1",
        "symbol": "BTC/USD",
        "side": "buy",
        "qty": "0.05",
        "type": "market",
        "time_in_force": "gtc",
        "status": "filled",
        "filled_qty": "0.05",
        "filled_avg_price": "60000.0",
    }
    broker, session = _make_broker({("POST", "/v2/orders"): order_response})

    order = broker.buy("BTC-USD", 0.05, asset_class=AssetClass.CRYPTO)

    assert order.status == OrderStatus.FILLED
    payload = session.calls[0]["json"]
    assert payload["symbol"] == "BTC/USD"
    assert payload["time_in_force"] == "gtc"
    assert payload["qty"] == "0.05"
    assert payload["side"] == "buy"


def test_equity_buy_still_posts_day() -> None:
    order_response = {
        "id": "eq-1",
        "symbol": "AAPL",
        "side": "buy",
        "qty": "10",
        "type": "market",
        "time_in_force": "day",
        "status": "filled",
    }
    broker, session = _make_broker({("POST", "/v2/orders"): order_response})

    broker.buy("AAPL", 10)

    payload = session.calls[0]["json"]
    assert payload["symbol"] == "AAPL"
    assert payload["time_in_force"] == "day"


def test_fractional_equity_buy_posts_market_day_and_fractional_qty() -> None:
    # Alpaca accepts a fractional equity order only as a market/day-limit order
    # with TIF=day. The equity defaults (market + day) already satisfy that, so a
    # fractional quantity needs no special path — assert the submitted payload.
    order_response = {
        "id": "eq-frac-1",
        "symbol": "AAPL",
        "side": "buy",
        "qty": "2.5",
        "type": "market",
        "time_in_force": "day",
        "status": "filled",
    }
    broker, session = _make_broker({("POST", "/v2/orders"): order_response})

    broker.buy("AAPL", 2.5)

    payload = session.calls[0]["json"]
    assert payload["symbol"] == "AAPL"
    assert payload["type"] == "market"
    assert payload["time_in_force"] == "day"
    assert payload["qty"] == "2.5"


def test_get_quote_crypto_uses_crypto_endpoint() -> None:
    quote_response = {
        "quotes": {
            "BTC/USD": {"bp": 59990.0, "ap": 60010.0, "t": "2026-09-14T10:00:00Z"}
        }
    }
    broker, session = _make_broker(
        {("GET", "/v1beta3/crypto/us/latest/quotes"): quote_response}
    )

    quote = broker.get_quote("BTC-USD", AssetClass.CRYPTO)

    # The canonical input symbol is preserved on the returned quote.
    assert quote.symbol == "BTC-USD"
    assert quote.bid == 59990.0
    assert quote.ask == 60010.0
    assert session.calls[0]["url"].startswith("https://data.alpaca.markets")
    assert session.calls[0]["url"].endswith("/v1beta3/crypto/us/latest/quotes")
    assert session.calls[0]["params"] == {"symbols": "BTC/USD"}


def test_get_quote_crypto_falls_back_to_trades() -> None:
    broker, _session = _make_broker(
        {
            ("GET", "/v1beta3/crypto/us/latest/quotes"): {"quotes": {}},
            ("GET", "/v1beta3/crypto/us/latest/trades"): {
                "trades": {"BTC/USD": {"p": 60050.0, "t": "2026-09-14T10:00:00Z"}}
            },
        }
    )

    quote = broker.get_quote("BTC-USD", AssetClass.CRYPTO)

    assert quote.symbol == "BTC-USD"
    assert quote.last == 60050.0


def test_parse_crypto_position_maps_to_canonical() -> None:
    positions_response = [
        {
            "symbol": "BTC/USD",
            "asset_class": "crypto",
            "qty": "0.5",
            "avg_entry_price": "60000.0",
            "current_price": "61000.0",
            "market_value": "30500.0",
            "unrealized_pl": "500.0",
        }
    ]
    broker, _ = _make_broker({("GET", "/v2/positions"): positions_response})

    positions = broker.get_positions()

    assert len(positions) == 1
    assert positions[0].symbol == "BTC-USD"
    assert positions[0].quantity == 0.5
    assert positions[0].asset_class == AssetClass.CRYPTO


def test_parse_equity_position_symbol_unchanged() -> None:
    positions_response = [
        {
            "symbol": "AAPL",
            "asset_class": "us_equity",
            "qty": "10",
            "avg_entry_price": "150.0",
            "current_price": "155.0",
            "market_value": "1550.0",
            "unrealized_pl": "50.0",
        }
    ]
    broker, _ = _make_broker({("GET", "/v2/positions"): positions_response})

    positions = broker.get_positions()
    assert positions[0].symbol == "AAPL"
    assert positions[0].asset_class == AssetClass.EQUITY


def test_get_asset_parses_tradable_equity() -> None:
    asset_response = {
        "symbol": "AAPL",
        "class": "us_equity",
        "exchange": "NASDAQ",
        "name": "Apple Inc. Common Stock",
        "status": "active",
        "tradable": True,
        "fractionable": True,
    }
    broker, session = _make_broker({("GET", "/v2/assets/AAPL"): asset_response})

    asset = broker.get_asset("AAPL")

    assert asset is not None
    assert asset.symbol == "AAPL"
    assert asset.asset_class == AssetClass.EQUITY
    assert asset.tradable is True
    assert asset.fractionable is True
    assert asset.exchange == "NASDAQ"
    assert session.calls[0]["url"].endswith("/v2/assets/AAPL")


def test_get_asset_crypto_url_encodes_slash_symbol() -> None:
    asset_response = {
        "symbol": "BTC/USD",
        "class": "crypto",
        "status": "active",
        "tradable": True,
        "fractionable": True,
    }
    # to_alpaca_symbol turns BTC-USD into BTC/USD; the slash must be percent-encoded.
    broker, session = _make_broker(
        {("GET", "/v2/assets/BTC%2FUSD"): asset_response}
    )

    asset = broker.get_asset("BTC-USD", AssetClass.CRYPTO)

    assert asset is not None
    assert asset.symbol == "BTC/USD"
    assert asset.asset_class == AssetClass.CRYPTO
    assert asset.tradable is True
    assert session.calls[0]["url"].endswith("/v2/assets/BTC%2FUSD")


def test_get_asset_inactive_asset_is_not_tradable() -> None:
    asset_response = {
        "symbol": "OLDCO",
        "class": "us_equity",
        "status": "inactive",
        "tradable": True,
        "fractionable": False,
    }
    broker, _ = _make_broker({("GET", "/v2/assets/OLDCO"): asset_response})

    asset = broker.get_asset("OLDCO")

    assert asset is not None
    assert asset.tradable is False


def test_get_asset_missing_returns_none() -> None:
    import requests

    class NotFoundResponse:
        text = "{}"

        def raise_for_status(self) -> None:
            raise requests.exceptions.HTTPError("404 Not Found")

        def json(self) -> Any:
            return {}

    class NotFoundSession:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def request(self, method: str, url: str, **kwargs: Any) -> NotFoundResponse:
            self.calls.append({"method": method, "url": url, **kwargs})
            return NotFoundResponse()

    session = NotFoundSession()
    broker = AlpacaBroker(
        api_key="k", secret_key="s", paper=True, session=session
    )

    assert broker.get_asset("GHOST") is None


def test_get_quotes_batches_equities_and_crypto() -> None:
    """A mixed multi-symbol call issues one batched request per asset class."""
    broker, session = _make_broker(
        {
            ("GET", "/v2/stocks/quotes/latest"): {
                "quotes": {
                    "AAPL": {"bp": 189.9, "ap": 190.1, "t": "2026-09-14T10:00:00Z"},
                    "MSFT": {"bp": 419.5, "ap": 420.5, "t": "2026-09-14T10:00:00Z"},
                }
            },
            ("GET", "/v1beta3/crypto/us/latest/quotes"): {
                "quotes": {
                    "BTC/USD": {
                        "bp": 59990.0,
                        "ap": 60010.0,
                        "t": "2026-09-14T10:00:00Z",
                    }
                }
            },
        }
    )

    quotes = broker.get_quotes(["AAPL", "MSFT", "BTC-USD"])

    # A quote per requested symbol, keyed by the canonical input.
    assert set(quotes) == {"AAPL", "MSFT", "BTC-USD"}
    assert quotes["AAPL"].bid == 189.9
    assert quotes["BTC-USD"].ask == 60010.0
    # Exactly two batched requests (one equities, one crypto) — no per-symbol fan-out.
    assert len(session.calls) == 2
    equity_call = next(c for c in session.calls if "stocks" in c["url"])
    assert equity_call["params"] == {"symbols": "AAPL,MSFT"}
    crypto_call = next(c for c in session.calls if "crypto" in c["url"])
    assert crypto_call["params"] == {"symbols": "BTC/USD"}


def test_get_quotes_falls_back_per_symbol_when_batch_misses() -> None:
    """A symbol absent from the batch payload falls back to a per-symbol fetch."""
    broker, _session = _make_broker(
        {
            # Batch omits GHOST entirely.
            ("GET", "/v2/stocks/quotes/latest"): {
                "quotes": {
                    "AAPL": {"bp": 189.9, "ap": 190.1, "t": "2026-09-14T10:00:00Z"}
                }
            },
            # Per-symbol quote endpoint resolves GHOST individually.
            ("GET", "/v2/stocks/GHOST/quotes/latest"): {
                "quote": {"bp": 12.4, "ap": 12.6, "t": "2026-09-14T10:00:00Z"}
            },
        }
    )

    quotes = broker.get_quotes(["AAPL", "GHOST"])

    assert quotes["AAPL"].bid == 189.9
    assert quotes["GHOST"].bid == 12.4


def test_is_trading_day_true_when_calendar_has_the_session() -> None:
    broker, session = _make_broker(
        {
            ("GET", "/v2/calendar"): [
                {"date": "2026-11-10", "open": "09:30", "close": "16:00"}
            ]
        }
    )

    assert broker.is_trading_day(date(2026, 11, 10)) is True
    assert session.calls[0]["params"] == {"start": "2026-11-10", "end": "2026-11-10"}


def test_is_trading_day_false_on_holiday_or_weekend() -> None:
    # Alpaca returns no session for a non-trading date (Thanksgiving 2026).
    broker, _ = _make_broker({("GET", "/v2/calendar"): []})

    assert broker.is_trading_day(date(2026, 11, 26)) is False


def test_is_trading_day_ignores_a_session_for_another_date() -> None:
    broker, _ = _make_broker(
        {("GET", "/v2/calendar"): [{"date": "2026-11-27", "open": "09:30"}]}
    )

    assert broker.is_trading_day(date(2026, 11, 26)) is False


def test_is_trading_day_raises_on_malformed_calendar() -> None:
    broker, _ = _make_broker({("GET", "/v2/calendar"): {"error": "nope"}})

    with pytest.raises(BrokerError):
        broker.is_trading_day(date(2026, 11, 10))


def test_submit_sends_client_order_id() -> None:
    order_response = {"id": "abc-1", "status": "accepted", "filled_qty": "0"}
    broker, session = _make_broker({("POST", "/v2/orders"): order_response})

    broker.sell("AAPL", 2, client_order_id="cad-b-123")

    assert session.calls[0]["json"]["client_order_id"] == "cad-b-123"


def test_submit_without_client_order_id_omits_it() -> None:
    broker, session = _make_broker(
        {("POST", "/v2/orders"): {"id": "abc-1", "status": "accepted"}}
    )

    broker.buy("AAPL", 1)

    assert "client_order_id" not in session.calls[0]["json"]


def test_get_order_by_client_id_parses_the_order() -> None:
    order_response = {
        "id": "abc-9",
        "client_order_id": "cad-b-9",
        "symbol": "AAPL",
        "side": "sell",
        "qty": "3",
        "type": "market",
        "time_in_force": "day",
        "status": "filled",
        "filled_qty": "3",
        "filled_avg_price": "101.5",
    }
    broker, session = _make_broker(
        {("GET", "/v2/orders:by_client_order_id"): order_response}
    )

    order = broker.get_order_by_client_id("cad-b-9")

    assert order is not None
    assert (order.client_order_id, order.filled_quantity, order.filled_price) == (
        "cad-b-9",
        3,
        101.5,
    )
    assert session.calls[0]["params"] == {"client_order_id": "cad-b-9"}


def test_get_order_by_client_id_unknown_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    broker, _ = _make_broker({})

    def _not_found(*_args: Any, **_kwargs: Any) -> Any:
        from cadence.broker.base import OrderError

        raise OrderError("Alpaca API error: order not found", status_code=404)

    monkeypatch.setattr(broker, "_request", _not_found)

    assert broker.get_order_by_client_id("cad-b-missing") is None


def test_account_reports_cash_buying_power_separately() -> None:
    broker, _ = _make_broker(
        {
            ("GET", "/v2/account"): {
                "id": "acc",
                "cash": "57899.03",
                "buying_power": "325946.55",
                "non_marginable_buying_power": "57899.03",
                "portfolio_value": "93365.18",
            }
        }
    )

    info = broker.get_account_info()

    assert (info.buying_power, info.cash_buying_power) == (325946.55, 57899.03)


def test_account_without_cash_buying_power_leaves_it_unset() -> None:
    broker, _ = _make_broker({("GET", "/v2/account"): {"id": "acc", "cash": "1"}})

    assert broker.get_account_info().cash_buying_power is None


class _DownSession:
    """Raises the given requests exception on every call."""

    def __init__(self, exc: Exception) -> None:
        self._exc = exc
        self.calls = 0

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        self.calls += 1
        raise self._exc


def _broker_with(session: Any) -> AlpacaBroker:
    return AlpacaBroker(api_key="k", secret_key="s", paper=True, session=session)


def test_connection_failure_fails_fast_afterwards() -> None:
    import requests

    session = _DownSession(requests.exceptions.ConnectTimeout("no route"))
    broker = _broker_with(session)
    with pytest.raises(ConnectionError):
        broker.is_market_open()
    assert session.calls == 1
    with pytest.raises(ConnectionError, match="unreachable"):
        broker.get_account_info()
    assert session.calls == 1  # no second network attempt


def test_calls_resume_after_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    import requests

    from cadence.broker import alpaca as alpaca_module

    down = _DownSession(requests.exceptions.ConnectionError("down"))
    broker = _broker_with(down)
    with pytest.raises(ConnectionError):
        broker.is_market_open()
    alpaca_module.reset_outage_state()  # as if the cool-down elapsed
    healthy = FakeSession({("GET", "/v2/clock"): {"is_open": True}})
    broker._session = healthy  # type: ignore[assignment]
    assert broker.is_market_open() is True
    assert len(healthy.calls) == 1


def test_read_timeout_does_not_start_cooldown() -> None:
    import requests

    session = _DownSession(requests.exceptions.ReadTimeout("slow"))
    broker = _broker_with(session)
    for _ in range(2):
        with pytest.raises(ConnectionError):
            broker.is_market_open()
    assert session.calls == 2


def test_requests_use_short_connect_timeout() -> None:
    broker, session = _make_broker({("GET", "/v2/clock"): {"is_open": True}})
    broker.is_market_open()
    connect, read = session.calls[0]["timeout"]
    assert connect <= 5 and read >= connect


# --- order and activity listings -------------------------------------------------
class _PagedSession(FakeSession):
    """Serves queued pages per endpoint suffix, in order."""

    def __init__(self, pages: dict[str, list[Any]]) -> None:
        super().__init__({})
        self._pages = pages

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        for suffix, queue in self._pages.items():
            if url.endswith(suffix):
                return FakeResponse(queue.pop(0))
        raise AssertionError(f"Unexpected request: {method} {url}")


def _paged_broker(pages: dict[str, list[Any]]) -> tuple[AlpacaBroker, _PagedSession]:
    session = _PagedSession(pages)
    return AlpacaBroker(api_key="k", secret_key="s", paper=True, session=session), session


def _listed(i: int, symbol: str = "AAPL", asset_class: str = "us_equity") -> dict[str, Any]:
    return {
        "id": f"o{i}",
        "client_order_id": f"c{i}",
        "symbol": symbol,
        "asset_class": asset_class,
        "side": "buy",
        "qty": "1",
        "filled_qty": "1",
        "filled_avg_price": "10",
        "type": "market",
        "time_in_force": "day",
        "status": "filled",
        "submitted_at": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}Z",
    }


def test_list_orders_pages_until_a_short_page(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, datetime

    from cadence.broker import alpaca

    monkeypatch.setattr(alpaca, "ORDERS_PAGE_SIZE", 2)
    broker, session = _paged_broker(
        {"/v2/orders": [[_listed(1), _listed(2)], [_listed(3)]]}
    )

    orders = broker.list_orders("AAPL", datetime(2025, 12, 1, tzinfo=UTC))

    assert [o.client_order_id for o in orders] == ["c1", "c2", "c3"]
    first, second = (call["params"] for call in session.calls)
    assert (first["status"], first["symbols"], first["direction"]) == ("all", "AAPL", "asc")
    assert second["after"] == "2026-01-01T00:00:02+00:00"


def test_list_orders_maps_crypto_symbols() -> None:
    from datetime import UTC, datetime

    broker, _ = _paged_broker({"/v2/orders": [[_listed(1, "BTC/USD", "crypto")]]})

    [order] = broker.list_orders("BTC/USD", datetime(2025, 12, 1, tzinfo=UTC))

    assert (order.symbol, order.asset_class) == ("BTC-USD", AssetClass.CRYPTO)


def test_list_account_activities_pages_and_ignores_other_types(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime

    from cadence.broker import alpaca

    monkeypatch.setattr(alpaca, "ACTIVITIES_PAGE_SIZE", 2)
    split = {
        "id": "a1",
        "activity_type": "SPLIT",
        "date": "2026-03-02",
        "symbol": "NVDA",
        "qty": "10",
        "description": "2:1 split",
    }
    other = {"id": "a2", "activity_type": "DIV", "date": "2026-03-03", "symbol": "NVDA"}
    spin = {"id": "a3", "activity_type": "SPIN", "date": "2026-03-04", "symbol": "RNA"}
    broker, session = _paged_broker({"/v2/account/activities": [[split, other], [spin]]})

    activities = broker.list_account_activities(
        ["SPLIT", "SPIN"], datetime(2026, 1, 1, tzinfo=UTC)
    )

    assert [(a.activity_type, a.symbol, a.quantity) for a in activities] == [
        ("SPLIT", "NVDA", 10.0),
        ("SPIN", "RNA", None),
    ]
    assert activities[0].day == date(2026, 3, 2)
    assert session.calls[0]["params"]["activity_types"] == "SPLIT,SPIN"
    assert session.calls[1]["params"]["page_token"] == "a2"


# --------------------------------------------------------------------------- #
# Equity class-share symbols (BRK-B <-> BRK.B)
# --------------------------------------------------------------------------- #


def test_get_quote_class_share_requests_alpaca_symbol() -> None:
    broker, session = _make_broker(
        {
            ("GET", "/v2/stocks/BRK.B/quotes/latest"): {
                "quote": {"bp": 459.9, "ap": 460.1, "t": "2026-09-14T10:00:00Z"}
            }
        }
    )

    quote = broker.get_quote("BRK-B")

    assert session.calls[0]["url"].endswith("/v2/stocks/BRK.B/quotes/latest")
    assert quote.symbol == "BRK-B"
    assert quote.bid == 459.9


def test_get_quote_class_share_trades_fallback_requests_alpaca_symbol() -> None:
    broker, session = _make_broker(
        {
            ("GET", "/v2/stocks/BRK.B/quotes/latest"): {"quote": {"bp": "bad"}},
            ("GET", "/v2/stocks/BRK.B/trades/latest"): {
                "trade": {"p": 460.0, "s": 10, "t": "2026-09-14T10:00:00Z"}
            },
        }
    )

    quote = broker.get_quote("BRK-B")

    assert session.calls[1]["url"].endswith("/v2/stocks/BRK.B/trades/latest")
    assert quote.symbol == "BRK-B"
    assert quote.last == 460.0


def test_get_position_class_share_requests_alpaca_symbol() -> None:
    broker, session = _make_broker(
        {
            ("GET", "/v2/positions/BRK.B"): {
                "symbol": "BRK.B",
                "asset_class": "us_equity",
                "qty": "3",
                "avg_entry_price": "450.0",
                "current_price": "460.0",
                "market_value": "1380.0",
                "unrealized_pl": "30.0",
            }
        }
    )

    position = broker.get_position("BRK-B")

    assert session.calls[0]["url"].endswith("/v2/positions/BRK.B")
    assert position is not None
    assert position.quantity == 3


def test_get_quotes_batch_rekeys_class_share_to_canonical() -> None:
    broker, session = _make_broker(
        {
            ("GET", "/v2/stocks/quotes/latest"): {
                "quotes": {
                    "AAPL": {"bp": 189.9, "ap": 190.1, "t": "2026-09-14T10:00:00Z"},
                    "BRK.B": {"bp": 459.9, "ap": 460.1, "t": "2026-09-14T10:00:00Z"},
                }
            }
        }
    )

    quotes = broker.get_quotes(["AAPL", "BRK-B"])

    assert set(quotes) == {"AAPL", "BRK-B"}
    assert quotes["BRK-B"].symbol == "BRK-B"
    assert quotes["BRK-B"].bid == 459.9
    assert len(session.calls) == 1
    assert session.calls[0]["params"] == {"symbols": "AAPL,BRK.B"}


# --- error statuses and log lines ------------------------------------------------


class _ErrorResponse:
    """A response whose ``raise_for_status`` fails with the given HTTP status."""

    def __init__(self, status: int, message: str = "nope") -> None:
        self.status_code = status
        self._message = message
        self.text = "{}"

    def raise_for_status(self) -> None:
        import requests

        raise requests.exceptions.HTTPError(f"{self.status_code} error", response=self)  # type: ignore[arg-type]

    def json(self) -> Any:
        return {"message": self._message}


class _StatusSession:
    def __init__(self, status: int) -> None:
        self._status = status

    def request(self, method: str, url: str, **kwargs: Any) -> _ErrorResponse:
        return _ErrorResponse(self._status)


def test_http_error_carries_its_status_code() -> None:
    from cadence.broker.base import OrderError

    broker = _broker_with(_StatusSession(429))
    with pytest.raises(OrderError) as info:
        broker.get_account_info()
    assert info.value.status_code == 429


@pytest.mark.parametrize(
    "lookup",
    [
        lambda b: b.get_order("o-1"),
        lambda b: b.get_order_by_client_id("cad-1"),
        lambda b: b.get_position("AAPL"),
    ],
    ids=["get_order", "get_order_by_client_id", "get_position"],
)
def test_lookup_returns_none_only_on_404(lookup: Any) -> None:
    from cadence.broker.base import OrderError

    assert lookup(_broker_with(_StatusSession(404))) is None
    for status in (429, 500, 401):
        with pytest.raises(OrderError) as info:
            lookup(_broker_with(_StatusSession(status)))
        assert info.value.status_code == status


def test_failed_cancel_logs_order_and_status(caplog: pytest.LogCaptureFixture) -> None:
    broker = _broker_with(_StatusSession(422))

    with caplog.at_level("WARNING", logger="cadence.broker.alpaca"):
        assert broker.cancel_order("o-7") is False

    assert "o-7" in caplog.text and "status=422" in caplog.text


def test_submit_line_names_order_ids_and_status(caplog: pytest.LogCaptureFixture) -> None:
    broker, _ = _make_broker(
        {
            ("POST", "/v2/orders"): {
                "id": "ord-42",
                "client_order_id": "cad-b-42",
                "symbol": "AAPL",
                "qty": "1",
                "side": "buy",
                "type": "market",
                "status": "accepted",
            }
        }
    )

    with caplog.at_level("INFO", logger="cadence.broker.alpaca"):
        broker.buy("AAPL", 1, client_order_id="cad-b-42")

    [line] = [r.getMessage() for r in caplog.records if "Submitted order" in r.getMessage()]
    assert "order_id=ord-42" in line
    assert "client_order_id=cad-b-42" in line
    assert "status=" in line


def test_quote_failures_are_rate_limited_per_symbol(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cadence.broker import alpaca as alpaca_module

    clock = [1000.0]
    monkeypatch.setattr(alpaca_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(alpaca_module, "_quote_warned_at", {})
    broker = _broker_with(_StatusSession(500))

    def warnings() -> list[str]:
        return [r.getMessage() for r in caplog.records if "quote for" in r.getMessage()]

    with caplog.at_level("WARNING", logger="cadence.broker.alpaca"):
        broker.get_quote("AAPL")
        broker.get_quote("AAPL")
        assert len(warnings()) == 1
        broker.get_quote("MSFT")
        assert len(warnings()) == 2
        clock[0] += 61
        broker.get_quote("AAPL")
        assert len(warnings()) == 3


def test_outage_logs_once_when_it_opens_and_once_when_it_clears(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import requests

    from cadence.broker import alpaca as alpaca_module

    alpaca_module.reset_outage_state()
    broker = _broker_with(_DownSession(requests.exceptions.ConnectionError("down")))
    with caplog.at_level("INFO", logger="cadence.broker.alpaca"):
        for _ in range(2):
            with pytest.raises(ConnectionError):
                broker.is_market_open()
        alpaca_module._unreachable_until[alpaca_module.PAPER_BASE_URL] = 0.0  # cool-down over
        broker._session = FakeSession({("GET", "/v2/clock"): {"is_open": True}})  # type: ignore[assignment]
        broker.is_market_open()
        broker.is_market_open()

    messages = [r.getMessage() for r in caplog.records]
    assert sum("Alpaca unreachable at" in m for m in messages) == 1
    assert sum("Alpaca reachable again" in m for m in messages) == 1
    alpaca_module.reset_outage_state()
