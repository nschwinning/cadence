"""Brokerage abstraction.

The rest of the app depends only on the :class:`Broker` protocol; concrete
network access lives in :class:`AlpacaBroker`, and :class:`StubBroker` provides a
deterministic offline implementation. :func:`cadence.credentials.resolver.broker_for`
selects between them for a user's (or the platform's) stored Alpaca keys.
"""

from __future__ import annotations

from cadence.broker.alpaca import AlpacaBroker
from cadence.broker.base import (
    Broker,
    BrokerError,
    ConnectionError,
    OrderError,
)
from cadence.broker.models import (
    AccountInfo,
    AssetClass,
    BrokerAsset,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    Quote,
    TimeInForce,
    Trade,
)
from cadence.broker.stub import StubBroker

__all__ = [
    "AccountInfo",
    "AlpacaBroker",
    "AssetClass",
    "Broker",
    "BrokerAsset",
    "BrokerError",
    "ConnectionError",
    "Order",
    "OrderError",
    "OrderSide",
    "OrderStatus",
    "OrderType",
    "Position",
    "Quote",
    "StubBroker",
    "TimeInForce",
    "Trade",
]
