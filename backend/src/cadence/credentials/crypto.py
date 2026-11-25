"""Encryption of stored provider keys with the deployment secret.

``CADENCE_SECRETS_KEY`` holds one or more comma-separated Fernet keys: the first
encrypts, every one decrypts (so a key can be rotated by prepending a new one). Error
messages name the setting, never a key.
"""

from __future__ import annotations

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.config import settings
from cadence.credentials.models import CredentialEntry


class SecretsKeyError(RuntimeError):
    """``CADENCE_SECRETS_KEY`` is missing, malformed or cannot decrypt stored keys."""


def _fernet(raw: str | None = None) -> MultiFernet:
    raw = settings.CADENCE_SECRETS_KEY if raw is None else raw
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        raise SecretsKeyError("CADENCE_SECRETS_KEY is not set")
    try:
        return MultiFernet([Fernet(part.encode()) for part in parts])
    except (ValueError, TypeError):
        raise SecretsKeyError("CADENCE_SECRETS_KEY is not a valid Fernet key") from None


def encrypt(payload: dict[str, Any]) -> bytes:
    """Encrypt a key payload with the current (first) secrets key."""
    return _fernet().encrypt(json.dumps(payload).encode())


def decrypt(token: bytes) -> dict[str, Any]:
    """Decrypt a stored payload with any configured secrets key."""
    try:
        data = json.loads(_fernet().decrypt(token))
    except InvalidToken:
        raise SecretsKeyError("CADENCE_SECRETS_KEY cannot decrypt the stored keys") from None
    if not isinstance(data, dict):
        raise SecretsKeyError("a stored key entry is malformed")
    return data


def check_secrets_key(db: Session) -> None:
    """Startup check: refuse to run when stored keys exist but cannot be decrypted."""
    sample = db.execute(select(CredentialEntry.ciphertext).limit(1)).scalar_one_or_none()
    if sample is None:
        return
    decrypt(sample)
