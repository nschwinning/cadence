"""The one-time import of the deployment's provider keys."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.config import settings
from cadence.credentials import service
from cadence.credentials.constants import Provider, SearchProvider
from cadence.credentials.importer import import_deployment_keys
from cadence.credentials.models import CredentialEntry, CredentialImport


@pytest.fixture(autouse=True)
def _deployment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "ALPACA_STUB", False)
    monkeypatch.setattr(settings, "ALPACA_API_KEY", "PKDEPLOY1234")
    monkeypatch.setattr(settings, "ALPACA_SECRET_KEY", "alpaca-secret")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-deploy-openai")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "WEB_SEARCH_PROVIDER", "serper")
    monkeypatch.setattr(settings, "SERPER_API_KEY", "serper-deploy")
    monkeypatch.setattr(settings, "PUSHOVER_USER", "pushover-user")
    monkeypatch.setattr(settings, "PUSHOVER_TOKEN", "pushover-token")


def test_first_start_imports_into_legacy_owner_and_platform(db_session: Session) -> None:
    imported = import_deployment_keys(db_session)

    assert set(imported) == {
        Provider.ALPACA,
        Provider.OPENAI,
        Provider.WEB_SEARCH,
        Provider.PUSHOVER,
    }
    legacy = service.key_set(db_session, LEGACY_OWNER_ID)
    assert legacy.alpaca is not None and legacy.alpaca.key_id == "PKDEPLOY1234"
    assert legacy.openai is not None and legacy.openai.api_key == "sk-deploy-openai"
    assert legacy.web_search is not None
    assert legacy.web_search.provider is SearchProvider.SERPER
    assert legacy.pushover is not None
    assert legacy.anthropic is None
    platform = service.key_set(db_session, service.PLATFORM)
    assert platform.alpaca is not None and platform.openai is not None
    assert platform.pushover is None  # notifications are personal
    views = service.masked_entries(db_session, LEGACY_OWNER_ID)
    assert {v.verify_status for v in views if v.is_set} == {"unverified"}


def test_import_runs_once(db_session: Session) -> None:
    import_deployment_keys(db_session)
    db_session.execute(delete(CredentialEntry))
    db_session.flush()

    assert import_deployment_keys(db_session) == []
    assert db_session.execute(select(CredentialEntry)).first() is None


def test_existing_keys_are_never_overwritten(db_session: Session) -> None:
    service.store_entry(
        db_session,
        LEGACY_OWNER_ID,
        Provider.OPENAI,
        {"api_key": "sk-already-stored"},
        status=service.VerifyStatus.VERIFIED,
    )
    db_session.flush()

    assert import_deployment_keys(db_session) == []
    keys = service.key_set(db_session, LEGACY_OWNER_ID)
    assert keys.openai is not None and keys.openai.api_key == "sk-already-stored"
    assert keys.alpaca is None
    assert db_session.execute(select(CredentialImport)).first() is not None


def test_mocked_brokerage_imports_no_alpaca_keys(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ALPACA_STUB", True)
    assert Provider.ALPACA not in import_deployment_keys(db_session)
