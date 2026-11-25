"""Checks a key with its provider before it is saved.

Only free, read-only checks: Alpaca reads the account (and must be on the deployment's
configured endpoint), OpenAI and Anthropic list their models, Pushover validates the
user key. Web-search keys are saved unverified (every check would spend a search).
Error messages name the provider, never the key.
"""

from __future__ import annotations

from typing import Any, Protocol

import requests

from cadence.broker.alpaca import AlpacaBroker
from cadence.config import settings
from cadence.credentials.constants import PROVIDER_LABELS, Provider, VerifyStatus
from cadence.credentials.errors import KeyRejectedError

_TIMEOUT = 10


class Verifier(Protocol):
    """Checks one provider entry; raises :class:`KeyRejectedError` when it is refused."""

    def __call__(self, provider: Provider, payload: dict[str, Any]) -> VerifyStatus: ...


def _rejected(provider: Provider, detail: str = "rejected the key") -> KeyRejectedError:
    return KeyRejectedError(f"{PROVIDER_LABELS[provider]} {detail}")


def _check_http(provider: Provider, response_status: int) -> None:
    if response_status in (401, 403):
        raise _rejected(provider)
    if not 200 <= response_status < 300:
        raise _rejected(provider, f"could not be checked (HTTP {response_status})")


class ProviderVerifier:
    """The real checks, over HTTP (``session`` is injectable for tests)."""

    def __init__(self, session: Any = requests) -> None:
        self._session = session

    def __call__(self, provider: Provider, payload: dict[str, Any]) -> VerifyStatus:
        try:
            return self._verify(provider, payload)
        except requests.exceptions.RequestException:
            raise _rejected(provider, "could not be reached to check the key") from None

    def _verify(self, provider: Provider, payload: dict[str, Any]) -> VerifyStatus:
        if provider is Provider.ALPACA:
            self._alpaca(payload)
        elif provider is Provider.OPENAI:
            response = self._session.get(
                "https://api.openai.com/v1/models",
                headers={"Authorization": f"Bearer {payload['api_key']}"},
                timeout=_TIMEOUT,
            )
            _check_http(provider, response.status_code)
        elif provider is Provider.ANTHROPIC:
            response = self._session.get(
                "https://api.anthropic.com/v1/models",
                headers={"x-api-key": payload["api_key"], "anthropic-version": "2023-06-01"},
                timeout=_TIMEOUT,
            )
            _check_http(provider, response.status_code)
        elif provider is Provider.PUSHOVER:
            response = self._session.post(
                "https://api.pushover.net/1/users/validate.json",
                data={"token": payload["token"], "user": payload["user"]},
                timeout=_TIMEOUT,
            )
            # Pushover answers 400 for an unknown user or token.
            if response.status_code == 400:
                raise _rejected(provider)
            _check_http(provider, response.status_code)
        else:
            return VerifyStatus.UNVERIFIED
        return VerifyStatus.VERIFIED

    def _alpaca(self, payload: dict[str, Any]) -> None:
        broker = AlpacaBroker(
            api_key=payload["key_id"],
            secret_key=payload["secret"],
            paper=settings.ALPACA_PAPER,
            session=self._session,
        )
        configured = "paper" if settings.ALPACA_PAPER else "live"
        mode = broker.probe_account_mode()
        if mode == configured:
            return
        if mode == "unknown":
            raise _rejected(Provider.ALPACA, "rejected the keys or could not be reached")
        raise _rejected(
            Provider.ALPACA,
            f"keys belong to a {mode} account, but this deployment trades {configured}",
        )


default_verifier: Verifier = ProviderVerifier()
