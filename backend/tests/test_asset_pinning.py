"""Pinning universe stocks, by hand and when they are added while a target is set."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.backtest_fixtures import add_stock
from tests.test_assets_api import _eligible_provider, _use_provider
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401

from cadence.assets.models import Asset
from cadence.platform_settings.service import set_universe_target


def _asset(db: Session, ticker: str = "ASML", **options: str) -> Asset:
    add_stock(db, ticker, **options)  # type: ignore[arg-type]
    return db.scalars(select(Asset).where(Asset.ticker == ticker)).one()


def _pin_url(asset: Asset) -> str:
    return f"/api/v1/assets/{asset.id}/pin"


@pytest.mark.parametrize("target", [None, 130])
def test_admin_pins_and_unpins_a_stock(
    client: TestClient, db_session: Session, target: int | None
) -> None:
    set_universe_target(db_session, target, updated_by=None)
    asset = _asset(db_session)
    assert not asset.is_pinned

    assert client.put(_pin_url(asset), json={"is_pinned": True}).json()["is_pinned"] is True
    [listed] = client.get("/api/v1/assets").json()["items"]
    assert listed["is_pinned"] is True

    assert client.put(_pin_url(asset), json={"is_pinned": False}).json()["is_pinned"] is False


@pytest.mark.parametrize(
    ("target", "quote_type", "is_pinned"),
    [(130, "EQUITY", True), (None, "EQUITY", False), (130, "CRYPTOCURRENCY", False)],
)
def test_stock_added_by_hand_is_pinned_while_a_target_is_set(
    client: TestClient,
    db_session: Session,
    target: int | None,
    quote_type: str,
    is_pinned: bool,
) -> None:
    set_universe_target(db_session, target, updated_by=None)
    _use_provider(_eligible_provider(quote_type=quote_type))

    response = client.post("/api/v1/assets", json={"ticker": "AAPL"})

    assert response.status_code == 201
    assert response.json()["is_pinned"] is is_pinned


def test_stock_being_removed_cannot_be_pinned(client: TestClient, db_session: Session) -> None:
    asset = _asset(db_session)
    asset.removal_requested_at = datetime(2026, 3, 2, tzinfo=UTC)
    db_session.flush()

    assert client.put(_pin_url(asset), json={"is_pinned": True}).status_code == 409
    assert not asset.is_pinned


@pytest.mark.parametrize("kind", ["watchlist", "crypto"])
def test_only_universe_stocks_can_be_pinned(
    client: TestClient, db_session: Session, kind: str
) -> None:
    asset = _asset(db_session)
    if kind == "crypto":
        asset.category = "crypto"
    else:
        asset.membership = "watchlist"
    db_session.flush()

    assert client.put(_pin_url(asset), json={"is_pinned": True}).status_code == 422


def test_unknown_asset_is_404(client: TestClient) -> None:
    assert client.put("/api/v1/assets/99999999/pin", json={"is_pinned": True}).status_code == 404


def test_only_admins_pin(
    client: TestClient, db_session: Session, auth_on: None  # noqa: F811
) -> None:
    asset = _asset(db_session)

    response = client.put(
        _pin_url(asset), json={"is_pinned": True}, headers=_bearer(_token("trader"))
    )

    assert response.status_code == 403
    assert not asset.is_pinned
