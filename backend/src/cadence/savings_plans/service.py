"""Savings-plan management and the booking of due payments."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import ColumnElement, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from cadence.ai_portfolio.constants import MANAGED_STRATEGY_KEYS
from cadence.broker.base import Broker
from cadence.broker_account.service import free_capital
from cadence.notify.base import Notifier
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import SessionStatus
from cadence.paper_trading.models import PaperTradingSession
from cadence.portfolios.models import Portfolio
from cadence.savings_plans import notifications
from cadence.savings_plans.constants import PaymentOutcome, SavingsPlanFrequency
from cadence.savings_plans.errors import (
    SavingsPlanExistsError,
    SavingsPlanNotAllowedError,
    SavingsPlanNotFoundError,
)
from cadence.savings_plans.models import SavingsPlanPayment, SessionSavingsPlan
from cadence.savings_plans.schedule import (
    SavingsPlanTerms,
    next_payment_date,
    today_et,
    validate_terms,
)

logger = logging.getLogger(__name__)

# Tolerance for comparing dollar amounts stored as floats.
_CENT_EPSILON = 1e-6


@dataclass(frozen=True)
class BookingResult:
    """How many of an owner's due payments a run booked and skipped."""

    booked: int = 0
    skipped: int = 0


def _ensure_plannable(row: PaperTradingSession) -> None:
    if row.strategy_key not in MANAGED_STRATEGY_KEYS:
        raise SavingsPlanNotAllowedError("savings plans are only available for AI-managed and rules-based portfolios")
    if row.status == SessionStatus.STOPPED.value:
        raise SavingsPlanNotAllowedError("the portfolio is stopped")
    if row.archived_at is not None:
        raise SavingsPlanNotAllowedError("the portfolio is archived")


def _first_date(terms: SavingsPlanTerms, today: date) -> date:
    return next_payment_date(terms.frequency, terms.weekday, terms.day_of_month, today)


def add_plan(
    db: Session, row: PaperTradingSession, terms: SavingsPlanTerms, *, today: date
) -> SessionSavingsPlan:
    """Attach a new active plan to ``row`` without committing."""
    validate_terms(terms)
    _ensure_plannable(row)
    if get_plan_or_none(db, row.id) is not None:
        raise SavingsPlanExistsError("the portfolio already has a savings plan")
    plan = SessionSavingsPlan(
        session_id=row.id,
        amount=terms.amount,
        frequency=SavingsPlanFrequency(terms.frequency),
        weekday=terms.weekday,
        day_of_month=terms.day_of_month,
        active=True,
        next_payment_date=_first_date(terms, today),
    )
    row.savings_plan = plan
    db.flush()
    return plan


def create_plan(
    db: Session,
    *,
    session_id: uuid.UUID,
    terms: SavingsPlanTerms,
    today: date | None = None,
) -> SessionSavingsPlan:
    """Create the session's plan. Raises if the session is missing or already has one."""
    row = paper_service.get_session(db, session_id)
    plan = add_plan(db, row, terms, today=today or today_et())
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise SavingsPlanExistsError("the portfolio already has a savings plan") from exc
    db.refresh(plan)
    return plan


def get_plan_or_none(db: Session, session_id: uuid.UUID) -> SessionSavingsPlan | None:
    return db.execute(
        select(SessionSavingsPlan).where(SessionSavingsPlan.session_id == session_id)
    ).scalar_one_or_none()


def get_plan(db: Session, session_id: uuid.UUID) -> SessionSavingsPlan:
    """The session's plan. Raises if the session or its plan does not exist."""
    paper_service.get_session(db, session_id)
    plan = get_plan_or_none(db, session_id)
    if plan is None:
        raise SavingsPlanNotFoundError("the portfolio has no savings plan")
    return plan


def update_plan(
    db: Session,
    *,
    session_id: uuid.UUID,
    terms: SavingsPlanTerms,
    active: bool,
    today: date | None = None,
) -> SessionSavingsPlan:
    """Replace the plan's terms and active flag.

    The next payment date is recomputed from today when the frequency or day changes
    or a paused plan is resumed; an amount-only change keeps it.
    """
    validate_terms(terms)
    row = paper_service.get_session(db, session_id)
    plan = get_plan_or_none(db, session_id)
    if plan is None:
        raise SavingsPlanNotFoundError("the portfolio has no savings plan")
    _ensure_plannable(row)
    schedule_changed = (
        plan.frequency != terms.frequency
        or plan.weekday != terms.weekday
        or plan.day_of_month != terms.day_of_month
    )
    resumed = active and not plan.active
    plan.amount = terms.amount
    plan.frequency = SavingsPlanFrequency(terms.frequency)
    plan.weekday = terms.weekday
    plan.day_of_month = terms.day_of_month
    plan.active = active
    if schedule_changed or resumed:
        plan.next_payment_date = _first_date(terms, today or today_et())
    db.commit()
    db.refresh(plan)
    return plan


def delete_plan(db: Session, *, session_id: uuid.UUID) -> None:
    """Remove the session's plan; its payment records and contributions stay."""
    row = paper_service.get_session(db, session_id)
    if get_plan_or_none(db, session_id) is None:
        raise SavingsPlanNotFoundError("the portfolio has no savings plan")
    row.savings_plan = None
    db.commit()


def list_payments(
    db: Session, *, session_id: uuid.UUID, limit: int
) -> list[SavingsPlanPayment]:
    """The session's payment records, newest first."""
    paper_service.get_session(db, session_id)
    return list(
        db.execute(
            select(SavingsPlanPayment)
            .where(SavingsPlanPayment.session_id == session_id)
            .order_by(
                SavingsPlanPayment.payment_date.desc(), SavingsPlanPayment.created_at.desc()
            )
            .limit(limit)
        ).scalars()
    )


# Booking -------------------------------------------------------------------------
def _due_conditions(today: date) -> tuple[ColumnElement[bool], ...]:
    return (
        SessionSavingsPlan.active.is_(True),
        SessionSavingsPlan.next_payment_date <= today,
        PaperTradingSession.status != SessionStatus.STOPPED.value,
        PaperTradingSession.archived_at.is_(None),
    )


def due_plan_owners(db: Session, today: date) -> list[uuid.UUID]:
    """The owners with at least one due plan, in a stable order."""
    owners = db.execute(
        select(Portfolio.owner_user_id)
        .join(PaperTradingSession, PaperTradingSession.portfolio_id == Portfolio.id)
        .join(SessionSavingsPlan, SessionSavingsPlan.session_id == PaperTradingSession.id)
        .where(*_due_conditions(today))
        .distinct()
    ).scalars()
    return sorted(owners, key=str)


def _due_plan_ids(db: Session, owner: uuid.UUID, today: date) -> list[uuid.UUID]:
    return list(
        db.execute(
            select(SessionSavingsPlan.id)
            .join(PaperTradingSession, PaperTradingSession.id == SessionSavingsPlan.session_id)
            .join(Portfolio, Portfolio.id == PaperTradingSession.portfolio_id)
            .where(Portfolio.owner_user_id == owner, *_due_conditions(today))
            .order_by(PaperTradingSession.created_at)
        ).scalars()
    )


def _lock_due_plan(
    db: Session, plan_id: uuid.UUID, today: date
) -> tuple[SessionSavingsPlan, PaperTradingSession] | None:
    """Lock the plan row and return it with its session if it is still due."""
    found = db.execute(
        select(SessionSavingsPlan, PaperTradingSession)
        .join(PaperTradingSession, PaperTradingSession.id == SessionSavingsPlan.session_id)
        .where(SessionSavingsPlan.id == plan_id, *_due_conditions(today))
        .with_for_update(of=SessionSavingsPlan)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if found is None:
        return None
    return found[0], found[1]


def book_due_payments(
    db: Session,
    *,
    broker: Broker,
    notifier: Notifier,
    owner: uuid.UUID,
    today: date,
) -> BookingResult | None:
    """Book or skip each of the owner's due payments; ``None`` when deferred.

    Free capital is read once and reduced by each booked amount. Every plan is
    handled in its own transaction under a row lock, so repeated or overlapping
    runs record at most one payment per due date. Nothing is ordered at the broker.
    """
    plan_ids = _due_plan_ids(db, owner, today)
    if not plan_ids:
        return BookingResult()
    available = free_capital(db, broker, owner=owner)
    if available is None:
        db.rollback()
        return None

    remaining = available
    booked = skipped = 0
    for plan_id in plan_ids:
        locked = _lock_due_plan(db, plan_id, today)
        if locked is None:
            db.rollback()
            continue
        plan, row = locked
        amount = plan.amount
        portfolio_name = row.portfolio_name or "portfolio"
        fundable = remaining + _CENT_EPSILON >= amount
        payment = SavingsPlanPayment(
            plan_id=plan.id,
            session_id=row.id,
            payment_date=plan.next_payment_date,
            amount=amount,
            outcome=PaymentOutcome.BOOKED if fundable else PaymentOutcome.SKIPPED_INSUFFICIENT_CAPITAL,
        )
        try:
            if fundable:
                event = paper_service.record_capital_contribution(
                    db, row, amount, effective_date=today
                )
                payment.capital_event_id = event.id
            db.add(payment)
            plan.next_payment_date = next_payment_date(
                plan.frequency, plan.weekday, plan.day_of_month, today
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            logger.info("savings plan %s already paid for %s", plan_id, payment.payment_date)
            continue

        title = notifications.savings_plan_title(portfolio_name)
        if fundable:
            remaining -= amount
            booked += 1
            message = notifications.booked_message(portfolio_name, amount)
        else:
            skipped += 1
            message = notifications.skipped_message(portfolio_name, amount, remaining)
        notifications.notify_safely(notifier, title=title, message=message)
    return BookingResult(booked=booked, skipped=skipped)
