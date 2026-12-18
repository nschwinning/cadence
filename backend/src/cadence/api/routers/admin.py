"""Platform settings router (administrators only). Mounted under ``/api/v1``."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from cadence.accounts.service import Account, CurrentAccount
from cadence.api.schemas import (
    AdminSettingsRead,
    ModelCatalogEntry,
    RecommenderModelUpdate,
)
from cadence.database import get_db
from cadence.paper_trading.constants import AI_MODEL_DISPLAY_NAMES, RETIRED_AI_MODELS, AIModel
from cadence.paper_trading.errors import InvalidModelError
from cadence.platform_settings import service as platform_settings

router = APIRouter(prefix="/admin", tags=["admin"])

DbSession = Annotated[Session, Depends(get_db)]


def _require_admin(account: Account) -> None:
    if not account.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can change platform settings")


def _settings_read(db: Session) -> AdminSettingsRead:
    resolved = platform_settings.resolve_recommender_model(db)
    return AdminSettingsRead(
        recommender_model=resolved.model,
        recommender_model_source=resolved.source.value,
        recommender_model_retired=resolved.retired,
        models=[
            ModelCatalogEntry(
                id=member.value,
                name=AI_MODEL_DISPLAY_NAMES[member],
                retired=member in RETIRED_AI_MODELS,
            )
            for member in AIModel
        ],
    )


@router.get("/settings", response_model=AdminSettingsRead)
def get_settings(db: DbSession, account: CurrentAccount) -> AdminSettingsRead:
    """The effective recommender model, where it comes from, and whether it is retired."""
    _require_admin(account)
    return _settings_read(db)


@router.put("/settings/recommender-model", response_model=AdminSettingsRead)
def set_recommender_model(
    payload: RecommenderModelUpdate, db: DbSession, account: CurrentAccount
) -> AdminSettingsRead:
    """Change the platform recommender model (non-retired catalog model, else 422)."""
    _require_admin(account)
    try:
        platform_settings.set_recommender_model(db, payload.model, updated_by=account.user_id)
    except InvalidModelError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return _settings_read(db)
