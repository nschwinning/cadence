"""The administrator-editable recommender model: store, resolver and its consumers."""

from __future__ import annotations

import uuid
from types import TracebackType

import pytest
from sqlalchemy.orm import Session

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.agents import build_agent
from cadence.assets.universe_agent import get_universe_evaluation_model
from cadence.config import settings
from cadence.paper_trading.errors import InvalidModelError
from cadence.platform_settings import service as platform_settings
from cadence.platform_settings.models import AppSetting
from cadence.platform_settings.service import SettingKey, SettingSource
from cadence.recommendations import service as recommendations
from cadence.strategy_bots.summary_agent import get_bot_summary_model


class _SharedSession:
    """Stands in for ``SessionLocal()``: hands out the test's session, never closing it."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def __call__(self) -> _SharedSession:
        return self

    def __enter__(self) -> Session:
        return self._session

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


@pytest.fixture
def env_model(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(settings, "RECOMMENDER_MODEL", "gpt-5-mini")
    return "gpt-5-mini"


@pytest.fixture
def own_session(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    """Route the resolver's own-session lookups to the test's transaction."""
    monkeypatch.setattr(platform_settings, "SessionLocal", _SharedSession(db_session))
    return db_session


def test_environment_is_the_fallback(db_session: Session, env_model: str) -> None:
    resolved = platform_settings.resolve_recommender_model(db_session)
    assert resolved.model == env_model
    assert resolved.source is SettingSource.ENV


def test_stored_setting_wins_over_environment(db_session: Session, env_model: str) -> None:
    platform_settings.set_recommender_model(db_session, "gpt-6-luna", updated_by=LEGACY_OWNER_ID)

    resolved = platform_settings.resolve_recommender_model(db_session)

    assert resolved.model == "gpt-6-luna"
    assert resolved.source is SettingSource.SETTING
    row = db_session.get(AppSetting, SettingKey.RECOMMENDER_MODEL.value)
    assert row is not None and row.updated_by == LEGACY_OWNER_ID


def test_change_applies_to_the_next_call(db_session: Session, env_model: str) -> None:
    platform_settings.set_recommender_model(db_session, "gpt-6-luna", updated_by=None)
    platform_settings.set_recommender_model(db_session, "gpt-5.6-luna", updated_by=None)
    assert platform_settings.get_recommender_model(db_session) == "gpt-5.6-luna"


@pytest.mark.parametrize("model", ["gpt-5-mini", "not-a-model", ""])
def test_retired_and_unknown_models_are_rejected(
    db_session: Session, env_model: str, model: str
) -> None:
    with pytest.raises(InvalidModelError):
        platform_settings.set_recommender_model(db_session, model, updated_by=None)
    assert db_session.get(AppSetting, SettingKey.RECOMMENDER_MODEL.value) is None


def test_unknown_stored_value_falls_back_to_environment(
    db_session: Session, env_model: str
) -> None:
    db_session.add(AppSetting(key=SettingKey.RECOMMENDER_MODEL.value, value="mystery"))
    db_session.flush()

    resolved = platform_settings.resolve_recommender_model(db_session)

    assert (resolved.model, resolved.source) == (env_model, SettingSource.ENV)


def test_stored_value_that_became_retired_is_reported_not_replaced(
    db_session: Session, env_model: str
) -> None:
    db_session.add(AppSetting(key=SettingKey.RECOMMENDER_MODEL.value, value="gpt-5-mini"))
    db_session.flush()
    db_session.get(AppSetting, SettingKey.RECOMMENDER_MODEL.value).value = "gpt-5-mini"  # type: ignore[union-attr]

    resolved = platform_settings.resolve_recommender_model(db_session)

    assert resolved.model == "gpt-5-mini"
    assert resolved.source is SettingSource.SETTING
    assert resolved.retired is True


def test_unknown_updated_by_user_is_not_required(db_session: Session, env_model: str) -> None:
    platform_settings.set_recommender_model(db_session, "gpt-6-luna", updated_by=None)
    row = db_session.get(AppSetting, SettingKey.RECOMMENDER_MODEL.value)
    assert row is not None and row.updated_by is None


def test_every_consumer_reads_the_resolved_model(own_session: Session, env_model: str) -> None:
    platform_settings.set_recommender_model(own_session, "gpt-6-luna", updated_by=None)

    assert get_universe_evaluation_model() == "gpt-6-luna"
    assert get_bot_summary_model() == "gpt-6-luna"
    run_id = recommendations.create_run(own_session, count=1, categories=["stock"])
    assert recommendations.get_run(own_session, run_id).model == "gpt-6-luna"
    from pydantic import BaseModel

    class _Out(BaseModel):
        x: int

    assert str(build_agent(name="a", instructions="i", output_type=_Out).model) == "gpt-6-luna"


def test_explicit_model_still_wins(own_session: Session, env_model: str) -> None:
    platform_settings.set_recommender_model(own_session, "gpt-6-luna", updated_by=None)
    run_id = recommendations.create_run(
        own_session, count=1, categories=["stock"], model="gpt-5.6-luna"
    )
    assert recommendations.get_run(own_session, run_id).model == "gpt-5.6-luna"


def test_environment_value_used_everywhere_without_a_setting(
    own_session: Session, env_model: str
) -> None:
    assert get_universe_evaluation_model() == env_model
    assert get_bot_summary_model() == env_model
    run_id = recommendations.create_run(own_session, count=1, categories=["stock"])
    assert recommendations.get_run(own_session, run_id).model == env_model


def test_past_runs_keep_their_model(own_session: Session, env_model: str) -> None:
    run_id = recommendations.create_run(own_session, count=1, categories=["stock"])
    platform_settings.set_recommender_model(own_session, "gpt-6-luna", updated_by=uuid.uuid4() and None)
    assert recommendations.get_run(own_session, run_id).model == env_model
