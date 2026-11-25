"""Startup step for stored provider keys."""

from __future__ import annotations

from cadence.credentials.crypto import check_secrets_key
from cadence.credentials.importer import import_deployment_keys
from cadence.database import SessionLocal


def prepare_credentials() -> None:
    """Check the stored keys can be decrypted, then run the one-time import of .env keys.

    Raises :class:`SecretsKeyError` when ``CADENCE_SECRETS_KEY`` is missing or wrong
    while keys are stored (or are about to be imported).
    """
    with SessionLocal() as db:
        check_secrets_key(db)
        import_deployment_keys(db)
