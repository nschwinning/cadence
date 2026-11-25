"""Route dependencies that hand out provider clients built from stored keys.

``get_broker`` / ``get_market_data`` / ``get_notifier`` use the **signed-in user's**
keys (the legacy owner's for cron routes and when auth is disabled); the session
variants use the **session owner's** keys, so an admin reading another user's session
reads it through that user's account; ``get_platform_broker`` uses the platform key
set (shared jobs). Action variants raise ``MissingKeysError`` (→ 409) without keys;
read variants degrade to an :class:`UnavailableBroker`. Tests override
:func:`get_key_resolver` with per-owner fakes.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Annotated, Any, cast

from fastapi import Depends
from sqlalchemy.orm import Session

from cadence.accounts.service import Account, CurrentAccount
from cadence.api.ownership import session_owner
from cadence.broker.base import Broker
from cadence.broker.base import ConnectionError as BrokerConnectionError
from cadence.credentials.errors import MissingKeysError
from cadence.credentials.resolver import KeyResolver
from cadence.credentials.service import PLATFORM
from cadence.database import get_db
from cadence.environment import MISSING_KEYS_REASON
from cadence.notify.base import Notifier
from cadence.strategy_bots.market_data import MarketData


def get_key_resolver(db: Annotated[Session, Depends(get_db)]) -> KeyResolver:
    """A resolver for this request's key sets."""
    return KeyResolver(db)


KeyResolverDep = Annotated[KeyResolver, Depends(get_key_resolver)]


def get_broker(resolver: KeyResolverDep, account: CurrentAccount) -> Broker:
    """The signed-in user's broker (``MissingKeysError`` without Alpaca keys)."""
    return resolver.broker(account.user_id)


def get_market_data(resolver: KeyResolverDep, account: CurrentAccount) -> MarketData:
    """The signed-in user's market-bar source."""
    return resolver.market_data(account.user_id)


def get_notifier(resolver: KeyResolverDep, account: CurrentAccount) -> Notifier:
    """The signed-in user's notifier (a no-op without Pushover keys)."""
    return resolver.notifier(account.user_id)


def get_platform_broker(resolver: KeyResolverDep) -> Broker:
    """The platform key set's broker, for shared jobs (asset lookups, recommendations)."""
    return resolver.broker(PLATFORM)


class UnavailableBroker:
    """Stands in for a broker that cannot be built because its owner has no keys.

    Every call fails as a broker connection error, so best-effort reads (live
    valuation, the market clock) fall back exactly as for an unreachable broker.
    """

    def __init__(self, reason: str) -> None:
        self._reason = reason

    def __getattr__(self, name: str) -> Callable[..., Any]:
        def _unavailable(*args: Any, **kwargs: Any) -> Any:
            raise BrokerConnectionError(self._reason)

        return _unavailable


def read_broker(resolver: KeyResolver, owner: uuid.UUID) -> Broker:
    """The owner's broker for reads, or an :class:`UnavailableBroker` without keys."""
    try:
        return resolver.broker(owner)
    except MissingKeysError:
        return cast("Broker", UnavailableBroker(MISSING_KEYS_REASON))


def _session_owner(db: Session, session_id: uuid.UUID, account: Account) -> uuid.UUID:
    # A missing session falls back to the caller; the route then answers its own 404.
    return session_owner(db, session_id) or account.user_id


def get_session_broker(
    session_id: uuid.UUID,
    resolver: KeyResolverDep,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
) -> Broker:
    """The session owner's broker, for actions (``MissingKeysError`` without keys)."""
    return resolver.broker(_session_owner(db, session_id, account))


def get_session_read_broker(
    session_id: uuid.UUID,
    resolver: KeyResolverDep,
    account: CurrentAccount,
    db: Annotated[Session, Depends(get_db)],
) -> Broker:
    """The session owner's broker for reads (degrades without keys)."""
    return read_broker(resolver, _session_owner(db, session_id, account))


def get_caller_read_broker(resolver: KeyResolverDep, account: CurrentAccount) -> Broker:
    """The signed-in user's broker for reads (degrades without keys)."""
    return read_broker(resolver, account.user_id)
