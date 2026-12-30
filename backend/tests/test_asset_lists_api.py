"""Adding, listing, pinning, evaluating and deleting assets per universe and watchlist."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.asset_list_fixtures import entry_in, lists_in, mark
from tests.backtest_fixtures import add_stock
from tests.fakes import FakeUniverseEvaluationAgent
from tests.test_assets_api import _eligible_provider, _use_provider
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401
from tests.test_strategy_bots_service import _add_asset, _create

from cadence.api.app import app
from cadence.api.routers.assets import get_universe_evaluation_agent
from cadence.assets.category import UniverseKey
from cadence.assets.errors import AssetEvaluationUnavailableError
from cadence.assets.models import Asset, AssetUniverseEvaluation
from cadence.platform_settings.service import set_universe_target

ASSETS_URL = "/api/v1/assets"
EVALUATION_URL = f"{ASSETS_URL}/universe-evaluation"
MIDCAP = {"universe": "sp_midcap_400"}
CRYPTO = {"universe": "crypto"}


def _asset(session: Session, ticker: str) -> Asset:
    return session.scalars(select(Asset).where(Asset.ticker == ticker)).one()


def _add(client: TestClient, ticker: str, **options: str) -> int:
    return client.post(ASSETS_URL, json={"ticker": ticker, **options}).status_code


def _listed(client: TestClient, **filters: str) -> list[str]:
    body = client.get(ASSETS_URL, params=filters).json()
    assert body["total"] == len(body["items"])
    return [item["ticker"] for item in body["items"]]


# --- Adding by hand -----------------------------------------------------------------


def test_stock_is_added_to_the_named_universe_only(client: TestClient, db_session: Session) -> None:
    _use_provider(_eligible_provider())

    created = client.post(ASSETS_URL, json={"ticker": "MID", **MIDCAP})

    assert created.status_code == 201
    assert [entry["list"] for entry in created.json()["lists"]] == ["sp_midcap_400"]
    assert lists_in(db_session, "MID") == {"sp_midcap_400"}


def test_stock_without_a_named_universe_joins_the_sp500(
    client: TestClient, db_session: Session
) -> None:
    _use_provider(_eligible_provider())

    assert _add(client, "BIG") == 201
    assert lists_in(db_session, "BIG") == {"sp500"}


def test_watchlist_stock_joins_the_midcap_universe_as_the_same_record(
    client: TestClient, db_session: Session
) -> None:
    add_stock(db_session, "SMALL", "watchlist")
    stored_id = _asset(db_session, "SMALL").id
    _use_provider(_eligible_provider())

    created = client.post(ASSETS_URL, json={"ticker": "SMALL", **MIDCAP})

    assert (created.status_code, created.json()["id"]) == (201, stored_id)
    assert lists_in(db_session, "SMALL") == {"sp_midcap_400", "watchlist"}
    assert _listed(client, search="SMALL", list="watchlist") == ["SMALL"]


@pytest.mark.parametrize(
    ("ticker", "universe"),
    [("LARGE", "sp500"), ("BTC-USD", "crypto"), ("SMALL", "sp500"), ("LEAVE", "sp500")],
    ids=["already in the universe", "crypto", "watchlist stock for the S&P 500", "being removed"],
)
def test_duplicate_is_409_and_changes_nothing(
    client: TestClient, db_session: Session, ticker: str, universe: str
) -> None:
    add_stock(db_session, "LARGE")
    add_stock(db_session, "SMALL", "watchlist")
    add_stock(db_session, "LEAVE")
    mark(db_session, "LEAVE")
    _add_asset(db_session, "BTC-USD", category="crypto")
    before = lists_in(db_session, ticker)
    _use_provider(_eligible_provider("CRYPTOCURRENCY" if ticker == "BTC-USD" else "EQUITY"))

    assert _add(client, ticker, universe=universe) == 409
    assert lists_in(db_session, ticker) == before


def test_added_crypto_belongs_to_the_crypto_universe_only(
    client: TestClient, db_session: Session
) -> None:
    _use_provider(_eligible_provider("CRYPTOCURRENCY"))

    assert _add(client, "BTC-USD", **CRYPTO) == 201
    assert lists_in(db_session, "BTC-USD") == {"crypto"}
    assert _listed(client, list="sp500") == _listed(client, list="sp_midcap_400") == []


@pytest.mark.parametrize(
    ("quote_type", "options", "reason"),
    [
        ("CRYPTOCURRENCY", {}, "Crypto universe"),
        ("CRYPTOCURRENCY", {"universe": "sp500"}, "Crypto universe"),
        ("CRYPTOCURRENCY", MIDCAP, "Crypto universe"),
        ("EQUITY", CRYPTO, "stock universe"),
    ],
)
def test_ticker_that_does_not_fit_the_universe_is_refused_with_the_right_one(
    client: TestClient,
    db_session: Session,
    quote_type: str,
    options: dict[str, str],
    reason: str,
) -> None:
    _use_provider(_eligible_provider(quote_type))

    refused = client.post(ASSETS_URL, json={"ticker": "NEW", **options})

    assert refused.status_code == 422
    assert reason in refused.json()["detail"]
    assert db_session.scalars(select(Asset)).all() == []


def test_stock_is_pinned_only_in_a_universe_with_a_target(
    client: TestClient, db_session: Session
) -> None:
    set_universe_target(db_session, UniverseKey.SP_MIDCAP_400, 100, updated_by=None)
    _use_provider(_eligible_provider())

    _add(client, "AAA", **MIDCAP)
    _add(client, "AAA", universe="sp500")

    assert entry_in(db_session, "AAA", "sp_midcap_400").is_pinned
    assert not entry_in(db_session, "AAA", "sp500").is_pinned


# --- Listing ------------------------------------------------------------------------


def test_listing_by_universe_watchlist_or_all_universes(
    client: TestClient, db_session: Session
) -> None:
    add_stock(db_session, "LARGE")
    add_stock(db_session, "MID", "sp_midcap_400")
    add_stock(db_session, "BOTH", "sp500", "sp_midcap_400")
    add_stock(db_session, "WATCH", "watchlist")
    add_stock(db_session, "MIDWATCH", "sp_midcap_400", "watchlist")
    _add_asset(db_session, "BTC-USD", category="crypto")

    assert _listed(client, list="sp500") == ["BOTH", "LARGE"]
    assert _listed(client, list="sp_midcap_400") == ["BOTH", "MID", "MIDWATCH"]
    assert _listed(client, list="crypto") == ["BTC-USD"]
    assert _listed(client, list="watchlist") == ["MIDWATCH", "WATCH"]
    assert _listed(client) == ["BOTH", "BTC-USD", "LARGE", "MID", "MIDWATCH"]
    item = client.get(ASSETS_URL, params={"list": "watchlist"}).json()["items"][0]
    assert [entry["list"] for entry in item["lists"]] == ["sp_midcap_400", "watchlist"]


# --- Deleting -----------------------------------------------------------------------


def test_stock_taken_off_one_list_stays_in_the_other(
    client: TestClient, db_session: Session
) -> None:
    add_stock(db_session, "BOTH", "sp_midcap_400", "watchlist")
    url = f"{ASSETS_URL}/{_asset(db_session, 'BOTH').id}"

    assert client.delete(url, params={"list": "sp500"}).status_code == 404
    assert lists_in(db_session, "BOTH") == {"sp_midcap_400", "watchlist"}

    assert client.delete(url, params={"list": "watchlist"}).status_code == 204
    assert lists_in(db_session, "BOTH") == {"sp_midcap_400"}

    assert client.delete(url, params={"list": "sp_midcap_400"}).status_code == 204
    assert db_session.scalars(select(Asset)).all() == []


def test_crypto_taken_off_its_universe_is_deleted(client: TestClient, db_session: Session) -> None:
    url = f"{ASSETS_URL}/{_add_asset(db_session, 'BTC-USD', category='crypto').id}"

    assert client.delete(url, params={"list": "sp500"}).status_code == 404
    assert client.delete(url, params={"list": "crypto"}).status_code == 204
    assert db_session.scalars(select(Asset)).all() == []


def test_deleting_without_a_list_deletes_the_asset_from_every_list(
    client: TestClient, db_session: Session
) -> None:
    add_stock(db_session, "BOTH", "sp500", "sp_midcap_400")
    url = f"{ASSETS_URL}/{_asset(db_session, 'BOTH').id}"

    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404
    assert _listed(client) == []


def test_asset_of_a_bot_can_be_deleted_and_the_bot_stays(
    client: TestClient, db_session: Session
) -> None:
    add_stock(db_session, "AAPL")
    bot = _create(db_session, tickers=["AAPL"])

    response = client.delete(f"{ASSETS_URL}/{_asset(db_session, 'AAPL').id}")

    assert response.status_code == 204
    read = client.get(f"/api/v1/bots/sessions/{bot.id}").json()
    symbols = [symbol["ticker"] for symbol in read["symbols"]]
    assert (symbols, read["status"]) == (["AAPL"], bot.status)


# --- Pinning ------------------------------------------------------------------------


def test_pin_counts_for_one_universe_only(client: TestClient, db_session: Session) -> None:
    add_stock(db_session, "BOTH", "sp500", "sp_midcap_400")
    url = f"{ASSETS_URL}/{_asset(db_session, 'BOTH').id}/pin"

    pinned = client.put(url, json={**MIDCAP, "is_pinned": True})

    assert pinned.status_code == 200
    assert {entry["list"]: entry["is_pinned"] for entry in pinned.json()["lists"]} == {
        "sp500": False,
        "sp_midcap_400": True,
    }


def test_pin_is_refused_outside_the_universe_for_crypto_and_during_a_removal(
    client: TestClient, db_session: Session
) -> None:
    add_stock(db_session, "LARGE", "sp500", "watchlist")
    add_stock(db_session, "LEAVE", "sp_midcap_400")
    mark(db_session, "LEAVE", asset_list="sp_midcap_400")
    _add_asset(db_session, "BTC-USD", category="crypto")

    statuses = {
        ticker: client.put(
            f"{ASSETS_URL}/{_asset(db_session, ticker).id}/pin", json={**MIDCAP, "is_pinned": True}
        ).status_code
        for ticker in ("LARGE", "BTC-USD", "LEAVE")
    }

    assert statuses == {"LARGE": 422, "BTC-USD": 422, "LEAVE": 409}
    assert not entry_in(db_session, "LEAVE", "sp_midcap_400").is_pinned


def test_only_admins_pin_a_stock(
    client: TestClient, db_session: Session, auth_on: None  # noqa: F811
) -> None:
    add_stock(db_session, "MID", "sp_midcap_400")
    url = f"{ASSETS_URL}/{_asset(db_session, 'MID').id}/pin"
    request = {**MIDCAP, "is_pinned": True}

    assert client.put(url, json=request, headers=_bearer(_token("trader"))).status_code == 403
    assert client.put(url, json=request, headers=_bearer(_token("admin"))).status_code == 200


# --- Evaluation ---------------------------------------------------------------------


@pytest.fixture
def agent() -> Iterator[FakeUniverseEvaluationAgent]:
    agent = FakeUniverseEvaluationAgent()
    app.dependency_overrides[get_universe_evaluation_agent] = lambda: agent
    yield agent
    app.dependency_overrides.pop(get_universe_evaluation_agent, None)


def test_each_universe_has_its_own_evaluation(
    client: TestClient, db_session: Session, agent: FakeUniverseEvaluationAgent
) -> None:
    add_stock(db_session, "LARGE")
    add_stock(db_session, "MID", "sp_midcap_400")
    first = client.get(EVALUATION_URL).json()["evaluation"]
    client.get(EVALUATION_URL, params=MIDCAP)

    add_stock(db_session, "MID2", "sp_midcap_400")

    assert [(call.name, call.index) for call in agent.evaluate_calls] == [
        ("S&P 500", "S&P 500"),
        ("S&P MidCap 400", "S&P MidCap 400"),
    ]
    assert client.get(EVALUATION_URL).json()["evaluation"] == first
    assert client.get(EVALUATION_URL, params=MIDCAP).json()["evaluation"]["outdated"] is True

    refreshed = client.post(f"{EVALUATION_URL}/refresh", params=MIDCAP).json()["evaluation"]
    assert refreshed["outdated"] is False
    assert client.get(EVALUATION_URL).json()["evaluation"] == first
    stored = db_session.scalars(select(AssetUniverseEvaluation.universe)).all()
    assert sorted(stored) == ["sp500", "sp_midcap_400"]


def test_stock_leaving_one_universe_makes_only_that_evaluation_outdated(
    client: TestClient, db_session: Session, agent: FakeUniverseEvaluationAgent
) -> None:
    for ticker in ("AAA", "BBB"):
        add_stock(db_session, ticker, "sp500", "sp_midcap_400")
    client.get(EVALUATION_URL)
    client.get(EVALUATION_URL, params=MIDCAP)

    url = f"{ASSETS_URL}/{_asset(db_session, 'AAA').id}"
    assert client.delete(url, params={"list": "sp_midcap_400"}).status_code == 204

    assert client.get(EVALUATION_URL).json()["evaluation"]["outdated"] is False
    assert client.get(EVALUATION_URL, params=MIDCAP).json()["evaluation"]["outdated"] is True


def test_evaluation_of_a_universe_without_stocks_is_409_without_an_ai_call(
    client: TestClient, db_session: Session, agent: FakeUniverseEvaluationAgent
) -> None:
    add_stock(db_session, "LARGE")
    _add_asset(db_session, "BTC-USD", category="crypto")

    refused = client.post(f"{EVALUATION_URL}/refresh", params=MIDCAP)

    assert refused.status_code == 409
    assert "S&P MidCap 400" in refused.json()["detail"]
    assert client.get(EVALUATION_URL, params=MIDCAP).json()["evaluation"] is None
    assert agent.evaluate_calls == []
    assert db_session.scalars(select(AssetUniverseEvaluation)).all() == []


def test_crypto_universe_has_its_own_evaluation_without_an_index(
    client: TestClient, db_session: Session, agent: FakeUniverseEvaluationAgent
) -> None:
    add_stock(db_session, "LARGE")
    stocks = client.get(EVALUATION_URL).json()["evaluation"]
    refused = client.post(f"{EVALUATION_URL}/refresh", params=CRYPTO)
    assert (refused.status_code, len(agent.evaluate_calls)) == (409, 1)
    assert "Crypto" in refused.json()["detail"]

    _add_asset(db_session, "BTC-USD", category="crypto")
    crypto = client.get(EVALUATION_URL, params=CRYPTO).json()["evaluation"]

    assert crypto["outdated"] is False
    call = agent.evaluate_calls[-1]
    assert (call.name, call.index, call.total) == ("Crypto", None, 1)
    assert client.get(EVALUATION_URL).json()["evaluation"] == stocks


def test_failed_evaluation_keeps_the_stored_ones(
    client: TestClient, db_session: Session, agent: FakeUniverseEvaluationAgent
) -> None:
    add_stock(db_session, "BOTH", "sp500", "sp_midcap_400")
    first = client.get(EVALUATION_URL).json()
    failing = FakeUniverseEvaluationAgent(error=AssetEvaluationUnavailableError("no answer"))
    app.dependency_overrides[get_universe_evaluation_agent] = lambda: failing

    assert client.post(f"{EVALUATION_URL}/refresh", params=MIDCAP).status_code == 502
    assert client.get(EVALUATION_URL).json() == first
