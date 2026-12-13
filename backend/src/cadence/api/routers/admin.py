"""Broker-account admin router. Mounted under ``/api/v1``.

``GET /admin/account`` is a plain read that always answers 200 — a broker failure is
reported in the payload (``broker_available=false``). ``POST /admin/flatten-orphans``
sells recomputed orphan quantities and ``POST /admin/restore-positions`` buys back
shortfalls/shorts; both accept a symbol (or none for all) but never a quantity.
``POST /admin/reconcile-orders`` resolves unbooked journaled orders on demand. Not cron-guarded: like stopping a bot, it is an operator action confirmed in
the UI.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from cadence.accounts.service import Account, CurrentAccount
from cadence.admin import service
from cadence.api.keys import get_broker, get_caller_read_broker
from cadence.api.schemas import (
    AdminAccountRead,
    AdminFlattenOutcomeRead,
    AdminFlattenRequest,
    AdminFlattenResponse,
    AdminReconcileResponse,
    AdminSettingsRead,
    ModelCatalogEntry,
    RecommenderModelUpdate,
)
from cadence.broker.base import Broker, BrokerError
from cadence.database import get_db
from cadence.paper_trading.constants import AI_MODEL_DISPLAY_NAMES, RETIRED_AI_MODELS, AIModel
from cadence.paper_trading.errors import InvalidModelError
from cadence.platform_settings import service as platform_settings

router = APIRouter(prefix="/admin", tags=["admin"])

DbSession = Annotated[Session, Depends(get_db)]
#: The admin's own broker: strict for actions (409 without keys), degrading for the overview.
BrokerDep = Annotated[Broker, Depends(get_broker)]
ReadBrokerDep = Annotated[Broker, Depends(get_caller_read_broker)]


@router.get("/account", response_model=AdminAccountRead)
def get_account(
    db: DbSession, broker: ReadBrokerDep, account: CurrentAccount
) -> AdminAccountRead:
    """The admin's own account: live figures, cash check, open orders, positions comparison.

    Compared with the admin's own sessions and bots. Without Alpaca keys the broker is
    reported unavailable ("missing Alpaca keys").
    """
    return AdminAccountRead.model_validate(
        service.account_overview(db, broker, owner=account.user_id)
    )


@router.post("/flatten-orphans", response_model=AdminFlattenResponse)
def flatten_orphans(
    payload: AdminFlattenRequest, db: DbSession, broker: BrokerDep, account: CurrentAccount
) -> AdminFlattenResponse:
    """Sell the orphan excess for one symbol, or for every orphan when none is given."""
    try:
        outcomes = service.flatten_orphans(
            db, broker, symbol=payload.symbol, account_user_id=account.user_id
        )
    except BrokerError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc) or "Brokerage is unavailable",
        ) from exc
    return AdminFlattenResponse(
        outcomes=[AdminFlattenOutcomeRead.model_validate(o) for o in outcomes]
    )


@router.post("/restore-positions", response_model=AdminFlattenResponse)
def restore_positions(
    payload: AdminFlattenRequest, db: DbSession, broker: BrokerDep, account: CurrentAccount
) -> AdminFlattenResponse:
    """Buy back shortfalls/shorts to Cadence's quantity for one symbol, or for all."""
    try:
        outcomes = service.restore_positions(
            db, broker, symbol=payload.symbol, account_user_id=account.user_id
        )
    except BrokerError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc) or "Brokerage is unavailable",
        ) from exc
    return AdminFlattenResponse(
        outcomes=[AdminFlattenOutcomeRead.model_validate(o) for o in outcomes]
    )


@router.post("/write-off-positions", response_model=AdminFlattenResponse)
def write_off_positions(
    payload: AdminFlattenRequest, db: DbSession, broker: BrokerDep, account: CurrentAccount
) -> AdminFlattenResponse:
    """Lower the admin's own crypto ledgers to the account's holding (fee residue only)."""
    try:
        outcomes = service.write_off_positions(
            db, broker, symbol=payload.symbol, owner=account.user_id
        )
    except BrokerError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc) or "Brokerage is unavailable",
        ) from exc
    return AdminFlattenResponse(
        outcomes=[AdminFlattenOutcomeRead.model_validate(o) for o in outcomes]
    )


@router.post("/reconcile-orders", response_model=AdminReconcileResponse)
def reconcile_orders(
    db: DbSession, broker: BrokerDep, account: CurrentAccount
) -> AdminReconcileResponse:
    """Resolve the unbooked journaled orders on the admin's account now; report the outcome."""
    return AdminReconcileResponse.model_validate(
        service.reconcile_now(db, broker, owner=account.user_id)
    )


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
