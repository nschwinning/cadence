"""Read and change platform settings.

The **watchlist target** is the size of the watchlist as a percentage of the S&P 500
universe; without a stored value the watchlist is not updated automatically.

Each universe has its own **universe target**, the number of its stocks; without a stored
value that universe is not updated automatically.

The **recommender model** is the model every platform AI feature without a
caller-chosen model runs on. The effective value is the stored setting when present
(and still a catalog member), otherwise the environment's ``RECOMMENDER_MODEL``. It is
resolved at each use so an administrator's change applies to the next call.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy.orm import Session

from cadence.assets.category import UniverseKey
from cadence.config import settings
from cadence.database import SessionLocal
from cadence.paper_trading.constants import RETIRED_AI_MODELS, AIModel, is_retired_model
from cadence.paper_trading.errors import InvalidModelError
from cadence.platform_settings.models import AppSetting

logger = logging.getLogger(__name__)


class SettingKey(StrEnum):
    """Keys that may be stored in ``app_settings``."""

    RECOMMENDER_MODEL = "recommender_model"
    WATCHLIST_TARGET_PERCENT = "watchlist_target_percent"
    UNIVERSE_TARGET_STOCKS_SP500 = "universe_target_stocks_sp500"
    UNIVERSE_TARGET_STOCKS_SP_MIDCAP_400 = "universe_target_stocks_sp_midcap_400"
    UNIVERSE_TARGET_STOCKS_SP_SMALLCAP_600 = "universe_target_stocks_sp_smallcap_600"


_UNIVERSE_TARGET_KEYS: dict[UniverseKey, SettingKey] = {
    UniverseKey.SP500: SettingKey.UNIVERSE_TARGET_STOCKS_SP500,
    UniverseKey.SP_MIDCAP_400: SettingKey.UNIVERSE_TARGET_STOCKS_SP_MIDCAP_400,
    UniverseKey.SP_SMALLCAP_600: SettingKey.UNIVERSE_TARGET_STOCKS_SP_SMALLCAP_600,
}


class SettingSource(StrEnum):
    """Where the effective value came from."""

    SETTING = "setting"
    ENV = "env"


@dataclass(frozen=True)
class ResolvedModel:
    """The effective model, its source, and whether it is retired."""

    model: str
    source: SettingSource

    @property
    def retired(self) -> bool:
        return is_retired_model(self.model)


def _is_catalog_member(model: str) -> bool:
    try:
        AIModel(model)
    except ValueError:
        return False
    return True


def _resolve(db: Session) -> ResolvedModel:
    row = db.get(AppSetting, SettingKey.RECOMMENDER_MODEL.value)
    if row is not None:
        if _is_catalog_member(row.value):
            return ResolvedModel(row.value, SettingSource.SETTING)
        logger.warning(
            "Stored recommender model %r is not a catalog model; using the environment default",
            row.value,
        )
    return ResolvedModel(settings.RECOMMENDER_MODEL, SettingSource.ENV)


def resolve_recommender_model(db: Session | None = None) -> ResolvedModel:
    """The effective recommender model; uses its own short session when none is given."""
    if db is not None:
        return _resolve(db)
    with SessionLocal() as own:
        return _resolve(own)


def get_recommender_model(db: Session | None = None) -> str:
    """The effective recommender model id."""
    return resolve_recommender_model(db).model


def set_recommender_model(
    db: Session, model: str, *, updated_by: uuid.UUID | None
) -> ResolvedModel:
    """Store a non-retired catalog model as the recommender model.

    Raises:
        InvalidModelError: ``model`` is unknown or retired (nothing is stored).
    """
    try:
        resolved = AIModel(model)
    except ValueError as exc:
        allowed = ", ".join(m.value for m in AIModel if m not in RETIRED_AI_MODELS)
        raise InvalidModelError(f"model must be one of: {allowed}") from exc
    if resolved in RETIRED_AI_MODELS:
        raise InvalidModelError(f"model {resolved.value!r} is retired; choose another model")
    _store(db, SettingKey.RECOMMENDER_MODEL, resolved.value, updated_by=updated_by)
    return ResolvedModel(resolved.value, SettingSource.SETTING)


def _store_or_clear(
    db: Session, key: SettingKey, value: int | None, *, updated_by: uuid.UUID | None
) -> None:
    if value is not None:
        _store(db, key, str(value), updated_by=updated_by)
        return
    row = db.get(AppSetting, key.value)
    if row is not None:
        db.delete(row)
        db.commit()


def _store(db: Session, key: SettingKey, value: str, *, updated_by: uuid.UUID | None) -> None:
    row = db.get(AppSetting, key.value)
    if row is None:
        row = AppSetting(key=key.value, value=value)
        db.add(row)
    else:
        row.value = value
    row.updated_at = datetime.now(UTC)
    row.updated_by = updated_by
    db.commit()


@dataclass(frozen=True)
class WatchlistTarget:
    """The target size in percent of the S&P 500 universe, and the administrator who set it."""

    percent: int
    set_by: uuid.UUID | None


def get_watchlist_target(db: Session) -> WatchlistTarget | None:
    """The stored target, or ``None`` while automatic updates are off."""
    row = db.get(AppSetting, SettingKey.WATCHLIST_TARGET_PERCENT.value)
    return None if row is None else WatchlistTarget(int(row.value), row.updated_by)


def set_watchlist_target(
    db: Session, percent: int | None, *, updated_by: uuid.UUID | None
) -> None:
    """Store the target, or turn automatic updates off with ``None``."""
    _store_or_clear(db, SettingKey.WATCHLIST_TARGET_PERCENT, percent, updated_by=updated_by)


@dataclass(frozen=True)
class UniverseTarget:
    """The target number of stocks of a universe, and the administrator who set it."""

    stocks: int
    set_by: uuid.UUID | None


def get_universe_target(db: Session, universe: UniverseKey) -> UniverseTarget | None:
    """The universe's stored target, or ``None`` while its automatic updates are off."""
    row = db.get(AppSetting, _UNIVERSE_TARGET_KEYS[universe].value)
    return None if row is None else UniverseTarget(int(row.value), row.updated_by)


def set_universe_target(
    db: Session, universe: UniverseKey, stocks: int | None, *, updated_by: uuid.UUID | None
) -> None:
    """Store the universe's target, or turn its automatic updates off with ``None``."""
    _store_or_clear(db, _UNIVERSE_TARGET_KEYS[universe], stocks, updated_by=updated_by)
