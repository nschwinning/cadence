"""Scheduled jobs that work per owner: each owner's part runs on that owner's keys.

A job groups its work by owner and asks :class:`OwnerJobs` for each owner's clients.
An owner without the keys the work needs is skipped and recorded (owner and reason);
the other owners' work continues.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from cadence.broker.base import Broker
from cadence.credentials.constants import Provider
from cadence.credentials.errors import MissingKeysError
from cadence.credentials.resolver import KeyResolver
from cadence.credentials.service import KeySet
from cadence.notify.base import Notifier
from cadence.strategy_bots.market_data import MarketData


@dataclass(frozen=True)
class SkippedOwner:
    """An owner whose part of a job was not run, and why."""

    owner_id: uuid.UUID
    reason: str


@dataclass
class OwnerClients:
    """One owner's key set and the clients built from it."""

    owner: uuid.UUID
    keys: KeySet
    broker: Broker
    notifier: Notifier
    _market_data: Callable[[], MarketData]

    def market_data(self) -> MarketData:
        return self._market_data()


@dataclass
class OwnerJobs:
    """Per-owner clients for one job run, plus the owners it had to skip."""

    resolver: KeyResolver
    skipped: list[SkippedOwner] = field(default_factory=list)
    _clients: dict[uuid.UUID, OwnerClients | None] = field(default_factory=dict)

    def clients(self, owner: uuid.UUID) -> OwnerClients | None:
        """The owner's clients, or ``None`` (recorded as skipped) without Alpaca keys."""
        if owner not in self._clients:
            try:
                keys = self.resolver.keys(owner)
                keys.require(Provider.ALPACA)
                self._clients[owner] = OwnerClients(
                    owner=owner,
                    keys=keys,
                    broker=self.resolver.broker(owner),
                    notifier=self.resolver.notifier(owner),
                    _market_data=lambda: self.resolver.market_data(owner),
                )
            except MissingKeysError as exc:
                self.skip(owner, str(exc))
                self._clients[owner] = None
        return self._clients[owner]

    def skip(self, owner: uuid.UUID, reason: str) -> None:
        """Record that (part of) an owner's work was not run."""
        entry = SkippedOwner(owner_id=owner, reason=reason)
        if entry not in self.skipped:
            self.skipped.append(entry)
