"""The key endpoints: masking, roles, verification and the Alpaca change block."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from tests.test_auth import _token, auth_on  # noqa: F401  (fixture)
from tests.test_user_ownership import (  # noqa: F401  (fixtures)
    ALICE,
    BOB,
    _admin,
    _alice,
    _bob,
    _headers,
    alice_data,
    asset,
    users,
)

from cadence.api.app import app
from cadence.api.routers.credentials import get_key_verifier
from cadence.config import settings
from cadence.credentials import service
from cadence.credentials.constants import Provider, VerifyStatus
from cadence.credentials.errors import KeyRejectedError


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", Fernet.generate_key().decode())

    def _verify(provider: Provider, payload: dict[str, Any]) -> VerifyStatus:
        if payload.get("api_key") == "bad":
            raise KeyRejectedError("OpenAI rejected the key")
        return VerifyStatus.VERIFIED

    app.dependency_overrides[get_key_verifier] = lambda: _verify


def test_save_read_and_remove_own_key(
    client: TestClient, users: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    saved = client.put(
        "/api/v1/me/credentials/openai", json={"api_key": "sk-secret-WXYZ"}, headers=_alice()
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["hint"] == "WXYZ"

    listing = client.get("/api/v1/me/credentials", headers=_alice())
    assert listing.status_code == 200
    assert "sk-secret" not in listing.text
    by_provider = {e["provider"]: e for e in listing.json()}
    assert by_provider["openai"]["is_set"] and not by_provider["alpaca"]["is_set"]

    # Another user's set is untouched and not reachable.
    bob = {e["provider"]: e for e in client.get("/api/v1/me/credentials", headers=_bob()).json()}
    assert not bob["openai"]["is_set"]

    assert client.delete("/api/v1/me/credentials/openai", headers=_alice()).status_code == 204
    after = {e["provider"]: e for e in client.get("/api/v1/me/credentials", headers=_alice()).json()}
    assert not after["openai"]["is_set"]


def test_rejected_key_is_not_saved(
    client: TestClient, users: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    resp = client.put("/api/v1/me/credentials/openai", json={"api_key": "bad"}, headers=_alice())
    assert resp.status_code == 422
    assert "OpenAI" in resp.json()["detail"]


def test_viewer_reads_but_cannot_change(
    client: TestClient, users: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    viewer = _headers(ALICE, "viewer")
    assert client.get("/api/v1/me/credentials", headers=viewer).status_code == 200
    resp = client.put("/api/v1/me/credentials/openai", json={"api_key": "sk"}, headers=viewer)
    assert resp.status_code == 403


def test_platform_keys_are_admin_only(
    client: TestClient, db_session: Session, users: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    body = {"api_key": "sk-platform-1234"}
    assert (
        client.put("/api/v1/admin/platform-credentials/openai", json=body, headers=_alice())
        .status_code
        == 403
    )
    resp = client.put("/api/v1/admin/platform-credentials/openai", json=body, headers=_admin())
    assert resp.status_code == 200
    keys = service.key_set(db_session, service.PLATFORM)
    assert keys.openai is not None and keys.openai.api_key == "sk-platform-1234"
    # The admin's own set is separate.
    assert service.key_set(db_session, users["root"]).openai is None


def test_alpaca_change_blocked_while_a_bot_runs(
    client: TestClient,
    users: dict[str, uuid.UUID],  # noqa: F811
    alice_data: dict[str, uuid.UUID],  # noqa: F811
) -> None:
    resp = client.put(
        "/api/v1/me/credentials/alpaca",
        json={"key_id": "PKNEW", "secret": "s"},
        headers=_alice(),
    )
    assert resp.status_code == 409
    assert "active bot" in resp.json()["detail"]


def test_unknown_fields_and_providers_are_rejected(
    client: TestClient, users: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    unknown = client.put("/api/v1/me/credentials/github", json={"api_key": "x"}, headers=_alice())
    assert unknown.status_code == 422
    extra = client.put(
        "/api/v1/me/credentials/openai", json={"password": "x"}, headers=_alice()
    )
    assert extra.status_code == 422


def test_no_route_reaches_another_users_keys() -> None:
    paths = app.openapi()["paths"]
    credential_paths = [p for p in paths if "credentials" in p]
    assert sorted(credential_paths) == [
        "/api/v1/admin/platform-credentials",
        "/api/v1/admin/platform-credentials/{provider}",
        "/api/v1/me/credentials",
        "/api/v1/me/credentials/{provider}",
    ]
