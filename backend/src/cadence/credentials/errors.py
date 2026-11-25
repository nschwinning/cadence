"""Domain errors for stored provider keys (mapped to HTTP status codes by the API)."""

from __future__ import annotations

from collections.abc import Iterable

from cadence.credentials.constants import PROVIDER_LABELS, Provider


class CredentialError(Exception):
    """Base class for key-set errors."""


class MissingKeysError(CredentialError):
    """Work needs keys its key set does not hold (→ 409 ``missing_keys``)."""

    def __init__(self, providers: Iterable[Provider], *, platform: bool = False) -> None:
        self.providers = sorted(set(providers))
        self.platform = platform
        names = ", ".join(PROVIDER_LABELS[provider] for provider in self.providers)
        whose = "platform" if platform else "your"
        super().__init__(f"Missing {whose} keys: {names}")


class InvalidKeyPayloadError(CredentialError):
    """A saved entry lacks a field its provider needs (→ 422)."""


class KeyRejectedError(CredentialError):
    """The provider refused the key, or it belongs to the wrong account (→ 422)."""


class KeyChangeBlockedError(CredentialError):
    """The Alpaca keys cannot change while something still trades on them (→ 409)."""
