"""Read and change platform settings.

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

from cadence.config import settings
from cadence.database import SessionLocal
from cadence.paper_trading.constants import RETIRED_AI_MODELS, AIModel, is_retired_model
from cadence.paper_trading.errors import InvalidModelError
from cadence.platform_settings.models import AppSetting

logger = logging.getLogger(__name__)


class SettingKey(StrEnum):
    """Keys that may be stored in ``app_settings``."""

    RECOMMENDER_MODEL = "recommender_model"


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
    row = db.get(AppSetting, SettingKey.RECOMMENDER_MODEL.value)
    if row is None:
        row = AppSetting(key=SettingKey.RECOMMENDER_MODEL.value, value=resolved.value)
        db.add(row)
    else:
        row.value = resolved.value
    row.updated_at = datetime.now(UTC)
    row.updated_by = updated_by
    db.commit()
    return ResolvedModel(resolved.value, SettingSource.SETTING)
