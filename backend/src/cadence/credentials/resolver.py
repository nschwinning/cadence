"""Builds provider clients from a key set: the only way to get a broker, market data or notifier.

A :class:`KeyResolver` serves one request or job. It decrypts each owner's key set once
and builds clients from it — never from the deployment settings. Asking for a client
whose keys are missing raises :class:`MissingKeysError`, except the notifier, which is
silently a no-op without Pushover keys.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from cadence.backtests.bars import (
    AlpacaHistoricalBars,
    HistoricalBars,
    StubHistoricalBars,
)
from cadence.broker.alpaca import AlpacaBroker
from cadence.broker.base import Broker
from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.credentials import service
from cadence.credentials.constants import Provider
from cadence.credentials.service import PLATFORM, KeySet, Owner
from cadence.notify.base import Notifier
from cadence.notify.null import NullNotifier
from cadence.notify.pushover import PushoverNotifier
from cadence.strategy_bots.market_data import MarketData, RestMarketData, StubMarketData


# Factories ---------------------------------------------------------------------------
def broker_for(keys: KeySet) -> Broker:
    """The broker for a key set (a fresh mock account under the Alpaca stub)."""
    keys.require(Provider.ALPACA)
    if settings.ALPACA_STUB:
        return StubBroker()
    assert keys.alpaca is not None
    return AlpacaBroker(
        api_key=keys.alpaca.key_id,
        secret_key=keys.alpaca.secret,
        paper=settings.ALPACA_PAPER,
    )


def market_data_for(keys: KeySet) -> MarketData:
    """The bar source for a key set (offline under the Alpaca stub)."""
    keys.require(Provider.ALPACA)
    if settings.ALPACA_STUB:
        return StubMarketData()
    assert keys.alpaca is not None
    return RestMarketData(api_key=keys.alpaca.key_id, secret_key=keys.alpaca.secret)


def historical_bars_for(keys: KeySet) -> HistoricalBars:
    """The source of past bars for a key set (offline under the Alpaca stub)."""
    keys.require(Provider.ALPACA)
    if settings.ALPACA_STUB:
        return StubHistoricalBars()
    assert keys.alpaca is not None
    return AlpacaHistoricalBars(api_key=keys.alpaca.key_id, secret_key=keys.alpaca.secret)


def notifier_for(keys: KeySet) -> Notifier:
    """Pushover with the set's keys, or a no-op when it has none."""
    if keys.pushover is None:
        return NullNotifier()
    return PushoverNotifier(user=keys.pushover.user, token=keys.pushover.token)


class KeyResolver:
    """Key sets and clients for the owners one request or job works for."""

    def __init__(
        self,
        db: Session,
        *,
        broker_factory: Callable[[KeySet], Broker] = broker_for,
        market_data_factory: Callable[[KeySet], MarketData] = market_data_for,
        notifier_factory: Callable[[KeySet], Notifier] = notifier_for,
    ) -> None:
        self._db = db
        self._broker_factory = broker_factory
        self._market_data_factory = market_data_factory
        self._notifier_factory = notifier_factory
        self._cache: dict[Owner, KeySet] = {}

    def keys(self, owner: Owner) -> KeySet:
        """The decrypted key set of ``owner`` (a user id, or ``PLATFORM``)."""
        if owner not in self._cache:
            self._cache[owner] = service.key_set(self._db, owner)
        return self._cache[owner]

    def platform(self) -> KeySet:
        return self.keys(PLATFORM)

    def broker(self, owner: Owner) -> Broker:
        return self._broker_factory(self.keys(owner))

    def market_data(self, owner: Owner) -> MarketData:
        return self._market_data_factory(self.keys(owner))

    def notifier(self, owner: Owner) -> Notifier:
        return self._notifier_factory(self.keys(owner))
