"""One-time import of the deployment's provider keys into stored key sets.

The first start after bring-your-own-keys copies the keys still configured in the
settings into the **legacy owner's** key set (so existing portfolios and bots keep
trading on the same Alpaca account) and into the **platform** key set (Pushover
excluded: notifications are personal). It runs once — a marker row records it — and
only when no key is stored yet; afterwards the settings are never read for keys.
"""

from __future__ import annotations

import logging

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.config import settings
from cadence.credentials.constants import Provider, SearchProvider, VerifyStatus
from cadence.credentials.models import CredentialEntry, CredentialImport
from cadence.credentials.service import PLATFORM, store_entry

logger = logging.getLogger(__name__)

#: Advisory-lock key so two starting workers cannot both import.
_LOCK_KEY = 74_210_901


def _deployment_keys() -> dict[Provider, tuple[dict[str, str], str | None]]:
    """The provider keys configured in the settings: fields and web-search provider."""
    found: dict[Provider, tuple[dict[str, str], str | None]] = {}
    if settings.ALPACA_API_KEY and settings.ALPACA_SECRET_KEY and not settings.ALPACA_STUB:
        found[Provider.ALPACA] = (
            {"key_id": settings.ALPACA_API_KEY, "secret": settings.ALPACA_SECRET_KEY},
            None,
        )
    if settings.OPENAI_API_KEY:
        found[Provider.OPENAI] = ({"api_key": settings.OPENAI_API_KEY}, None)
    if settings.ANTHROPIC_API_KEY:
        found[Provider.ANTHROPIC] = ({"api_key": settings.ANTHROPIC_API_KEY}, None)
    search = settings.WEB_SEARCH_PROVIDER
    search_key = {"serper": settings.SERPER_API_KEY, "serpapi": settings.SERP_API_KEY}.get(
        search, ""
    )
    if search_key:
        found[Provider.WEB_SEARCH] = ({"api_key": search_key}, SearchProvider(search).value)
    if settings.PUSHOVER_USER and settings.PUSHOVER_TOKEN:
        found[Provider.PUSHOVER] = (
            {"user": settings.PUSHOVER_USER, "token": settings.PUSHOVER_TOKEN},
            None,
        )
    return found


def import_deployment_keys(db: Session) -> list[Provider]:
    """Import the settings' keys once; return the providers imported (empty if none/already)."""
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})
    if db.execute(select(CredentialImport.id).limit(1)).first() is not None:
        db.commit()  # releases the advisory lock; nothing was written
        return []
    imported: list[Provider] = []
    if db.execute(select(CredentialEntry.id).limit(1)).first() is None:
        for provider, (fields, search_provider) in _deployment_keys().items():
            owners = [LEGACY_OWNER_ID] if provider is Provider.PUSHOVER else [LEGACY_OWNER_ID, PLATFORM]
            for owner in owners:
                store_entry(
                    db,
                    owner,
                    provider,
                    fields,
                    status=VerifyStatus.UNVERIFIED,
                    search_provider=search_provider,
                )
            imported.append(provider)
    db.add(CredentialImport())
    db.commit()
    if imported:
        logger.warning(
            "Imported provider keys (%s) into the legacy owner's and the platform key "
            "sets; they are no longer read from the settings and can be removed from .env.",
            ", ".join(p.value for p in imported),
        )
    return imported
