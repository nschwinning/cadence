"""Integration tests for the assets service against Postgres (fake provider)."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session
from tests.fakes import FakeBroker, FakeMarketDataProvider

from cadence.assets import service
from cadence.assets.category import UNIVERSE_LISTS, AssetCategory
from cadence.assets.errors import (
    AssetNotFoundError,
    DuplicateAssetError,
    MarketDataUnavailableError,
    UnknownTickerError,
    UnsupportedCategoryError,
    UntradeableTickerError,
)
from cadence.assets.fundamentals import FundamentalsStatus
from cadence.assets.market_data import AssetDetailData, AssetInfo, HistoryBar
from cadence.assets.models import Asset, AssetDailySnapshot, AssetFundamentals


def _detail_provider(
    current_price: float = 191.0,
    previous_close: float = 188.0,
) -> FakeMarketDataProvider:
    provider = _eligible_provider()
    provider._detail = AssetDetailData(
        current_price=current_price,
        previous_close=previous_close,
        short_description="A canned description.",
        price_history=[
            HistoryBar(date=date(2024, 1, 2), close=180.0, volume=1_000_000.0),
            HistoryBar(date=date(2024, 1, 3), close=185.0, volume=1_100_000.0),
        ],
    )
    return provider


def _broker(**kwargs: object) -> FakeBroker:
    """A broker whose asset lookup succeeds by default (see :class:`FakeBroker`)."""
    return FakeBroker(**kwargs)  # type: ignore[arg-type]


def _count_snapshots(db_session: Session, asset_id: int) -> int:
    return len(
        [row for row in db_session.query(AssetDailySnapshot).all() if row.asset_id == asset_id]
    )


def _eligible_provider(
    quote_type: str = "EQUITY",
    company_name: str = "Test Co",
    sector_key: str | None = None,
    *,
    country: str | None = None,
    city: str | None = None,
    employees: int | None = None,
    website: str | None = None,
) -> FakeMarketDataProvider:
    return FakeMarketDataProvider(
        info=AssetInfo(
            company_name=company_name,
            exchange="XETRA",
            currency="USD",
            price=50.0,
            market_cap=5_000_000_000.0,
            quote_type=quote_type,
            sector_key=sector_key,
            country=country,
            city=city,
            employees=employees,
            website=website,
        ),
        history=[
            HistoryBar(date=date(2005, 1, 1), close=50.0, volume=1_000_000.0),
            HistoryBar(date=date(2024, 1, 1), close=50.0, volume=1_000_000.0),
        ],
    )


def test_add_asset_success_persists_and_normalizes(db_session: Session) -> None:
    asset = service.add_asset(db_session, "  tsco ", _eligible_provider(), _broker())

    assert asset.id is not None
    assert asset.ticker == "TSCO"
    assert asset.name == "Test Co"
    assert asset.category == AssetCategory.STOCK.value
    assert asset.is_eligible is True
    assert asset.created_at is not None
    assert {c["name"] for c in asset.criteria_results} == {
        "price",
        "avg_daily_turnover",
        "market_cap",
        "history",
    }

    assert [a.ticker for a in service.list_assets(db_session, lists=UNIVERSE_LISTS)] == ["TSCO"]


def test_list_assets_eager_loads_fundamentals(db_session: Session) -> None:
    # The universe query eager-loads the 1:1 fundamentals so trading/analytics
    # callers can read ``asset.fundamentals`` across the result without an N+1.
    for ticker in ("AAA", "BBB"):
        asset = service.add_asset(db_session, ticker, _eligible_provider(), _broker())
        db_session.add(
            AssetFundamentals(
                asset_id=asset.id,
                source="sec_edgar",
                status=FundamentalsStatus.AVAILABLE.value,
                cik="1",
                document={"figures": {}},
            )
        )
    db_session.flush()
    db_session.expire_all()  # force list_assets to reload from the DB

    assets = service.list_assets(db_session, lists=UNIVERSE_LISTS)
    assert len(assets) == 2

    # After the (eager) load, touching .fundamentals on every asset must issue no
    # further SQL — a lazy load would emit one query per asset here.
    queries: list[str] = []

    def _record(conn, cursor, statement, params, context, executemany):
        queries.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "after_cursor_execute", _record)
    try:
        for asset in assets:
            assert asset.fundamentals is not None
    finally:
        event.remove(engine, "after_cursor_execute", _record)

    assert queries == []


def _price_history_count(db_session: Session, asset_id: int) -> int:
    from cadence.price_history.models import PriceHistory

    return (
        db_session.query(PriceHistory)
        .filter(PriceHistory.asset_id == asset_id)
        .count()
    )


def test_add_asset_backfills_price_history(db_session: Session) -> None:
    # The eligible provider's history includes a bar within the bounded lookback,
    # so a successful add stores at least one daily close for the asset.
    asset = service.add_asset(db_session, "HIST", _eligible_provider(), _broker())

    assert _price_history_count(db_session, asset.id) > 0


def test_add_asset_succeeds_when_backfill_fails(db_session: Session) -> None:
    provider = _eligible_provider()
    provider._daily_closes_error = RuntimeError("history provider down")

    asset = service.add_asset(db_session, "NOHIST", provider, _broker())

    assert asset.id is not None
    assert asset.ticker == "NOHIST"
    assert _price_history_count(db_session, asset.id) == 0


def test_add_asset_persists_company_profile_fields(db_session: Session) -> None:
    asset = service.add_asset(
        db_session,
        "AAPL",
        _eligible_provider(
            country="United States",
            city="Cupertino",
            employees=164_000,
            website="https://apple.com",
        ),
        _broker(),
    )

    assert asset.country == "United States"
    assert asset.city == "Cupertino"
    assert asset.employees == 164_000
    assert asset.website == "https://apple.com"


def test_add_asset_missing_company_profile_fields_stored_as_none(
    db_session: Session,
) -> None:
    # Provider omits the profile fields -> stored as NULL, add still succeeds.
    asset = service.add_asset(db_session, "NOCO", _eligible_provider(), _broker())

    assert asset.country is None
    assert asset.city is None
    assert asset.employees is None
    assert asset.website is None


def test_add_asset_classifies_crypto(db_session: Session) -> None:
    # A crypto ticker with no provider sector is stored classified as crypto
    # with a null sector (a valid state), and appears in the universe.
    asset = service.add_asset(
        db_session,
        "BTC-USD",
        _eligible_provider(quote_type="CRYPTOCURRENCY", sector_key=None),
        _broker(),
    )

    assert asset.ticker == "BTC-USD"
    assert asset.category == AssetCategory.CRYPTO.value
    assert asset.sector is None

    universe = {a.ticker: a for a in service.list_assets(db_session, lists=UNIVERSE_LISTS)}
    assert "BTC-USD" in universe
    assert universe["BTC-USD"].category == AssetCategory.CRYPTO.value


@pytest.mark.parametrize("quote_type", ["ETF", "MUTUALFUND", "SOMETHINGELSE"])
def test_add_asset_rejects_unsupported_category(db_session: Session, quote_type: str) -> None:
    # Only stock and crypto are tradeable; anything else is rejected before
    # persistence so no untradeable row ever enters the universe.
    with pytest.raises(UnsupportedCategoryError):
        service.add_asset(db_session, "NOPE", _eligible_provider(quote_type=quote_type), _broker())

    assert service.list_assets(db_session, lists=UNIVERSE_LISTS) == []


def test_add_asset_accepts_stock_and_crypto(db_session: Session) -> None:
    service.add_asset(db_session, "STK", _eligible_provider(quote_type="EQUITY"), _broker())
    service.add_asset(
        db_session,
        "BTC-USD",
        _eligible_provider(quote_type="CRYPTOCURRENCY", sector_key=None),
        _broker(),
    )

    categories = {a.ticker: a.category for a in service.list_assets(db_session, lists=UNIVERSE_LISTS)}
    assert categories == {
        "STK": AssetCategory.STOCK.value,
        "BTC-USD": AssetCategory.CRYPTO.value,
    }


def test_add_asset_allowed_categories_rejects_out_of_scope(
    db_session: Session,
) -> None:
    # A crypto-only scope (allowed_categories={CRYPTO}) rejects a supported-but-
    # out-of-scope stock before any persistence — used by AI discovery.
    provider = _eligible_provider(quote_type="EQUITY")
    with pytest.raises(UnsupportedCategoryError):
        service.add_asset(
            db_session,
            "STK",
            provider,
            _broker(),
            allowed_categories={AssetCategory.CRYPTO},
        )

    assert service.list_assets(db_session, lists=UNIVERSE_LISTS) == []


def test_add_asset_allowed_categories_admits_in_scope(db_session: Session) -> None:
    # An in-scope category passes the narrowing gate and persists normally.
    asset = service.add_asset(
        db_session,
        "BTC-USD",
        _eligible_provider(quote_type="CRYPTOCURRENCY", sector_key=None),
        _broker(),
        allowed_categories={AssetCategory.CRYPTO},
    )

    assert asset.category == AssetCategory.CRYPTO.value


@pytest.mark.parametrize("ticker", ["BAYN.DE", "air.pa", "SHEL.L"])
def test_add_asset_rejects_non_us_listing(db_session: Session, ticker: str) -> None:
    # Alpaca cannot trade foreign listings (exchange-suffixed tickers); the
    # authoritative broker lookup rejects them and nothing is persisted. The
    # default FakeBroker mirrors Alpaca by not listing dotted equities.
    provider = _eligible_provider()
    with pytest.raises(UntradeableTickerError):
        service.add_asset(db_session, ticker, provider, _broker())

    assert service.list_assets(db_session, lists=UNIVERSE_LISTS) == []


def test_add_asset_stores_alpaca_symbol_on_success(db_session: Session) -> None:
    # The broker's canonical symbol is captured on the row so trading never has
    # to reconstruct it. For a plain US equity it equals the ticker.
    asset = service.add_asset(db_session, "AAPL", _eligible_provider(), _broker())

    assert asset.alpaca_symbol == "AAPL"


def test_add_asset_class_share_dash_form_stores_alpaca_dot_symbol(
    db_session: Session,
) -> None:
    # A US class share added in yfinance dash form (BRK-B) is stored as-is and
    # its Alpaca dot symbol (BRK.B) is captured for trading.
    asset = service.add_asset(db_session, "BRK-B", _eligible_provider(), _broker())

    assert asset.ticker == "BRK-B"
    assert asset.alpaca_symbol == "BRK.B"


def test_add_asset_class_share_dotted_form_falls_back_to_dash(
    db_session: Session,
) -> None:
    # A user typing the Alpaca dot form (BRK.B) hits yfinance's UnknownTicker for
    # that form; the service retries the dash form, canonicalizes the stored
    # ticker to BRK-B, and still captures the Alpaca dot symbol.
    provider = FakeMarketDataProvider(
        info=_eligible_provider()._info,
        history=[
            HistoryBar(date=date(2005, 1, 1), close=50.0, volume=1_000_000.0),
            HistoryBar(date=date(2024, 1, 1), close=50.0, volume=1_000_000.0),
        ],
        info_error_by_ticker={"BRK.B": UnknownTickerError("no BRK.B")},
    )

    asset = service.add_asset(db_session, "BRK.B", provider, _broker())

    assert asset.ticker == "BRK-B"
    assert asset.alpaca_symbol == "BRK.B"


def test_add_asset_stores_alpaca_symbol_for_crypto(db_session: Session) -> None:
    # Crypto is stored with Alpaca's slash form (BTC-USD -> BTC/USD).
    asset = service.add_asset(
        db_session,
        "BTC-USD",
        _eligible_provider(quote_type="CRYPTOCURRENCY", sector_key=None),
        _broker(),
    )

    assert asset.alpaca_symbol == "BTC/USD"


def test_add_asset_stores_fractionable_true(db_session: Session) -> None:
    # The broker reports AAPL as fractionable -> persisted on the row so the
    # executor can size it fractionally.
    asset = service.add_asset(
        db_session, "AAPL", _eligible_provider(), _broker(fractionable={"AAPL"})
    )

    assert asset.fractionable is True


def test_add_asset_stores_fractionable_false(db_session: Session) -> None:
    # A broker that does not list the asset as fractionable stores False, not NULL
    # (unknown), so the row is a definitive whole-share asset.
    asset = service.add_asset(db_session, "AAPL", _eligible_provider(), _broker())

    assert asset.fractionable is False


def test_backfill_fractionable_populates_null_rows_fail_open(
    db_session: Session,
) -> None:
    # Simulate rows predating the feature: add three assets, then null their
    # fractionable column as the migration would leave it.
    for ticker in ("FRAC", "PLAIN", "ERR"):
        service.add_asset(db_session, ticker, _eligible_provider(), _broker())
    db_session.query(Asset).update({Asset.fractionable: None})
    db_session.commit()

    broker = _broker(fractionable={"FRAC"}, raise_for={"ERR"})
    updated = service.backfill_fractionable(db_session, broker)

    assert updated == 2
    by_ticker = {a.ticker: a for a in service.list_assets(db_session, lists=UNIVERSE_LISTS)}
    assert by_ticker["FRAC"].fractionable is True
    assert by_ticker["PLAIN"].fractionable is False
    # The raising ticker is left NULL (unknown) so the pass can be re-run.
    assert by_ticker["ERR"].fractionable is None


def test_backfill_fractionable_is_idempotent(db_session: Session) -> None:
    # A second pass over already-populated rows touches nothing.
    service.add_asset(db_session, "AAPL", _eligible_provider(), _broker())

    updated = service.backfill_fractionable(db_session, _broker())

    assert updated == 0


def test_backfill_alpaca_symbols_populates_null_rows_fail_open(
    db_session: Session,
) -> None:
    # Simulate rows predating add-time verification: add five assets, then null
    # their alpaca_symbol column as the (backfill-less) migration left legacy rows.
    for ticker in ("AAPL", "BRK-B", "GHOST", "ERR", "NOTR"):
        service.add_asset(db_session, ticker, _eligible_provider(), _broker())
    db_session.query(Asset).update({Asset.alpaca_symbol: None})
    db_session.commit()

    broker = _broker(
        not_found={"GHOST"}, raise_for={"ERR"}, not_tradable={"NOTR"}
    )
    updated = service.backfill_alpaca_symbols(db_session, broker)

    assert updated == 2
    by_ticker = {a.ticker: a for a in service.list_assets(db_session, lists=UNIVERSE_LISTS)}
    # A tradable asset whose canonical symbol matches its ticker is stored as-is.
    assert by_ticker["AAPL"].alpaca_symbol == "AAPL"
    # A tradable class share stores the brokerage's canonical symbol (BRK-B -> BRK.B).
    assert by_ticker["BRK-B"].alpaca_symbol == "BRK.B"
    # Not listed, raising, and listed-but-not-tradable rows stay NULL (still flagged).
    assert by_ticker["GHOST"].alpaca_symbol is None
    assert by_ticker["ERR"].alpaca_symbol is None
    assert by_ticker["NOTR"].alpaca_symbol is None


def test_backfill_alpaca_symbols_is_idempotent(db_session: Session) -> None:
    # Add-time verification already populated alpaca_symbol, so a pass touches
    # nothing and leaves the resolved symbol unchanged.
    service.add_asset(db_session, "AAPL", _eligible_provider(), _broker())

    updated = service.backfill_alpaca_symbols(db_session, _broker())

    assert updated == 0
    [asset] = service.list_assets(db_session, lists=UNIVERSE_LISTS)
    assert asset.alpaca_symbol == "AAPL"


def test_add_asset_rejects_when_broker_does_not_list_asset(
    db_session: Session,
) -> None:
    # The broker returns None (Alpaca has no such asset) -> rejected, no persist.
    provider = _eligible_provider()
    with pytest.raises(UntradeableTickerError):
        service.add_asset(db_session, "GHOST", provider, _broker(not_found={"GHOST"}))

    assert service.list_assets(db_session, lists=UNIVERSE_LISTS) == []


def test_add_asset_rejects_when_broker_lists_asset_as_not_tradable(
    db_session: Session,
) -> None:
    # The broker lists the asset but marks it not tradable -> rejected, no persist.
    provider = _eligible_provider()
    with pytest.raises(UntradeableTickerError):
        service.add_asset(db_session, "HALT", provider, _broker(not_tradable={"HALT"}))

    assert service.list_assets(db_session, lists=UNIVERSE_LISTS) == []


def test_add_asset_propagates_broker_connection_error(
    db_session: Session,
) -> None:
    # An unconfigured/unreachable broker surfaces as ConnectionError; nothing is
    # persisted (the API layer maps this to 503 — see test_assets_api).
    provider = _eligible_provider()
    with pytest.raises(ConnectionError):
        service.add_asset(
            db_session,
            "AAPL",
            provider,
            _broker(connection_error=ConnectionError("Alpaca not configured")),
        )

    assert service.list_assets(db_session, lists=UNIVERSE_LISTS) == []


def test_add_asset_persists_sector_for_equity(db_session: Session) -> None:
    asset = service.add_asset(
        db_session,
        "BANK",
        _eligible_provider(sector_key="financial-services"),
        _broker(),
    )

    assert asset.sector == "financial-services"


def test_add_asset_sector_null_when_provider_reports_none(
    db_session: Session,
) -> None:
    # Non-equity/unknown: provider gives no sector -> stored as NULL.
    asset = service.add_asset(
        db_session,
        "BTC-USD",
        _eligible_provider(quote_type="CRYPTOCURRENCY", sector_key=None),
        _broker(),
    )

    assert asset.sector is None


def test_add_asset_duplicate_raises(db_session: Session) -> None:
    service.add_asset(db_session, "DUP", _eligible_provider(), _broker())

    with pytest.raises(DuplicateAssetError):
        service.add_asset(db_session, "dup", _eligible_provider(), _broker())


def test_add_asset_unknown_ticker_raises_and_no_persist(
    db_session: Session,
) -> None:
    provider = FakeMarketDataProvider(info_error=UnknownTickerError("no data"))

    with pytest.raises(UnknownTickerError):
        service.add_asset(db_session, "NOPE", provider, _broker())

    assert service.list_assets(db_session, lists=UNIVERSE_LISTS) == []


def test_add_asset_provider_failure_no_partial_persist(
    db_session: Session,
) -> None:
    provider = FakeMarketDataProvider(
        info=AssetInfo(
            company_name="Flaky",
            exchange="NYSE",
            currency="USD",
            price=10.0,
            market_cap=2_000_000_000.0,
            quote_type="EQUITY",
        ),
        history=[HistoryBar(date=date(2010, 1, 1), close=10.0, volume=100_000.0)],
        fx_error=MarketDataUnavailableError("fx down"),
    )

    with pytest.raises(MarketDataUnavailableError):
        service.add_asset(db_session, "FLKY", provider, _broker())

    assert service.list_assets(db_session, lists=UNIVERSE_LISTS) == []


def test_list_assets_pagination_and_default_order(db_session: Session) -> None:
    # Insert out of order to prove the default sort is ticker asc, not insert order.
    for ticker in ("CCC", "AAA", "DDD", "BBB"):
        service.add_asset(db_session, ticker, _eligible_provider(), _broker())

    # Default order is ticker ascending, bounded page.
    page1 = service.list_assets(db_session, lists=UNIVERSE_LISTS, limit=2, offset=0)
    assert [a.ticker for a in page1] == ["AAA", "BBB"]

    page2 = service.list_assets(db_session, lists=UNIVERSE_LISTS, limit=2, offset=2)
    assert [a.ticker for a in page2] == ["CCC", "DDD"]

    # limit=None returns everything (back-compat with existing callers).
    assert len(service.list_assets(db_session, lists=UNIVERSE_LISTS)) == 4


def test_list_assets_sort_ticker_direction(db_session: Session) -> None:
    for ticker in ("BBB", "AAA", "CCC"):
        service.add_asset(db_session, ticker, _eligible_provider(), _broker())

    asc = service.list_assets(db_session, lists=UNIVERSE_LISTS, sort="ticker", direction="asc")
    assert [a.ticker for a in asc] == ["AAA", "BBB", "CCC"]

    desc = service.list_assets(db_session, lists=UNIVERSE_LISTS, sort="ticker", direction="desc")
    assert [a.ticker for a in desc] == ["CCC", "BBB", "AAA"]


def test_list_assets_sort_by_name(db_session: Session) -> None:
    service.add_asset(db_session, "AAA", _eligible_provider(company_name="Charlie"), _broker())
    service.add_asset(db_session, "BBB", _eligible_provider(company_name="Alpha"), _broker())
    service.add_asset(db_session, "CCC", _eligible_provider(company_name="Bravo"), _broker())

    asc = service.list_assets(db_session, lists=UNIVERSE_LISTS, sort="name", direction="asc")
    assert [a.name for a in asc] == ["Alpha", "Bravo", "Charlie"]

    desc = service.list_assets(db_session, lists=UNIVERSE_LISTS, sort="name", direction="desc")
    assert [a.name for a in desc] == ["Charlie", "Bravo", "Alpha"]


def test_list_assets_sort_by_name_puts_nulls_last(db_session: Session) -> None:
    service.add_asset(db_session, "AAA", _eligible_provider(company_name="Alpha"), _broker())
    service.add_asset(db_session, "BBB", _eligible_provider(company_name="Bravo"), _broker())
    # An asset with no instrument name must sort last regardless of direction.
    db_session.add(
        Asset(
            ticker="ZZZ",
            name=None,
            category=AssetCategory.STOCK.value,
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db_session.commit()

    asc = service.list_assets(db_session, lists=UNIVERSE_LISTS, sort="name", direction="asc")
    assert [a.ticker for a in asc] == ["AAA", "BBB", "ZZZ"]

    desc = service.list_assets(db_session, lists=UNIVERSE_LISTS, sort="name", direction="desc")
    assert [a.ticker for a in desc] == ["BBB", "AAA", "ZZZ"]


def test_list_assets_filter_by_category(db_session: Session) -> None:
    service.add_asset(db_session, "STK", _eligible_provider(quote_type="EQUITY"), _broker())
    service.add_asset(db_session, "BTC", _eligible_provider(quote_type="CRYPTOCURRENCY"), _broker())
    # A legacy ETF row (etf is no longer addable via add_asset, but pre-existing
    # rows must still be filterable). Insert it directly to exercise the filter.
    db_session.add(
        Asset(
            ticker="ETFX",
            name="ETFX",
            category=AssetCategory.ETF.value,
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db_session.commit()

    only_stock = service.list_assets(db_session, lists=UNIVERSE_LISTS, categories=["stock"])
    assert [a.ticker for a in only_stock] == ["STK"]

    stock_or_etf = service.list_assets(db_session, lists=UNIVERSE_LISTS, categories=["stock", "etf"])
    assert sorted(a.ticker for a in stock_or_etf) == ["ETFX", "STK"]

    # Empty/None categories means all.
    assert len(service.list_assets(db_session, lists=UNIVERSE_LISTS, categories=[])) == 3
    assert len(service.list_assets(db_session, lists=UNIVERSE_LISTS, categories=None)) == 3


def test_list_assets_filter_by_sector(db_session: Session) -> None:
    service.add_asset(
        db_session, "BANK", _eligible_provider(sector_key="financial-services"), _broker()
    )
    service.add_asset(db_session, "CHIP", _eligible_provider(sector_key="technology"), _broker())
    service.add_asset(db_session, "DRUG", _eligible_provider(sector_key="healthcare"), _broker())
    # Null-sector asset must never match a positive sector filter.
    service.add_asset(
        db_session, "COIN", _eligible_provider(quote_type="CRYPTOCURRENCY"), _broker()
    )

    only_fin = service.list_assets(db_session, lists=UNIVERSE_LISTS, sectors=["financial-services"])
    assert [a.ticker for a in only_fin] == ["BANK"]

    fin_or_tech = service.list_assets(db_session, lists=UNIVERSE_LISTS, sectors=["financial-services", "technology"])
    assert sorted(a.ticker for a in fin_or_tech) == ["BANK", "CHIP"]

    # Empty/None sectors means all (including the null-sector row).
    assert len(service.list_assets(db_session, lists=UNIVERSE_LISTS, sectors=[])) == 4
    assert len(service.list_assets(db_session, lists=UNIVERSE_LISTS, sectors=None)) == 4
    # A positive sector filter excludes the null-sector row.
    assert all(a.ticker != "COIN" for a in service.list_assets(db_session, lists=UNIVERSE_LISTS, sectors=["technology"]))


def test_list_assets_sector_composes_with_category_and_search(
    db_session: Session,
) -> None:
    service.add_asset(
        db_session,
        "STKF",
        _eligible_provider(
            quote_type="EQUITY",
            company_name="Apex Bank",
            sector_key="financial-services",
        ),
        _broker(),
    )
    service.add_asset(
        db_session,
        "STKT",
        _eligible_provider(
            quote_type="EQUITY",
            company_name="Apex Chips",
            sector_key="technology",
        ),
        _broker(),
    )
    # A legacy ETF row inserted directly (etf is no longer addable) so the
    # category-narrowing assertion still has a non-stock match to exclude.
    db_session.add(
        Asset(
            ticker="ETFF",
            name="Apex Financials ETF",
            category=AssetCategory.ETF.value,
            sector="financial-services",
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db_session.commit()

    # search "apex" matches all three; category=stock narrows to STKF/STKT;
    # sector=financial-services narrows to STKF alone.
    result = service.list_assets(
        db_session, lists=UNIVERSE_LISTS,
        search="apex",
        categories=["stock"],
        sectors=["financial-services"],
    )
    assert [a.ticker for a in result] == ["STKF"]
    assert (
        service.count_assets(
            db_session, lists=UNIVERSE_LISTS,
            search="apex",
            categories=["stock"],
            sectors=["financial-services"],
        )
        == 1
    )


def test_count_assets_matches_category_and_search_compose(
    db_session: Session,
) -> None:
    service.add_asset(
        db_session,
        "STKA",
        _eligible_provider(quote_type="EQUITY", company_name="Apex"),
        _broker(),
    )
    service.add_asset(
        db_session,
        "STKB",
        _eligible_provider(quote_type="EQUITY", company_name="Zenith"),
        _broker(),
    )
    service.add_asset(
        db_session,
        "BTC",
        _eligible_provider(quote_type="CRYPTOCURRENCY", company_name="Apex Coin"),
        _broker(),
    )

    assert service.count_assets(db_session, lists=UNIVERSE_LISTS) == 3
    assert service.count_assets(db_session, lists=UNIVERSE_LISTS, categories=["stock"]) == 2
    assert service.count_assets(db_session, lists=UNIVERSE_LISTS, categories=["fund"]) == 0
    # Search AND category compose: "apex" matches STKA and BTC, category narrows to stock.
    assert service.count_assets(db_session, lists=UNIVERSE_LISTS, search="apex", categories=["stock"]) == 1


def test_list_assets_search_by_ticker_or_name(db_session: Session) -> None:
    service.add_asset(db_session, "TSCO", _eligible_provider(company_name="Tesco PLC"), _broker())
    service.add_asset(db_session, "AAPL", _eligible_provider(company_name="Apple Inc."), _broker())

    by_ticker = service.list_assets(db_session, lists=UNIVERSE_LISTS, search="tsc")
    assert [a.ticker for a in by_ticker] == ["TSCO"]

    by_name = service.list_assets(db_session, lists=UNIVERSE_LISTS, search="apple")
    assert [a.ticker for a in by_name] == ["AAPL"]


def test_count_assets_matches_filter(db_session: Session) -> None:
    for ticker in ("AMZN", "AAPL", "MSFT"):
        service.add_asset(db_session, ticker, _eligible_provider(), _broker())

    assert service.count_assets(db_session, lists=UNIVERSE_LISTS) == 3
    assert service.count_assets(db_session, lists=UNIVERSE_LISTS, search="a") == 2  # AMZN, AAPL
    assert service.count_assets(db_session, lists=UNIVERSE_LISTS, search="zzz") == 0


def test_delete_asset_returns_existence(db_session: Session) -> None:
    asset = service.add_asset(db_session, "DEL", _eligible_provider(), _broker())

    assert service.delete_asset(db_session, asset.id) is True
    assert service.delete_asset(db_session, asset.id) is False


def test_get_asset_detail_unknown_ticker_raises(db_session: Session) -> None:
    with pytest.raises(AssetNotFoundError):
        service.get_asset_detail(db_session, "NOPE", _detail_provider())


def test_get_asset_detail_cache_miss_fetches_and_stores(
    db_session: Session,
) -> None:
    asset = service.add_asset(db_session, "DTL", _eligible_provider(), _broker())
    provider = _detail_provider()

    result = service.get_asset_detail(db_session, "dtl", provider, today=date(2026, 8, 29))

    assert provider.detail_calls == 1
    assert result.asset.id == asset.id
    assert result.snapshot.snapshot_date == date(2026, 8, 29)
    assert result.snapshot.currency == asset.currency
    assert result.snapshot.current_price == 191.0
    assert result.snapshot.previous_close == 188.0
    assert result.snapshot.price_history == [
        {"date": "2024-01-02", "close": 180.0},
        {"date": "2024-01-03", "close": 185.0},
    ]
    assert _count_snapshots(db_session, asset.id) == 1


def test_get_asset_detail_sources_profile_from_asset_and_volumes_from_snapshot(
    db_session: Session,
) -> None:
    # Profile fields are populated on the asset at add time; the snapshot only
    # carries the time-varying volumes.
    asset = service.add_asset(
        db_session,
        "CO",
        _eligible_provider(
            country="United States",
            city="Cupertino",
            employees=164_000,
            website="https://apple.com",
        ),
        _broker(),
    )
    provider = _detail_provider()
    provider._detail = AssetDetailData(
        current_price=191.0,
        previous_close=188.0,
        short_description="A canned description.",
        price_history=[HistoryBar(date=date(2024, 1, 2), close=180.0, volume=1.0)],
        volume=52_140_300,
        avg_volume=58_910_000,
    )
    today = date(2026, 8, 29)

    result = service.get_asset_detail(db_session, "CO", provider, today=today)

    # Profile from the asset.
    assert result.asset.country == "United States"
    assert result.asset.city == "Cupertino"
    assert result.asset.employees == 164_000
    assert result.asset.website == "https://apple.com"
    # Volumes from the snapshot.
    assert result.snapshot.volume == 52_140_300
    assert result.snapshot.avg_volume == 58_910_000

    # Same-day serve returns the stored volumes without re-fetching.
    served = service.get_asset_detail(db_session, "CO", provider, today=today)
    assert provider.detail_calls == 1
    assert served.snapshot.avg_volume == 58_910_000
    assert _count_snapshots(db_session, asset.id) == 1


def test_get_asset_detail_absent_profile_and_volumes_are_none(
    db_session: Session,
) -> None:
    # Provider omits the profile fields at add time and the volumes at fetch
    # time: the asset's profile and the snapshot's volumes are all NULL.
    service.add_asset(db_session, "NULLCO", _eligible_provider(), _broker())
    provider = _detail_provider()

    result = service.get_asset_detail(db_session, "NULLCO", provider, today=date(2026, 8, 29))

    assert result.asset.country is None
    assert result.asset.city is None
    assert result.asset.employees is None
    assert result.asset.website is None
    assert result.snapshot.volume is None
    assert result.snapshot.avg_volume is None


def test_get_asset_detail_cache_hit_does_not_call_provider(
    db_session: Session,
) -> None:
    asset = service.add_asset(db_session, "HIT", _eligible_provider(), _broker())
    provider = _detail_provider()
    today = date(2026, 8, 29)

    service.get_asset_detail(db_session, "HIT", provider, today=today)
    assert provider.detail_calls == 1

    result = service.get_asset_detail(db_session, "HIT", provider, today=today)

    assert provider.detail_calls == 1  # not called again
    assert result.snapshot.snapshot_date == today
    assert _count_snapshots(db_session, asset.id) == 1


def test_get_asset_detail_new_day_fetches_fresh_snapshot(
    db_session: Session,
) -> None:
    asset = service.add_asset(db_session, "DAY", _eligible_provider(), _broker())
    provider = _detail_provider()

    service.get_asset_detail(db_session, "DAY", provider, today=date(2026, 8, 28))
    result = service.get_asset_detail(db_session, "DAY", provider, today=date(2026, 8, 29))

    assert provider.detail_calls == 2
    assert result.snapshot.snapshot_date == date(2026, 8, 29)
    assert _count_snapshots(db_session, asset.id) == 2


def test_get_asset_detail_fetch_fails_no_today_row_raises_and_no_persist(
    db_session: Session,
) -> None:
    asset = service.add_asset(db_session, "ERR", _eligible_provider(), _broker())

    # An older-day snapshot exists but must NOT be served on a fresh-fetch fail.
    ok_provider = _detail_provider()
    service.get_asset_detail(db_session, "ERR", ok_provider, today=date(2026, 8, 27))
    assert _count_snapshots(db_session, asset.id) == 1

    failing = _eligible_provider()
    failing._detail_error = MarketDataUnavailableError("detail down")

    with pytest.raises(MarketDataUnavailableError):
        service.get_asset_detail(db_session, "ERR", failing, today=date(2026, 8, 29))

    # No new row for today; the older row is untouched.
    assert _count_snapshots(db_session, asset.id) == 1
