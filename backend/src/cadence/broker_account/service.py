"""Broker-account overview, Cadence reconciliation, and orphan flattening.

Cadence's ledgers are the source of truth for what each AI portfolio and strategy bot
owns; the broker account they all share is never consulted for that. This module puts
the two side by side:

- the **committed-cash check** sums the cash Cadence believes is spoken for and compares
  it with the account's real cash;
- the **positions comparison** matches the broker's holdings against every Cadence
  ledger per symbol and classifies each symbol (matched / orphan / shortfall / short);
- **flattening** sells the orphan excess — the shares no Cadence record claims — after
  recomputing it from live data, never from a client-supplied quantity.

Corrective orders (flatten/restore) are journaled as account corrections.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from cadence.assets.category import AssetCategory
from cadence.assets.models import Asset
from cadence.bot_orchestrator.constants import OrchestratorStatus
from cadence.bot_orchestrator.models import BotOrchestrator
from cadence.broker.base import Broker, BrokerError
from cadence.broker.models import AssetClass, Order, OrderStatus, Position
from cadence.broker.symbols import symbol_key
from cadence.orders import journal, tracking
from cadence.orders.gateway import OrderGateway
from cadence.orders.models import BrokerOrder, OrderOwnerKind
from cadence.orders.reconcile import ReconcileResult, reconcile_orders
from cadence.paper_trading.constants import SessionStatus
from cadence.paper_trading.models import PaperTradingSession, SessionPosition
from cadence.portfolios.models import Portfolio
from cadence.strategy_bots.constants import BotSessionStatus
from cadence.strategy_bots.models import BotPosition, BotSession
from cadence.strategy_bots.service import bot_display_name

if TYPE_CHECKING:
    from cadence.broker_account.assignments import AssignmentView
    from cadence.broker_account.attribution import LikelySource

_logger = logging.getLogger(__name__)

# Quantities are floats (crypto and fractional equities); differences below this are
# treated as equal.
QUANTITY_EPSILON = 1e-6
# Alpaca accepts at most 9 decimal places on an order quantity.
_ORDER_QTY_DECIMALS = 9
#: The broker's minimum value for a crypto order (it rejects smaller ones).
MIN_CRYPTO_ORDER_USD = 10.0
#: A crypto shortfall up to this fraction of Cadence's quantity is fee residue that can
#: be written off (the broker charges its crypto buy fee in the coin received).
WRITE_OFF_TOLERANCE = 0.01
# How long a short's cover is waited on before the long part of a restore is sent.
_FILL_POLL_ATTEMPTS = 10
_FILL_POLL_INTERVAL_SECONDS = 0.5

PositionStatus = Literal["matched", "orphan", "shortfall", "short"]
ContributorKind = Literal["portfolio", "bot", "orchestrator", "returning_bot"]
FlattenResult = Literal["sold", "bought", "written_off", "skipped", "failed"]


# Result shapes --------------------------------------------------------------
@dataclass(frozen=True)
class AccountFigures:
    cash: float
    #: Alpaca's margin buying power (up to 4× equity intraday).
    buying_power: float
    portfolio_value: float
    currency: str
    #: What can be bought without margin; ``None`` when the broker does not report it.
    cash_buying_power: float | None = None


@dataclass(frozen=True)
class CashContributor:
    kind: ContributorKind
    id: str
    label: str
    amount: float


@dataclass(frozen=True)
class CashCheck:
    contributors: list[CashContributor]
    committed_total: float
    #: Free cash: the reported cash minus short-sale proceeds.
    account_cash: float
    difference: float
    shortfall: bool
    #: Cash as the broker reports it (inflated by any short-sale proceeds).
    reported_cash: float = 0.0
    #: Proceeds of short sales held in the reported cash (absolute short market value).
    short_proceeds: float = 0.0


@dataclass(frozen=True)
class OpenOrder:
    order_id: str | None
    symbol: str
    side: str
    quantity: float
    order_type: str
    status: str
    submitted_at: datetime | None


@dataclass(frozen=True)
class PositionRow:
    symbol: str
    asset_class: str
    broker_quantity: float
    cadence_quantity: float
    orphan_quantity: float
    market_value: float | None
    status: PositionStatus
    pending_order: bool
    flattenable: bool
    #: A shortfall or short with no open order: buying ``restore_quantity`` makes the
    #: account hold exactly what Cadence tracks.
    restorable: bool = False
    restore_quantity: float = 0.0
    #: A crypto shortfall within the fee tolerance: Cadence's records can be lowered by
    #: ``write_off_quantity`` to the account's holding (no order).
    write_off_eligible: bool = False
    write_off_quantity: float = 0.0
    #: Journal-only guess at where the discrepancy comes from (mismatched rows only).
    likely_source: LikelySource | None = None
    #: The open manual assignment of this discrepancy, if any.
    assignment: AssignmentView | None = None
    #: An order for this symbol is journaled but not yet booked: the difference may be
    #: that fill, so no fix is offered until reconciliation books it.
    awaiting_booking: bool = False


@dataclass(frozen=True)
class UnresolvedOrder:
    client_order_id: str
    owner_kind: str
    owner_label: str
    ticker: str
    side: str
    quantity: float
    state: str
    broker_status: str | None
    error: str | None
    created_at: datetime


@dataclass(frozen=True)
class AccountOverview:
    broker_available: bool
    reason: str | None = None
    account: AccountFigures | None = None
    cash_check: CashCheck | None = None
    open_orders: list[OpenOrder] = field(default_factory=list)
    positions: list[PositionRow] = field(default_factory=list)
    unresolved_orders: list[UnresolvedOrder] = field(default_factory=list)


@dataclass(frozen=True)
class FlattenOutcome:
    symbol: str
    result: FlattenResult
    quantity: float | None = None
    order_id: str | None = None
    reason: str | None = None


# Cadence's books -------------------------------------------------------------
def _owned_sessions(owner: uuid.UUID) -> Select[tuple[uuid.UUID]]:
    """Ids of the paper-trading sessions whose portfolio ``owner`` owns."""
    return (
        select(PaperTradingSession.id)
        .join(Portfolio, Portfolio.id == PaperTradingSession.portfolio_id)
        .where(Portfolio.owner_user_id == owner)
    )


def _owned_bots(owner: uuid.UUID) -> Select[tuple[uuid.UUID]]:
    return select(BotSession.id).where(BotSession.owner_user_id == owner)


def _cadence_quantities(
    db: Session, owner: uuid.UUID | None = None
) -> dict[str, tuple[str, float, AssetClass]]:
    """Σ quantity per symbol key over every AI ledger and every bot (any status).

    ``owner`` limits the books to one user's sessions and bots — the holdings that live
    in that user's brokerage account.

    Inactive owners count too: a stopped bot not yet flattened still owns its shares,
    so nothing any Cadence record claims is ever called an orphan. Values are
    ``(display ticker, quantity, asset class)`` — the class from the asset universe
    (crypto iff its category is crypto), so a symbol the account no longer holds can
    still be bought back in the right class.
    """
    crypto = set(
        db.execute(
            select(Asset.ticker).where(Asset.category == AssetCategory.CRYPTO.value)
        ).scalars()
    )
    totals: dict[str, tuple[str, float, AssetClass]] = {}
    ledger = select(SessionPosition.ticker, SessionPosition.quantity)
    bot_positions = select(BotPosition.ticker, BotPosition.quantity)
    if owner is not None:
        ledger = ledger.where(SessionPosition.session_id.in_(_owned_sessions(owner)))
        bot_positions = bot_positions.where(BotPosition.bot_session_id.in_(_owned_bots(owner)))
    rows: Iterable[tuple[str, float]] = [
        *db.execute(ledger).tuples(),
        *db.execute(bot_positions).tuples(),
    ]
    for ticker, quantity in rows:
        key = symbol_key(ticker)
        display, held, cls = totals.get(
            key,
            (ticker, 0.0, AssetClass.CRYPTO if ticker in crypto else AssetClass.EQUITY),
        )
        totals[key] = (display, held + quantity, cls)
    return totals


def committed_cash(
    db: Session,
    account_cash: float,
    *,
    short_proceeds: float = 0.0,
    owner: uuid.UUID | None = None,
) -> CashCheck:
    """Cash Cadence considers spoken for, itemised, against the account's free cash.

    ``account_cash`` is the cash the broker reports; ``short_proceeds`` (the absolute
    market value of short positions) is subtracted from it, because the proceeds of a
    short sale sit in the reported cash but are owed back. ``owner`` limits the
    contributors to one user's sessions, bots and orchestrators (their account).
    """
    reported_cash = account_cash
    account_cash = reported_cash - short_proceeds
    contributors: list[CashContributor] = []

    session_stmt = (
        select(PaperTradingSession)
        .where(PaperTradingSession.status != SessionStatus.STOPPED.value)
        .where(PaperTradingSession.archived_at.is_(None))
        .order_by(PaperTradingSession.created_at)
    )
    if owner is not None:
        session_stmt = session_stmt.where(PaperTradingSession.id.in_(_owned_sessions(owner)))
    sessions = db.execute(session_stmt).scalars()
    for row in sessions:
        cost = sum(p.quantity * p.avg_cost for p in row.positions)
        contributors.append(
            CashContributor(
                kind="portfolio",
                id=str(row.id),
                label=row.portfolio_name or row.strategy_key,
                amount=row.allocated_capital + row.total_pnl - row.total_fees - cost,
            )
        )

    bot_stmt = select(BotSession).order_by(BotSession.created_at)
    if owner is not None:
        bot_stmt = bot_stmt.where(BotSession.owner_user_id == owner)
    bots = db.execute(bot_stmt).scalars()
    for bot in bots:
        if bot.status == BotSessionStatus.ACTIVE.value:
            kind: ContributorKind = "bot"
        elif bot.orchestrator_id is not None and bot.capital_returned_at is None:
            # Stopped orchestrator bot whose cash has not flowed back to the pool yet.
            kind = "returning_bot"
        else:
            continue
        contributors.append(
            CashContributor(kind=kind, id=str(bot.id), label=bot_display_name(bot), amount=bot.cash)
        )

    orchestrator_stmt = (
        select(BotOrchestrator)
        .where(BotOrchestrator.status == OrchestratorStatus.ACTIVE.value)
        .order_by(BotOrchestrator.created_at)
    )
    if owner is not None:
        orchestrator_stmt = orchestrator_stmt.where(BotOrchestrator.owner_user_id == owner)
    orchestrators = db.execute(orchestrator_stmt).scalars()
    for orchestrator in orchestrators:
        contributors.append(
            CashContributor(
                kind="orchestrator",
                id=str(orchestrator.id),
                label=orchestrator.label,
                amount=orchestrator.free_capital,
            )
        )

    total = sum(c.amount for c in contributors)
    difference = account_cash - total
    return CashCheck(
        contributors=contributors,
        committed_total=total,
        account_cash=account_cash,
        difference=difference,
        shortfall=difference < -QUANTITY_EPSILON,
        reported_cash=reported_cash,
        short_proceeds=short_proceeds,
    )


# Positions comparison --------------------------------------------------------
def _classify(broker_qty: float, cadence_qty: float) -> PositionStatus:
    if broker_qty < -QUANTITY_EPSILON:
        return "short"
    if broker_qty - cadence_qty > QUANTITY_EPSILON:
        return "orphan"
    if cadence_qty - broker_qty > QUANTITY_EPSILON:
        return "shortfall"
    return "matched"


def compare_positions(
    broker_positions: list[Position],
    cadence: dict[str, tuple[str, float, AssetClass]],
    open_orders: list[Order],
    awaiting_booking: frozenset[str] = frozenset(),
) -> list[PositionRow]:
    """One row per symbol held by the broker or tracked by Cadence, sorted by symbol.

    ``awaiting_booking`` holds the symbol keys with an unbooked journaled order; their
    rows are offered no fix action.
    """
    pending = {symbol_key(o.symbol) for o in open_orders}
    held = {symbol_key(p.symbol): p for p in broker_positions}

    rows: list[PositionRow] = []
    for key in sorted(held.keys() | cadence.keys()):
        position = held.get(key)
        display, cadence_qty, cadence_class = cadence.get(key, ("", 0.0, AssetClass.EQUITY))
        broker_qty = position.quantity if position is not None else 0.0
        status = _classify(broker_qty, cadence_qty)
        orphan_qty = broker_qty - cadence_qty if status == "orphan" else 0.0
        restore_qty = cadence_qty - broker_qty if status in ("shortfall", "short") else 0.0
        has_pending = key in pending
        unbooked = key in awaiting_booking
        blocked = has_pending or unbooked
        asset_class = (
            position.asset_class
            if position is not None and position.asset_class is not None
            else cadence_class
        )
        # Fee residue: the broker took its crypto buy fee in the coin, so Cadence's
        # records sit marginally above the holding. Written off, never bought back.
        write_off = (
            asset_class is AssetClass.CRYPTO
            and status == "shortfall"
            and broker_qty > QUANTITY_EPSILON
            and restore_qty <= WRITE_OFF_TOLERANCE * cadence_qty
            and not blocked
        )
        rows.append(
            PositionRow(
                symbol=position.symbol if position is not None else display,
                asset_class=asset_class.value,
                broker_quantity=broker_qty,
                cadence_quantity=cadence_qty,
                orphan_quantity=orphan_qty,
                market_value=position.market_value if position is not None else None,
                status=status,
                pending_order=has_pending,
                flattenable=status == "orphan" and not blocked,
                restorable=restore_qty > QUANTITY_EPSILON and not blocked and not write_off,
                restore_quantity=restore_qty,
                write_off_eligible=write_off,
                write_off_quantity=restore_qty if write_off else 0.0,
                awaiting_booking=unbooked,
            )
        )
    return rows


def _open_order(order: Order) -> OpenOrder:
    return OpenOrder(
        order_id=order.order_id,
        symbol=order.symbol,
        side=order.side.value,
        quantity=order.quantity,
        order_type=order.order_type.value,
        status=order.status.value,
        submitted_at=order.submitted_at,
    )


# Overview --------------------------------------------------------------------
def _short_proceeds(positions: list[Position]) -> float:
    """Absolute market value of the short positions (proceeds owed back)."""
    return sum(
        abs(p.market_value or p.quantity * (p.current_price or p.avg_cost))
        for p in positions
        if p.quantity < -QUANTITY_EPSILON
    )


def free_capital(db: Session, broker: Broker, *, owner: uuid.UUID) -> float | None:
    """The owner's free capital, as the dashboard's Broker account tile shows it.

    The cash-check difference capped by the account's buying power (the lower of
    margin and cash buying power). ``None`` when the broker cannot be read.
    """
    try:
        info = broker.get_account_info()
        positions = broker.get_positions()
    except BrokerError:
        _logger.warning("free capital: broker unavailable", exc_info=True)
        return None
    check = committed_cash(
        db, info.cash_balance, short_proceeds=_short_proceeds(positions), owner=owner
    )
    cash_buying_power = (
        info.cash_buying_power if info.cash_buying_power is not None else info.buying_power
    )
    return min(check.difference, min(info.buying_power, cash_buying_power))


def account_overview(
    db: Session, broker: Broker, *, owner: uuid.UUID | None = None
) -> AccountOverview:
    """Live account figures, cash check, open orders and positions comparison.

    A broker failure yields ``broker_available=False`` with a non-secret reason and no
    figures, rather than an error or stale data. ``owner`` is the account holder:
    Cadence's side of the comparison is that user's own sessions and bots.
    """
    try:
        info = broker.get_account_info()
        positions = broker.get_positions()
        orders = broker.get_open_orders()
    except BrokerError as exc:
        _logger.warning("account overview: broker unavailable", exc_info=True)
        return AccountOverview(broker_available=False, reason=str(exc) or "Broker error")

    short_proceeds = _short_proceeds(positions)
    return AccountOverview(
        broker_available=True,
        account=AccountFigures(
            cash=info.cash_balance,
            buying_power=info.buying_power,
            portfolio_value=info.portfolio_value,
            currency=info.currency,
            cash_buying_power=info.cash_buying_power,
        ),
        cash_check=committed_cash(
            db, info.cash_balance, short_proceeds=short_proceeds, owner=owner
        ),
        open_orders=[_open_order(o) for o in orders],
        positions=_explain(
            db,
            compare_positions(
                positions, _cadence_quantities(db, owner), orders, unbooked_symbols(db, owner)
            ),
            owner,
        ),
        unresolved_orders=unresolved_orders(db, owner),
    )


def _explain(db: Session, rows: list[PositionRow], owner: uuid.UUID | None) -> list[PositionRow]:
    """Add each mismatched row's journal-only likely source and open assignment.

    Also closes the assignments whose symbol is now matched or of another kind.
    """
    from cadence.broker_account import assignments, attribution

    mismatched = [r for r in rows if r.status != "matched"]
    evidence = attribution.journal_evidence(db, owner, {symbol_key(r.symbol) for r in mismatched})
    assigned = assignments.sync_open(db, owner, rows) if owner is not None else {}
    explained: list[PositionRow] = []
    for row in rows:
        key = symbol_key(row.symbol)
        if row.status != "matched":
            row = replace(
                row,
                likely_source=attribution.journal_likely_source(row, evidence.get(key, [])),
                assignment=assigned.get(key),
            )
        explained.append(row)
    return explained


def _owned_unresolved(db: Session, owner: uuid.UUID | None) -> list[BrokerOrder]:
    return [
        row
        for row in journal.list_unresolved(db)
        if owner is None or row.account_user_id == owner
    ]


def unbooked_symbols(db: Session, owner: uuid.UUID | None = None) -> frozenset[str]:
    """Symbol keys (ticker and broker symbol) of ``owner``'s unbooked journaled orders."""
    return frozenset(
        symbol_key(symbol)
        for row in _owned_unresolved(db, owner)
        for symbol in (row.ticker, row.broker_symbol)
    )


def unresolved_orders(db: Session, owner: uuid.UUID | None = None) -> list[UnresolvedOrder]:
    """Journaled orders not yet booked or closed out, with a readable owner name.

    ``owner`` limits the list to the orders placed on that user's account.
    """
    rows = _owned_unresolved(db, owner)
    labels = tracking.owner_labels(db, rows)
    return [
        UnresolvedOrder(
            client_order_id=row.client_order_id,
            owner_kind=row.owner_kind,
            owner_label=tracking.owner_label(row, labels),
            ticker=row.ticker,
            side=row.side,
            quantity=row.quantity,
            state=row.state,
            broker_status=row.broker_status,
            error=row.error,
            created_at=row.created_at,
        )
        for row in rows
    ]


def reconcile_now(
    db: Session, broker: Broker, *, owner: uuid.UUID | None = None
) -> ReconcileResult:
    """Run order reconciliation (the Account page's "Reconcile now" action).

    ``owner`` limits it to the orders on that user's account, the one ``broker`` reads.
    """
    return reconcile_orders(db, broker, account_user_id=owner)


# Flattening and restoring ------------------------------------------------------
def flatten_orphans(
    db: Session,
    broker: Broker,
    *,
    symbol: str | None = None,
    account_user_id: uuid.UUID | None = None,
) -> list[FlattenOutcome]:
    """Sell the recomputed orphan excess for ``symbol`` (or every orphan when ``None``).

    The comparison is rebuilt from live broker data and current Cadence records, so
    only the excess no Cadence record claims is ever sold. Symbols that are no longer
    orphans, have an open order, or are equities while the market is closed are
    skipped; a broker rejection is reported for that symbol and the rest still run.
    Nothing is written to any Cadence ledger. Raises :class:`BrokerError` when the
    broker cannot be read at all.
    """
    return _adjust(
        db, broker, symbol=symbol, restore=False, account_user_id=account_user_id
    )


def restore_positions(
    db: Session,
    broker: Broker,
    *,
    symbol: str | None = None,
    account_user_id: uuid.UUID | None = None,
) -> list[FlattenOutcome]:
    """Buy back shortfalls and shorts so the account holds exactly what Cadence tracks.

    Mirrors :func:`flatten_orphans`: recomputed at execution, never a caller quantity;
    skips symbols no longer short of Cadence's quantity, with an open order, or equities
    while the market is closed; per-symbol rejections are reported, the rest still run.
    The purchases are journaled account corrections and touch no Cadence ledger.
    """
    return _adjust(
        db, broker, symbol=symbol, restore=True, account_user_id=account_user_id
    )


def _adjust(
    db: Session,
    broker: Broker,
    *,
    symbol: str | None,
    restore: bool,
    account_user_id: uuid.UUID | None = None,
) -> list[FlattenOutcome]:
    positions = broker.get_positions()
    orders = broker.get_open_orders()
    # The account is the caller's: compare it with their own books only.
    cadence = _cadence_quantities(db, account_user_id)
    rows = compare_positions(positions, cadence, orders, unbooked_symbols(db, account_user_id))
    by_key = {symbol_key(p.symbol): p for p in positions}
    eligible_statuses = ("shortfall", "short") if restore else ("orphan",)

    if symbol is None:
        targets = [r for r in rows if r.status in eligible_statuses]
    else:
        wanted = symbol_key(symbol)
        targets = [r for r in rows if symbol_key(r.symbol) == wanted]
        if not targets:
            return [FlattenOutcome(symbol=symbol, result="skipped", reason="not_found")]

    gateway = OrderGateway(
        broker, owner_kind=OrderOwnerKind.ADMIN, account_user_id=account_user_id
    )
    market_open: bool | None = None
    outcomes: list[FlattenOutcome] = []
    for row in targets:
        if row.status not in eligible_statuses:
            outcomes.append(_skipped(row.symbol, "not_short" if restore else "not_orphan"))
            continue
        if row.pending_order:
            outcomes.append(_skipped(row.symbol, "pending_order"))
            continue
        if row.awaiting_booking:
            outcomes.append(_skipped(row.symbol, "awaiting_booking"))
            continue
        asset_class = AssetClass(row.asset_class)
        if asset_class == AssetClass.EQUITY:
            if market_open is None:
                market_open = broker.is_market_open()
            if not market_open:
                outcomes.append(_skipped(row.symbol, "market_closed"))
                continue
        key = symbol_key(row.symbol)
        held = by_key.get(key)
        broker_symbol = held.symbol if held is not None else row.symbol
        ticker = cadence[key][0] if key in cadence else broker_symbol
        if asset_class is AssetClass.CRYPTO:
            amount = row.restore_quantity if restore else row.orphan_quantity
            if _notional(broker, held, broker_symbol, amount) < MIN_CRYPTO_ORDER_USD:
                outcomes.append(_skipped(row.symbol, "below_minimum"))
                continue
        if restore and row.status == "short":
            # A single order may not take a position from short to long: cover first,
            # then buy Cadence's quantity once the cover has filled.
            outcomes.append(
                _restore_short(
                    gateway,
                    row,
                    ticker=ticker,
                    broker_symbol=broker_symbol,
                    asset_class=asset_class,
                )
            )
            continue
        quantity = round(
            row.restore_quantity if restore else row.orphan_quantity, _ORDER_QTY_DECIMALS
        )
        purpose = "admin_restore" if restore else "admin_flatten"
        place = gateway.buy if restore else gateway.sell
        try:
            order = place(
                ticker,
                quantity,
                purpose=purpose,
                asset_class=asset_class,
                broker_symbol=broker_symbol,
            )
        except BrokerError as exc:
            _logger.warning(
                "account %s: %s %s rejected", purpose, quantity, broker_symbol, exc_info=True
            )
            outcomes.append(
                FlattenOutcome(
                    symbol=row.symbol, result="failed", quantity=quantity, reason=str(exc)
                )
            )
            continue
        _logger.info("account %s: %s %s (order %s)", purpose, quantity, broker_symbol, order.order_id)
        outcomes.append(
            FlattenOutcome(
                symbol=row.symbol,
                result="bought" if restore else "sold",
                quantity=quantity,
                order_id=order.order_id,
            )
        )
    _close_fixed(db, account_user_id, outcomes)
    return outcomes


def _close_fixed(
    db: Session, account_user_id: uuid.UUID | None, outcomes: list[FlattenOutcome]
) -> None:
    """Close the open assignments of the symbols an action acted on (reason ``fixed``)."""
    from cadence.broker_account import assignments

    acted = [o.symbol for o in outcomes if o.result in ("sold", "bought", "written_off")]
    if account_user_id is None or not acted:
        return
    assignments.close_fixed(db, account_user_id, acted)
    db.commit()


def _restore_short(
    gateway: OrderGateway,
    row: PositionRow,
    *,
    ticker: str,
    broker_symbol: str,
    asset_class: AssetClass,
) -> FlattenOutcome:
    """Restore a short row in two orders: cover the short, then buy Cadence's quantity.

    The broker caps a buy against a short at the short quantity (it will not flip a
    position from short to long in one order), so the long part is a second order sent
    only once the cover has filled. A cover still working after the wait is reported so
    the operator can run Restore again, which then sees a plain shortfall.
    """
    cover = round(-row.broker_quantity, _ORDER_QTY_DECIMALS)
    long_part = round(row.cadence_quantity, _ORDER_QTY_DECIMALS)
    try:
        covered = _await_fill(
            gateway.broker,
            gateway.buy(
                ticker,
                cover,
                purpose="admin_restore_cover",
                asset_class=asset_class,
                broker_symbol=broker_symbol,
            ),
        )
    except BrokerError as exc:
        _logger.warning("account restore: cover of %s %s rejected", cover, broker_symbol)
        return FlattenOutcome(symbol=row.symbol, result="failed", quantity=cover, reason=str(exc))
    if long_part <= QUANTITY_EPSILON:
        return FlattenOutcome(
            symbol=row.symbol, result="bought", quantity=cover, order_id=covered.order_id
        )
    if covered.status is not OrderStatus.FILLED:
        return FlattenOutcome(
            symbol=row.symbol,
            result="bought",
            quantity=cover,
            order_id=covered.order_id,
            reason=(
                f"cover of {cover:g} still filling; run Restore again to buy the "
                f"remaining {long_part:g}"
            ),
        )
    try:
        bought = gateway.buy(
            ticker,
            long_part,
            purpose="admin_restore",
            asset_class=asset_class,
            broker_symbol=broker_symbol,
        )
    except BrokerError as exc:
        _logger.warning("account restore: buying %s %s rejected", long_part, broker_symbol)
        return FlattenOutcome(
            symbol=row.symbol,
            result="failed",
            quantity=cover,
            order_id=covered.order_id,
            reason=f"covered {cover:g}; buying the remaining {long_part:g} failed: {exc}",
        )
    _logger.info("account restore: covered %s and bought %s %s", cover, long_part, broker_symbol)
    return FlattenOutcome(
        symbol=row.symbol,
        result="bought",
        quantity=round(cover + long_part, _ORDER_QTY_DECIMALS),
        order_id=bought.order_id,
    )


def _await_fill(broker: Broker, order: Order) -> Order:
    """Poll ``order`` until it is terminal or the bounded wait runs out."""
    for _ in range(_FILL_POLL_ATTEMPTS):
        if order.is_complete or order.order_id is None:
            return order
        time.sleep(_FILL_POLL_INTERVAL_SECONDS)
        try:
            refreshed = broker.get_order(order.order_id)
        except BrokerError as exc:
            _logger.warning("fill poll for order %s failed: %s", order.order_id, exc)
            continue
        if refreshed is not None:
            order = refreshed
    return order


def _notional(broker: Broker, held: Position | None, broker_symbol: str, quantity: float) -> float:
    """Approximate USD value of ``quantity`` of a crypto symbol (position price, else quote)."""
    price: float | None = None
    if held is not None:
        price = held.current_price or (
            abs(held.market_value / held.quantity) if held.market_value and held.quantity else None
        )
    if not price:
        try:
            quote = broker.get_quote(broker_symbol, AssetClass.CRYPTO)
            price = quote.last if quote.last is not None else quote.mid
        except BrokerError:
            price = None
    # Unknown price: let the broker decide rather than silently skipping.
    return quantity * price if price else float("inf")


# Write-off ---------------------------------------------------------------------------
def write_off_positions(
    db: Session,
    broker: Broker,
    *,
    symbol: str | None = None,
    owner: uuid.UUID | None = None,
) -> list[FlattenOutcome]:
    """Lower AI-portfolio crypto ledgers to the account's holding where only fee residue differs.

    Recomputed at execution from live data. For each eligible coin (crypto shortfall of
    at most :data:`WRITE_OFF_TOLERANCE` of Cadence's quantity, no open order) the gap is
    split across the AI portfolios holding it in proportion to their ledger quantities,
    at unchanged average cost. No order is sent. Raises :class:`BrokerError` when the
    broker cannot be read.
    """
    positions = broker.get_positions()
    orders = broker.get_open_orders()
    rows = compare_positions(
        positions, _cadence_quantities(db, owner), orders, unbooked_symbols(db, owner)
    )
    if symbol is None:
        targets = [r for r in rows if r.write_off_eligible]
    else:
        wanted = symbol_key(symbol)
        targets = [r for r in rows if symbol_key(r.symbol) == wanted]
        if not targets:
            return [FlattenOutcome(symbol=symbol, result="skipped", reason="not_found")]

    outcomes: list[FlattenOutcome] = []
    for row in targets:
        if row.awaiting_booking:
            outcomes.append(_skipped(row.symbol, "awaiting_booking"))
            continue
        if not row.write_off_eligible:
            outcomes.append(_skipped(row.symbol, "not_eligible"))
            continue
        key = symbol_key(row.symbol)
        ledger_stmt = select(SessionPosition)
        if owner is not None:
            ledger_stmt = ledger_stmt.where(SessionPosition.session_id.in_(_owned_sessions(owner)))
        ledgers = [p for p in db.execute(ledger_stmt).scalars() if symbol_key(p.ticker) == key]
        total = sum(p.quantity for p in ledgers)
        remaining = row.write_off_quantity
        for index, ledger in enumerate(ledgers):
            share = (
                remaining
                if index == len(ledgers) - 1
                else round(row.write_off_quantity * ledger.quantity / total, _ORDER_QTY_DECIMALS)
            )
            ledger.quantity = round(ledger.quantity - share, _ORDER_QTY_DECIMALS)
            remaining -= share
        db.commit()
        _logger.info(
            "account write-off: lowered %s by %s across %d ledgers",
            row.symbol,
            row.write_off_quantity,
            len(ledgers),
        )
        outcomes.append(
            FlattenOutcome(symbol=row.symbol, result="written_off", quantity=row.write_off_quantity)
        )
    _close_fixed(db, owner, outcomes)
    return outcomes


def _skipped(symbol: str, reason: str) -> FlattenOutcome:
    _logger.info("account: skipped %s (%s)", symbol, reason)
    return FlattenOutcome(symbol=symbol, result="skipped", reason=reason)
