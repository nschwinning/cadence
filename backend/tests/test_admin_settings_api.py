"""The admin-only platform settings API (recommender model)."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401

from cadence.accounts.service import Account, current_account
from cadence.api.app import app
from cadence.config import settings
from cadence.platform_settings import service as platform_settings
from cadence.platform_settings.models import AppSetting
from cadence.platform_settings.service import SettingKey
from cadence.recommendations import service as recommendations

_SETTINGS = "/api/v1/admin/settings"
_PUT = "/api/v1/admin/settings/recommender-model"


@pytest.fixture
def env_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RECOMMENDER_MODEL", "gpt-5-mini")


def test_admin_reads_effective_model_flagged_retired(client: TestClient, env_model: None) -> None:
    body = client.get(_SETTINGS).json()

    assert body["recommender_model"] == "gpt-5-mini"
    assert body["recommender_model_source"] == "env"
    assert body["recommender_model_retired"] is True
    by_id = {m["id"]: m for m in body["models"]}
    assert by_id["gpt-5-mini"]["retired"] is True
    assert by_id["gpt-6-luna"]["retired"] is False


def test_admin_changes_the_model(client: TestClient, db_session: Session, env_model: None) -> None:
    resp = client.put(_PUT, json={"model": "gpt-6-luna"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["recommender_model"] == "gpt-6-luna"
    assert body["recommender_model_source"] == "setting"
    assert body["recommender_model_retired"] is False
    assert platform_settings.get_recommender_model(db_session) == "gpt-6-luna"
    row = db_session.get(AppSetting, SettingKey.RECOMMENDER_MODEL.value)
    assert row is not None and row.updated_by is not None
    assert client.get(_SETTINGS).json()["recommender_model"] == "gpt-6-luna"


@pytest.mark.parametrize("model", ["gpt-5-mini", "no-such-model"])
def test_retired_or_unknown_model_is_422_and_changes_nothing(
    client: TestClient, db_session: Session, env_model: None, model: str
) -> None:
    resp = client.put(_PUT, json={"model": model})

    assert resp.status_code == 422
    assert db_session.get(AppSetting, SettingKey.RECOMMENDER_MODEL.value) is None
    assert client.get(_SETTINGS).json()["recommender_model"] == "gpt-5-mini"


def test_non_admin_account_is_403_on_both(client: TestClient, env_model: None) -> None:
    app.dependency_overrides[current_account] = lambda: Account(
        user_id=uuid.uuid4(), username="trader", is_admin=False
    )

    assert client.get(_SETTINGS).status_code == 403
    assert client.put(_PUT, json={"model": "gpt-6-luna"}).status_code == 403


def test_non_admin_token_is_403_with_auth_enabled(
    client: TestClient, auth_on: None, env_model: None  # noqa: F811
) -> None:
    trader = _bearer(_token("trader"))
    assert client.get(_SETTINGS, headers=trader).status_code == 403
    assert client.put(_PUT, json={"model": "gpt-6-luna"}, headers=trader).status_code == 403
    viewer = _bearer(_token("viewer"))
    assert client.put(_PUT, json={"model": "gpt-6-luna"}, headers=viewer).status_code == 403


def test_admin_token_passes_with_auth_enabled(
    client: TestClient, auth_on: None, env_model: None  # noqa: F811
) -> None:
    resp = client.get(_SETTINGS, headers=_bearer(_token("admin")))
    assert resp.status_code == 200


def test_past_runs_keep_their_recorded_model(
    client: TestClient, db_session: Session, env_model: None
) -> None:
    run_id = recommendations.create_run(db_session, count=1, categories=["stock"])
    client.put(_PUT, json={"model": "gpt-6-luna"})

    assert recommendations.get_run(db_session, run_id).model == "gpt-5-mini"
    new_run = recommendations.create_run(db_session, count=1, categories=["stock"])
    assert recommendations.get_run(db_session, new_run).model == "gpt-6-luna"
