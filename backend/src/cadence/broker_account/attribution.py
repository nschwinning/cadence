"""Where an orphan, shortfall or short comes from: evidence items with signed effects.

Every effect is in "broker minus Cadence" units, like the discrepancy itself: positive
pushes towards an orphan, negative towards a shortfall or short. Journal evidence (fill
drift, pending fills, account corrections) needs only the database; broker evidence
(orders sent outside Cadence, corporate actions) needs broker lookups and is optional.
Nothing here writes anything.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from cadence.broker.base import Broker, BrokerError
from cadence.broker.models import AssetClass, OrderSide
from cadence.broker.symbols import symbol_key, to_alpaca_symbol
from cadence.broker_account import service
from cadence.orders import tracking
from cadence.orders.journal import order_drift_expr
from cadence.orders.models import UNRESOLVED_STATES, BrokerOrder, OrderOwnerKind

EvidenceKind = Literal[
    "fill_drift",
    "pending_order",
    "correction",
    "untracked_order",
    "corporate_action",
    "fee_residue",
    "unexplained",
]
SourceKind = Literal[
    "owner", "correction", "untracked", "corporate_action", "fee_residue", "unexplained"
]

#: How far back broker orders and activities are searched.
ATTRIBUTION_WINDOW = timedelta(days=365)
#: Alpaca account-activity codes of corporate actions that change a holding.
CORPORATE_ACTION_TYPES = ("SPLIT", "SPIN", "MA", "NC", "REO", "REORG")
_CORPORATE_ACTION_NAMES = {
    "SPLIT": "Split",
    "SPIN": "Spin-off",
    "MA": "Merger/acquisition",
    "NC": "Name change",
    "REO": "Reorganisation",
    "REORG": "Reorganisation",
}


@dataclass(frozen=True)
class Evidence:
    kind: EvidenceKind
    at: datetime | None
    description: str
    effect: float
    owner_kind: str | None = None
    owner_id: uuid.UUID | None = None
    owner_label: str | None = None
    reference: str | None = None


@dataclass(frozen=True)
class LikelySource:
    kind: SourceKind
    label: str
    owner_kind: str | None = None
    owner_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Attribution:
    symbol: str
    status: service.PositionStatus
    broker_quantity: float
    cadence_quantity: float
    #: Broker minus Cadence.
    discrepancy: float
    evidence: list[Evidence]
    likely_source: LikelySource | None
    broker_evidence_available: bool


def _sign(side: str) -> float:
    return 1.0 if side == OrderSide.BUY.value else -1.0


def _tolerance(row: service.PositionRow) -> float:
    return max(1e-6, 1e-4 * max(abs(row.broker_quantity), abs(row.cadence_quantity)))


# Journal evidence --------------------------------------------------------------------
def journal_evidence(
    db: Session, account_user_id: uuid.UUID | None, keys: Iterable[str]
) -> dict[str, list[Evidence]]:
    """Fill drift, pending fills and account corrections per symbol key, in one query."""
    wanted = set(keys)
    if not wanted:
        return {}
    pending = and_(
        BrokerOrder.booked_at.is_(None),
        BrokerOrder.state.in_(UNRESOLVED_STATES),
        BrokerOrder.filled_quantity > 0,
    )
    correction = and_(
        BrokerOrder.owner_kind == OrderOwnerKind.ADMIN.value, BrokerOrder.filled_quantity > 0
    )
    stmt = (
        select(BrokerOrder)
        .where(tracking.symbol_key_expr().in_(wanted))
        .where(or_(order_drift_expr(), pending, correction))
        .order_by(BrokerOrder.created_at)
    )
    if account_user_id is not None:
        stmt = stmt.where(BrokerOrder.account_user_id == account_user_id)
    rows = list(db.execute(stmt).scalars())
    labels = tracking.owner_labels(db, rows)

    found: dict[str, list[Evidence]] = defaultdict(list)
    for row in rows:
        sign = _sign(row.side)
        filled = row.filled_quantity or 0.0
        owner = {
            "owner_kind": row.owner_kind,
            "owner_id": row.owner_id,
            "owner_label": tracking.owner_label(row, labels),
            "reference": row.client_order_id,
        }
        if row.owner_kind == OrderOwnerKind.ADMIN.value:
            item = Evidence(
                kind="correction",
                at=row.created_at,
                description=f"Account correction: {row.side} {filled:g} ({row.purpose})",
                effect=sign * filled,
                **owner,  # type: ignore[arg-type]
            )
        elif row.booked_at is None:
            item = Evidence(
                kind="pending_order",
                at=row.created_at,
                description=f"{row.side} filled {filled:g} but not booked yet",
                effect=sign * filled,
                **owner,  # type: ignore[arg-type]
            )
        else:
            booked = row.booked_quantity or 0.0
            item = Evidence(
                kind="fill_drift",
                at=row.created_at,
                description=f"{row.side} booked {booked:g} but filled {filled:g}",
                effect=sign * (filled - booked),
                **owner,  # type: ignore[arg-type]
            )
        found[symbol_key(row.ticker)].append(item)
    return found


# Broker evidence ---------------------------------------------------------------------
def _untracked_orders(
    db: Session,
    broker: Broker,
    row: service.PositionRow,
    account_user_id: uuid.UUID | None,
    since: datetime,
) -> list[Evidence]:
    first_stmt = select(func.min(BrokerOrder.created_at))
    if account_user_id is not None:
        first_stmt = first_stmt.where(BrokerOrder.account_user_id == account_user_id)
    first_journaled = db.execute(first_stmt).scalar_one_or_none()
    floor = max(since, first_journaled) if first_journaled is not None else since
    asset_class = AssetClass(row.asset_class)
    orders = [
        o
        for o in broker.list_orders(to_alpaca_symbol(row.symbol, asset_class), floor)
        if o.filled_quantity > 0
    ]
    client_ids = [o.client_order_id for o in orders if o.client_order_id]
    journaled = (
        set(
            db.execute(
                select(BrokerOrder.client_order_id).where(
                    BrokerOrder.client_order_id.in_(client_ids)
                )
            ).scalars()
        )
        if client_ids
        else set()
    )
    return [
        Evidence(
            kind="untracked_order",
            at=o.filled_at or o.submitted_at,
            description=(
                f"{o.side.value} {o.filled_quantity:g} filled at the broker "
                "with no Cadence record"
            ),
            effect=_sign(o.side.value) * o.filled_quantity,
            reference=o.order_id,
        )
        for o in orders
        if o.client_order_id not in journaled
    ]


def _corporate_actions(
    broker: Broker, row: service.PositionRow, since: datetime
) -> list[Evidence]:
    key = symbol_key(row.symbol)
    items: list[Evidence] = []
    for activity in broker.list_account_activities(list(CORPORATE_ACTION_TYPES), since):
        if activity.symbol is None or symbol_key(activity.symbol) != key:
            continue
        name = _CORPORATE_ACTION_NAMES.get(activity.activity_type, activity.activity_type)
        quantity = activity.quantity
        detail = activity.description or name
        items.append(
            Evidence(
                kind="corporate_action",
                at=(
                    datetime(activity.day.year, activity.day.month, activity.day.day, tzinfo=UTC)
                    if activity.day
                    else None
                ),
                description=detail if quantity is not None else f"{detail} (quantity not reported)",
                effect=quantity or 0.0,
                owner_label=name,
                reference=activity.activity_id,
            )
        )
    return items


# Likely source -----------------------------------------------------------------------
def _source_of(item: Evidence) -> LikelySource:
    if item.kind in ("fill_drift", "pending_order"):
        return LikelySource(
            kind="owner",
            label=item.owner_label or "",
            owner_kind=item.owner_kind,
            owner_id=item.owner_id,
        )
    if item.kind == "correction":
        return LikelySource(kind="correction", label=tracking.ACCOUNT_CORRECTION_LABEL)
    if item.kind == "untracked_order":
        return LikelySource(kind="untracked", label="Orders outside Cadence")
    if item.kind == "corporate_action":
        return LikelySource(kind="corporate_action", label=item.owner_label or "Corporate action")
    if item.kind == "fee_residue":
        return LikelySource(kind="fee_residue", label="Crypto fee residue")
    return LikelySource(kind="unexplained", label="Unexplained")


def likely_source(
    evidence: list[Evidence], discrepancy: float, tolerance: float
) -> LikelySource | None:
    """The source whose combined effect in the discrepancy's direction is largest.

    Ties go to a portfolio or bot. ``None`` when nothing pushes in that direction.
    """
    direction = 1.0 if discrepancy > 0 else -1.0
    totals: dict[LikelySource, float] = defaultdict(float)
    for item in evidence:
        totals[_source_of(item)] += item.effect * direction
    ranked = sorted(
        ((score, source.kind == "owner", source) for source, score in totals.items()),
        key=lambda entry: (entry[0], entry[1]),
        reverse=True,
    )
    for score, _, source in ranked:
        if score > tolerance:
            return source
        break
    return None


def journal_likely_source(row: service.PositionRow, evidence: list[Evidence]) -> LikelySource | None:
    """The overview's cheap guess: journal evidence only, no residual."""
    return likely_source(evidence, row.broker_quantity - row.cadence_quantity, _tolerance(row))


# Full attribution --------------------------------------------------------------------
def attribute(
    db: Session,
    broker: Broker,
    row: service.PositionRow,
    *,
    account_user_id: uuid.UUID | None,
    now: datetime | None = None,
) -> Attribution:
    """Explain one mismatched row with journal and (if reachable) broker evidence."""
    key = symbol_key(row.symbol)
    discrepancy = row.broker_quantity - row.cadence_quantity
    tolerance = _tolerance(row)
    evidence = list(journal_evidence(db, account_user_id, [key]).get(key, []))

    since = (now or datetime.now(UTC)) - ATTRIBUTION_WINDOW
    broker_available = True
    try:
        broker_items = [
            *_untracked_orders(db, broker, row, account_user_id, since),
            *_corporate_actions(broker, row, since),
        ]
    except BrokerError:
        broker_available = False
        broker_items = []
    evidence.extend(broker_items)

    residual = discrepancy - sum(item.effect for item in evidence)
    if abs(residual) > tolerance:
        fee_residue = (
            row.asset_class == AssetClass.CRYPTO.value
            and row.status == "shortfall"
            and row.broker_quantity > tolerance
            and residual < 0
            and -residual <= service.WRITE_OFF_TOLERANCE * row.cadence_quantity
        )
        evidence.append(
            Evidence(
                kind="fee_residue" if fee_residue else "unexplained",
                at=None,
                description=(
                    "Crypto fee taken in the coin"
                    if fee_residue
                    else "Not explained by any order or corporate action"
                ),
                effect=residual,
            )
        )
    evidence.sort(key=lambda item: (item.at is None, item.at or datetime.min.replace(tzinfo=UTC)))
    return Attribution(
        symbol=row.symbol,
        status=row.status,
        broker_quantity=row.broker_quantity,
        cadence_quantity=row.cadence_quantity,
        discrepancy=discrepancy,
        evidence=evidence,
        likely_source=likely_source(evidence, discrepancy, tolerance),
        broker_evidence_available=broker_available,
    )
