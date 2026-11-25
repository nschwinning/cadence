"""Stored provider keys: the signed-in user's own key set and the platform key set.

``/me/credentials`` is the caller's own set (reading needs ``viewer``, changing needs
``trader``); ``/admin/platform-credentials`` is the platform set used by shared jobs
(admin only, by the Admin-area rule). Nobody can read or change another user's set.
Responses never contain a key: only whether it is set, its last four characters and
when it was last saved and verified.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from cadence.accounts.service import CurrentAccount
from cadence.api.schemas import CredentialEntryRead, CredentialSaveRequest
from cadence.credentials import service
from cadence.credentials.constants import Provider
from cadence.credentials.service import PLATFORM
from cadence.credentials.verify import Verifier, default_verifier
from cadence.database import get_db

me_credentials_router = APIRouter(prefix="/me/credentials", tags=["credentials"])
platform_credentials_router = APIRouter(
    prefix="/admin/platform-credentials", tags=["credentials"]
)

DbSession = Annotated[Session, Depends(get_db)]


def get_key_verifier() -> Verifier:
    """The provider checks run when a key is saved (tests override this)."""
    return default_verifier


VerifierDep = Annotated[Verifier, Depends(get_key_verifier)]


def _views(db: Session, owner: service.Owner) -> list[CredentialEntryRead]:
    return [CredentialEntryRead.model_validate(v) for v in service.masked_entries(db, owner)]


# The caller's own key set ------------------------------------------------------------
@me_credentials_router.get("", response_model=list[CredentialEntryRead])
def list_my_credentials(db: DbSession, account: CurrentAccount) -> list[CredentialEntryRead]:
    """One masked entry per provider (unset ones included)."""
    return _views(db, account.user_id)


@me_credentials_router.put("/{provider}", response_model=CredentialEntryRead)
def save_my_credential(
    provider: Provider,
    payload: CredentialSaveRequest,
    db: DbSession,
    account: CurrentAccount,
    verifier: VerifierDep,
) -> CredentialEntryRead:
    """Verify and store (or replace) one provider's keys.

    422 when the provider rejects the key or a field is missing; 409 when the Alpaca
    keys cannot change because something still trades on them.
    """
    view = service.save_entry(
        db, account.user_id, provider, payload.model_dump(exclude_none=True), verifier=verifier
    )
    return CredentialEntryRead.model_validate(view)


@me_credentials_router.delete("/{provider}", status_code=status.HTTP_204_NO_CONTENT)
def remove_my_credential(provider: Provider, db: DbSession, account: CurrentAccount) -> None:
    """Remove one provider's keys (409 for Alpaca while something still trades on them)."""
    service.remove_entry(db, account.user_id, provider)


# The platform key set (admins) -------------------------------------------------------
@platform_credentials_router.get("", response_model=list[CredentialEntryRead])
def list_platform_credentials(db: DbSession) -> list[CredentialEntryRead]:
    """One masked entry per provider of the platform key set."""
    return _views(db, PLATFORM)


@platform_credentials_router.put("/{provider}", response_model=CredentialEntryRead)
def save_platform_credential(
    provider: Provider, payload: CredentialSaveRequest, db: DbSession, verifier: VerifierDep
) -> CredentialEntryRead:
    """Verify and store (or replace) one provider's platform keys (422 when rejected)."""
    view = service.save_entry(
        db, PLATFORM, provider, payload.model_dump(exclude_none=True), verifier=verifier
    )
    return CredentialEntryRead.model_validate(view)


@platform_credentials_router.delete("/{provider}", status_code=status.HTTP_204_NO_CONTENT)
def remove_platform_credential(provider: Provider, db: DbSession) -> None:
    """Remove one provider's platform keys."""
    service.remove_entry(db, PLATFORM, provider)
