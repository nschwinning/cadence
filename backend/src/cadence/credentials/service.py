"""Key sets: storing, reading (masked or decrypted) and removing provider keys.

A key set is a user's (``owner`` = their user id) or the platform's (``owner`` =
:data:`PLATFORM`, i.e. ``None``). Secret values are only ever held decrypted in a
:class:`KeySet` for the duration of one request or job; the readable view
(:class:`EntryView`) carries the last four characters of the main key and nothing else.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from cadence.bot_orchestrator.constants import OrchestratorStatus
from cadence.bot_orchestrator.models import BotOrchestrator
from cadence.config import settings
from cadence.credentials.constants import Provider, SearchProvider, VerifyStatus
from cadence.credentials.crypto import decrypt, encrypt
from cadence.credentials.errors import (
    InvalidKeyPayloadError,
    KeyChangeBlockedError,
    KeyRejectedError,
    MissingKeysError,
)
from cadence.credentials.models import CredentialEntry
from cadence.credentials.verify import Verifier, default_verifier
from cadence.orders.models import BrokerOrder
from cadence.paper_trading.models import PaperTradingSession, SessionPosition
from cadence.portfolios.models import Portfolio
from cadence.strategy_bots.constants import BotSessionStatus
from cadence.strategy_bots.models import BotPosition, BotSession

#: Shorter keys get no last-four hint (it would reveal too much of them).
_MIN_HINT_LENGTH = 12

#: The platform key set's owner.
PLATFORM: None = None

Owner = uuid.UUID | None

#: Fields each provider's entry needs; the first is the "main key" whose last four
#: characters are shown.
_FIELDS: dict[Provider, tuple[str, ...]] = {
    Provider.ALPACA: ("key_id", "secret"),
    Provider.OPENAI: ("api_key",),
    Provider.ANTHROPIC: ("api_key",),
    Provider.WEB_SEARCH: ("api_key",),
    Provider.PUSHOVER: ("user", "token"),
}


# Decrypted key set ----------------------------------------------------------------
@dataclass(frozen=True)
class AlpacaKeys:
    key_id: str = field(repr=False)
    secret: str = field(repr=False)


@dataclass(frozen=True)
class ApiKey:
    api_key: str = field(repr=False)


@dataclass(frozen=True)
class WebSearchKey:
    provider: SearchProvider
    api_key: str = field(repr=False)


@dataclass(frozen=True)
class PushoverKeys:
    user: str = field(repr=False)
    token: str = field(repr=False)


@dataclass(frozen=True)
class KeySet:
    """One key set, decrypted. ``owner`` is a user id, or ``None`` for the platform."""

    owner: Owner = None
    alpaca: AlpacaKeys | None = None
    openai: ApiKey | None = None
    anthropic: ApiKey | None = None
    web_search: WebSearchKey | None = None
    pushover: PushoverKeys | None = None

    @property
    def is_platform(self) -> bool:
        return self.owner is None

    @property
    def account(self) -> str:
        """Spend-log account label: the owner's id, or ``platform``."""
        return "platform" if self.owner is None else str(self.owner)

    def has(self, provider: Provider) -> bool:
        if provider is Provider.ALPACA and settings.ALPACA_STUB:
            # The mocked brokerage needs no keys: every user has their own mock account.
            return True
        return getattr(self, provider.value) is not None

    def require(self, *providers: Provider) -> None:
        """Raise :class:`MissingKeysError` naming every provider this set lacks."""
        missing = [provider for provider in providers if not self.has(provider)]
        if missing:
            raise MissingKeysError(missing, platform=self.is_platform)


def _from_payload(provider: Provider, entry: CredentialEntry, data: dict[str, Any]) -> Any:
    if provider is Provider.ALPACA:
        return AlpacaKeys(key_id=data["key_id"], secret=data["secret"])
    if provider is Provider.WEB_SEARCH:
        return WebSearchKey(
            provider=SearchProvider(entry.search_provider or SearchProvider.SERPAPI),
            api_key=data["api_key"],
        )
    if provider is Provider.PUSHOVER:
        return PushoverKeys(user=data["user"], token=data["token"])
    return ApiKey(api_key=data["api_key"])


def _entries(db: Session, owner: Owner) -> list[CredentialEntry]:
    condition = (
        CredentialEntry.owner_user_id.is_(None)
        if owner is None
        else CredentialEntry.owner_user_id == owner
    )
    return list(db.execute(select(CredentialEntry).where(condition)).scalars())


def key_set(db: Session, owner: Owner) -> KeySet:
    """The decrypted key set of a user (or of the platform for ``PLATFORM``)."""
    values: dict[str, Any] = {}
    for entry in _entries(db, owner):
        provider = Provider(entry.provider)
        values[provider.value] = _from_payload(provider, entry, decrypt(entry.ciphertext))
    return KeySet(owner=owner, **values)


# Masked view ------------------------------------------------------------------------
@dataclass(frozen=True)
class EntryView:
    """What may be shown about one provider entry."""

    provider: Provider
    is_set: bool
    hint: str | None = None
    search_provider: str | None = None
    verify_status: str | None = None
    verified_at: datetime | None = None
    updated_at: datetime | None = None


def masked_entries(db: Session, owner: Owner) -> list[EntryView]:
    """One view per provider (unset ones included), in a fixed order."""
    stored = {Provider(entry.provider): entry for entry in _entries(db, owner)}
    views: list[EntryView] = []
    for provider in Provider:
        entry = stored.get(provider)
        if entry is None:
            views.append(EntryView(provider=provider, is_set=False))
            continue
        views.append(
            EntryView(
                provider=provider,
                is_set=True,
                hint=entry.hint,
                search_provider=entry.search_provider,
                verify_status=entry.verify_status,
                verified_at=entry.verified_at,
                updated_at=entry.updated_at,
            )
        )
    return views


# Changes ------------------------------------------------------------------------------
def _clean_payload(provider: Provider, payload: dict[str, Any]) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for name in _FIELDS[provider]:
        value = payload.get(name)
        if not isinstance(value, str) or not value.strip():
            raise InvalidKeyPayloadError(f"{name} is required")
        cleaned[name] = value.strip()
    return cleaned


def open_trading(db: Session, owner: uuid.UUID) -> list[str]:
    """What still trades on a user's Alpaca account (empty when the keys may change)."""
    reasons: list[str] = []
    owned_session = (
        select(PaperTradingSession.id)
        .join(Portfolio, Portfolio.id == PaperTradingSession.portfolio_id)
        .where(Portfolio.owner_user_id == owner)
    )
    if db.execute(select(exists().where(SessionPosition.session_id.in_(owned_session)))).scalar():
        reasons.append("a portfolio with open positions")
    if db.execute(
        select(
            exists().where(
                BotSession.owner_user_id == owner,
                BotSession.status == BotSessionStatus.ACTIVE,
            )
        )
    ).scalar():
        reasons.append("an active bot")
    owned_bots = select(BotSession.id).where(BotSession.owner_user_id == owner)
    if db.execute(select(exists().where(BotPosition.bot_session_id.in_(owned_bots)))).scalar():
        reasons.append("a bot holding positions")
    if db.execute(
        select(
            exists().where(
                BotOrchestrator.owner_user_id == owner,
                BotOrchestrator.status == OrchestratorStatus.ACTIVE,
            )
        )
    ).scalar():
        reasons.append("an active orchestrator")
    if db.execute(
        select(
            exists().where(
                BrokerOrder.account_user_id == owner,
                BrokerOrder.booked_at.is_(None),
                BrokerOrder.state.in_(("intent", "submitted")),
            )
        )
    ).scalar():
        reasons.append("orders not yet settled")
    return reasons


def _ensure_alpaca_may_change(db: Session, owner: Owner, provider: Provider) -> None:
    if provider is not Provider.ALPACA or owner is None:
        return
    reasons = open_trading(db, owner)
    if reasons:
        raise KeyChangeBlockedError(
            "Your Alpaca keys can't change while you have "
            + ", ".join(reasons)
            + ". Close or stop them first."
        )


def _find(db: Session, owner: Owner, provider: Provider) -> CredentialEntry | None:
    return next((entry for entry in _entries(db, owner) if entry.provider == provider.value), None)


def save_entry(
    db: Session,
    owner: Owner,
    provider: Provider,
    payload: dict[str, Any],
    *,
    verifier: Verifier = default_verifier,
    now: datetime | None = None,
) -> EntryView:
    """Verify, encrypt and store (or replace) one provider entry; returns its view."""
    if provider is Provider.ALPACA and settings.ALPACA_STUB:
        raise KeyRejectedError(
            "This deployment uses the mocked brokerage; no Alpaca keys are needed"
        )
    cleaned = _clean_payload(provider, payload)
    search_provider: str | None = None
    if provider is Provider.WEB_SEARCH:
        try:
            search_provider = SearchProvider(str(payload.get("search_provider", ""))).value
        except ValueError:
            raise InvalidKeyPayloadError("search_provider must be serper or serpapi") from None
    _ensure_alpaca_may_change(db, owner, provider)
    status = verifier(provider, cleaned)
    store_entry(db, owner, provider, cleaned, status=status, search_provider=search_provider, now=now)
    db.commit()
    return next(view for view in masked_entries(db, owner) if view.provider is provider)


def store_entry(
    db: Session,
    owner: Owner,
    provider: Provider,
    fields: dict[str, str],
    *,
    status: VerifyStatus,
    search_provider: str | None = None,
    now: datetime | None = None,
) -> None:
    """Encrypt and upsert one entry as given: no checks, no commit (see :func:`save_entry`)."""
    now = now or datetime.now(UTC)
    main = fields[_FIELDS[provider][0]]
    entry = _find(db, owner, provider) or CredentialEntry(
        owner_user_id=owner, provider=provider.value
    )
    entry.ciphertext = encrypt(fields)
    # Last four characters only when that can't give a short key away.
    entry.hint = main[-4:] if len(main) >= _MIN_HINT_LENGTH else "····"
    entry.search_provider = search_provider
    entry.verify_status = status.value
    entry.verified_at = now if status is VerifyStatus.VERIFIED else None
    entry.updated_at = now
    db.add(entry)


def remove_entry(db: Session, owner: Owner, provider: Provider) -> None:
    """Delete one provider entry (no-op when unset)."""
    entry = _find(db, owner, provider)
    if entry is None:
        return
    _ensure_alpaca_may_change(db, owner, provider)
    db.delete(entry)
    db.commit()
