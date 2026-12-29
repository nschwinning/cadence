"""A bot keeps trading its stocks after one of them was deleted from the universe."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from tests.test_strategy_bots_service import (
    _NOW,
    _add_asset,
    _add_position,
    _create,
    _OpenableBroker,
    _PerSymbolMarketData,
    _up_cross,
)

from cadence.assets.models import Asset
from cadence.assets.service import delete_asset
from cadence.broker.stub import StubBroker
from cadence.orders.gateway import OrderGateway
from cadence.orders.models import OrderOwnerKind
from cadence.orders.reconcile import reconcile_orders
from cadence.strategy_bots import service
from cadence.strategy_bots.models import BotPosition, BotSession


def _price(broker: StubBroker, ticker: str) -> float:
    price = broker.get_quote(ticker).last
    assert price is not None
    return price


def _tick(db: Session, broker: StubBroker, closes: list[float]) -> None:
    service.run_tick(
        db, broker=broker, market_data=_PerSymbolMarketData({"AAPL": closes}), now=_NOW
    )


def _delete(db: Session, asset: Asset) -> None:
    assert delete_asset(db, asset.id)
    db.expire_all()


def test_bot_exits_a_deleted_stock_by_its_own_rules(db_session: Session) -> None:
    asset = _add_asset(db_session)
    bot = _create(db_session, take_profit_pct=0.05, drawdown_stop_pct=0.99)
    broker = _OpenableBroker()
    price = _price(broker, "AAPL")
    broker.buy(symbol="AAPL", quantity=10.0)
    _add_position(db_session, bot, "AAPL", 10.0, price * 0.5)

    _delete(db_session, asset)
    assert [position.quantity for position in bot.positions] == [10.0]
    assert bot.status == "active"

    _tick(db_session, broker, [price] * 5)
    assert bot.is_flat
    assert any(trade.reason == "take_profit" for trade in bot.trades)


def test_bot_buys_a_deleted_stock_when_its_strategy_says_so(db_session: Session) -> None:
    asset = _add_asset(db_session)
    bot = _create(db_session)
    broker = _OpenableBroker()
    _delete(db_session, asset)

    _tick(db_session, broker, _up_cross(_price(broker, "AAPL")))

    assert [(position.ticker, position.asset_id) for position in bot.positions] == [("AAPL", None)]


def test_order_filled_after_the_deletion_is_booked(db_session: Session) -> None:
    asset = _add_asset(db_session)
    bot = _create(db_session)
    broker = StubBroker()
    OrderGateway(broker, owner_kind=OrderOwnerKind.BOT, owner_id=bot.id).buy(
        "AAPL", 5, purpose="entry", context={"asset_id": asset.id}
    )
    _delete(db_session, asset)

    reconcile_orders(db_session, broker, now=_NOW + timedelta(days=3650))

    db_session.refresh(bot)
    assert [(position.ticker, position.quantity) for position in bot.positions] == [("AAPL", 5)]


def test_stock_added_again_gives_the_bot_no_second_position(db_session: Session) -> None:
    asset = _add_asset(db_session)
    bot = _create(db_session, take_profit_pct=0.9, stop_loss_pct=0.9, drawdown_stop_pct=0.99)
    broker = _OpenableBroker()
    price = _price(broker, "AAPL")
    _tick(db_session, broker, _up_cross(price))
    _delete(db_session, asset)
    added_again = _add_asset(db_session)

    _tick(db_session, broker, _up_cross(price))

    assert len(bot.positions) == 1
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            BotPosition(
                bot_session_id=bot.id,
                asset_id=added_again.id,
                ticker="AAPL",
                alpaca_symbol="AAPL",
                quantity=1.0,
                avg_price=price,
                opened_at=_NOW,
            )
        )


@pytest.mark.parametrize("is_stopped", [False, True])
def test_asset_of_a_bot_can_be_deleted(
    client: TestClient, db_session: Session, is_stopped: bool
) -> None:
    asset = _add_asset(db_session)
    bot_id = _create(db_session).id
    if is_stopped:
        service.stop_bot_session(db_session, bot_id)

    assert client.delete(f"/api/v1/assets/{asset.id}").status_code == 204

    db_session.expire_all()
    bot = db_session.get(BotSession, bot_id)
    assert bot is not None
    assert [symbol.ticker for symbol in bot.symbols] == ["AAPL"]
    assert client.get(f"/api/v1/bots/sessions/{bot_id}").status_code == 200
