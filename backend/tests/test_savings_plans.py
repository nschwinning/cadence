"""Tests for savings plans: schedule, free capital, management, booking and notifications."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cadence.ai_portfolio.constants import AI_STRATEGY_KEY
from cadence.broker.base import ConnectionError
from cadence.broker.models import AccountInfo, Order, Position
from cadence.broker.stub import StubBroker
from cadence.broker_account.service import free_capital
from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import Benchmark, SessionStatus
from cadence.paper_trading.errors import SessionNotFoundError
from cadence.paper_trading.models import (
    PaperTradingSession,
    SessionCapitalEvent,
    SessionValueSnapshot,
)
from cadence.portfolios import service as portfolios_service
from cadence.portfolios.models import Portfolio
from cadence.savings_plans import service
from cadence.savings_plans.constants import PaymentOutcome, SavingsPlanFrequency
from cadence.savings_plans.errors import (
    InvalidSavingsPlanError,
    SavingsPlanExistsError,
    SavingsPlanNotAllowedError,
)
from cadence.savings_plans.models import SavingsPlanPayment
from cadence.savings_plans.notifications import booked_message, skipped_message
from cadence.savings_plans.schedule import SavingsPlanTerms, next_payment_date

WEEKLY = SavingsPlanFrequency.WEEKLY
MONTHLY = SavingsPlanFrequency.MONTHLY
MONDAY, FRIDAY = 0, 4


# --- doubles and fixtures -------------------------------------------------------
class _AccountBroker(StubBroker):
    """Broker reporting chosen account figures; ordering anything fails the test."""

    def __init__(
        self,
        *,
        cash: float = 1_000_000.0,
        buying_power: float | None = None,
        cash_buying_power: float | None = None,
        positions: list[Position] | None = None,
        unavailable: bool = False,
    ) -> None:
        super().__init__(initial_cash=cash)
        self._figures = (cash, buying_power, cash_buying_power)
        self._extra_positions = positions or []
        self._unavailable = unavailable

    def get_account_info(self) -> AccountInfo:
        if self._unavailable:
            raise ConnectionError("broker down")
        cash, buying_power, cash_buying_power = self._figures
        return AccountInfo(
            account_id="TEST",
            cash_balance=cash,
            buying_power=cash if buying_power is None else buying_power,
            cash_buying_power=cash_buying_power,
            portfolio_value=cash,
        )

    def get_positions(self) -> list[Position]:
        if self._unavailable:
            raise ConnectionError("broker down")
        return list(self._extra_positions)

    def submit_order(self, order: Order) -> Order:
        raise AssertionError("booking a savings-plan payment must not submit an order")


class _Notifier:
    def __init__(self, *, raises: bool = False) -> None:
        self.sent: list[tuple[str | None, str]] = []
        self._raises = raises

    def send(self, message: str, *, title: str | None = None) -> bool:
        if self._raises:
            raise RuntimeError("push service down")
        self.sent.append((title, message))
        return True


def _session(
    db: Session,
    *,
    name: str = "Growth",
    capital: float = 10_000.0,
    strategy_key: str = AI_STRATEGY_KEY,
) -> PaperTradingSession:
    portfolio = portfolios_service.create_portfolio(db, name=name, stocks=["AAPL"])
    return paper_service.create_session(
        db,
        portfolio_id=portfolio.id,
        strategy_key=strategy_key,
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
        allocated_capital=capital,
    )


def _monthly(day: int = 1, amount: float = 50.0) -> SavingsPlanTerms:
    return SavingsPlanTerms(amount=amount, frequency=MONTHLY, day_of_month=day)


def _weekly(weekday: int = MONDAY, amount: float = 50.0) -> SavingsPlanTerms:
    return SavingsPlanTerms(amount=amount, frequency=WEEKLY, weekday=weekday)


def _owner(db: Session, row: PaperTradingSession) -> Any:
    return db.execute(
        select(Portfolio.owner_user_id).where(Portfolio.id == row.portfolio_id)
    ).scalar_one()


def _book(
    db: Session,
    row: PaperTradingSession,
    today: date,
    *,
    broker: _AccountBroker | None = None,
    notifier: _Notifier | None = None,
) -> service.BookingResult | None:
    return service.book_due_payments(
        db,
        broker=broker or _AccountBroker(),
        notifier=notifier or _Notifier(),
        owner=_owner(db, row),
        today=today,
    )


def _payments(db: Session, row: PaperTradingSession) -> list[SavingsPlanPayment]:
    return service.list_payments(db, session_id=row.id, limit=100)


def _events(db: Session, row: PaperTradingSession) -> list[SessionCapitalEvent]:
    return list(
        db.execute(
            select(SessionCapitalEvent).where(SessionCapitalEvent.session_id == row.id)
        ).scalars()
    )


# --- schedule -------------------------------------------------------------------
def test_weekly_first_payment_is_next_weekday() -> None:
    assert next_payment_date(WEEKLY, MONDAY, None, date(2027, 1, 6)) == date(2027, 1, 11)


def test_weekly_on_the_weekday_rolls_a_full_week() -> None:
    assert next_payment_date(WEEKLY, MONDAY, None, date(2027, 1, 11)) == date(2027, 1, 18)


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        (date(2027, 1, 10), date(2027, 1, 15)),  # before the day
        (date(2027, 1, 15), date(2027, 2, 15)),  # on the day
        (date(2027, 1, 20), date(2027, 2, 15)),  # after the day
        (date(2027, 12, 20), date(2028, 1, 15)),  # December → January
    ],
)
def test_monthly_next_payment(after: date, expected: date) -> None:
    assert next_payment_date(MONTHLY, None, 15, after) == expected


def test_monthly_day_28_exists_in_february() -> None:
    assert next_payment_date(MONTHLY, None, 28, date(2027, 1, 31)) == date(2027, 2, 28)


# --- free capital -----------------------------------------------------------------
def test_free_capital_is_cash_check_difference(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    broker = _AccountBroker(cash=11_200.0, cash_buying_power=11_200.0)
    assert free_capital(db_session, broker, owner=_owner(db_session, row)) == pytest.approx(
        1_200.0
    )


def test_free_capital_is_capped_by_cash_buying_power(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    broker = _AccountBroker(cash=15_000.0, cash_buying_power=20.0)
    assert free_capital(db_session, broker, owner=_owner(db_session, row)) == pytest.approx(20.0)


def test_margin_buying_power_does_not_inflate_free_capital(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    broker = _AccountBroker(cash=11_000.0, buying_power=44_000.0, cash_buying_power=None)
    assert free_capital(db_session, broker, owner=_owner(db_session, row)) == pytest.approx(
        1_000.0
    )


def test_free_capital_excludes_short_proceeds(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    short = Position(symbol="TSLA", quantity=-2, avg_cost=250.0, market_value=-500.0)
    broker = _AccountBroker(cash=11_500.0, positions=[short])
    assert free_capital(db_session, broker, owner=_owner(db_session, row)) == pytest.approx(
        1_000.0
    )


def test_free_capital_is_none_when_broker_unavailable(db_session: Session) -> None:
    row = _session(db_session)
    broker = _AccountBroker(unavailable=True)
    assert free_capital(db_session, broker, owner=_owner(db_session, row)) is None


# --- define a plan ----------------------------------------------------------------
def test_create_monthly_plan_is_active_with_next_date(db_session: Session) -> None:
    row = _session(db_session)
    plan = service.create_plan(
        db_session, session_id=row.id, terms=_monthly(15), today=date(2027, 1, 15)
    )
    assert plan.active is True
    assert plan.amount == 50.0
    assert plan.next_payment_date == date(2027, 2, 15)


def test_first_weekly_payment(db_session: Session) -> None:
    row = _session(db_session)
    plan = service.create_plan(
        db_session, session_id=row.id, terms=_weekly(MONDAY), today=date(2027, 1, 6)
    )
    assert plan.next_payment_date == date(2027, 1, 11)


def test_one_plan_per_portfolio(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    with pytest.raises(SavingsPlanExistsError):
        service.create_plan(
            db_session, session_id=row.id, terms=_monthly(5, amount=99.0), today=date(2027, 1, 6)
        )
    plan = service.get_plan(db_session, row.id)
    assert (plan.amount, plan.day_of_month) == (50.0, 1)


@pytest.mark.parametrize(
    "terms",
    [
        SavingsPlanTerms(amount=50.0, frequency=MONTHLY, day_of_month=31),
        SavingsPlanTerms(amount=50.0, frequency=MONTHLY, day_of_month=0),
        SavingsPlanTerms(amount=50.0, frequency=WEEKLY),
        SavingsPlanTerms(amount=50.0, frequency=WEEKLY, weekday=7),
        SavingsPlanTerms(amount=50.0, frequency=WEEKLY, weekday=1, day_of_month=1),
        SavingsPlanTerms(amount=50.0, frequency=MONTHLY, weekday=1, day_of_month=1),
        SavingsPlanTerms(amount=0.5, frequency=MONTHLY, day_of_month=1),
        SavingsPlanTerms(amount=10.005, frequency=MONTHLY, day_of_month=1),
    ],
)
def test_invalid_plan_rejected(db_session: Session, terms: SavingsPlanTerms) -> None:
    row = _session(db_session)
    with pytest.raises(InvalidSavingsPlanError):
        service.create_plan(db_session, session_id=row.id, terms=terms)
    assert service.get_plan_or_none(db_session, row.id) is None


@pytest.mark.parametrize("state", ["stopped", "archived", "not_ai"])
def test_plan_refused_for_stopped_archived_or_non_ai(db_session: Session, state: str) -> None:
    row = _session(db_session, strategy_key="manual" if state == "not_ai" else AI_STRATEGY_KEY)
    if state == "stopped":
        row.status = SessionStatus.STOPPED.value
    elif state == "archived":
        row.archived_at = datetime.now(tz=UTC)
    db_session.commit()
    with pytest.raises(SavingsPlanNotAllowedError):
        service.create_plan(db_session, session_id=row.id, terms=_monthly())
    assert service.get_plan_or_none(db_session, row.id) is None


def test_unknown_session_not_found(db_session: Session) -> None:
    import uuid

    with pytest.raises(SessionNotFoundError):
        service.create_plan(db_session, session_id=uuid.uuid4(), terms=_monthly())


def test_amount_change_keeps_next_date(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    plan = service.update_plan(
        db_session,
        session_id=row.id,
        terms=_monthly(1, amount=75.0),
        active=True,
        today=date(2027, 1, 20),
    )
    assert (plan.amount, plan.next_payment_date) == (75.0, date(2027, 2, 1))
    result = _book(db_session, row, date(2027, 2, 1))
    assert result == service.BookingResult(booked=1)
    assert [e.amount for e in _events(db_session, row)] == [75.0]


def test_resume_does_not_back_pay(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    service.update_plan(
        db_session, session_id=row.id, terms=_monthly(1), active=False, today=date(2027, 1, 10)
    )
    # February and March come and go while paused.
    assert _book(db_session, row, date(2027, 3, 1)) == service.BookingResult()
    plan = service.update_plan(
        db_session, session_id=row.id, terms=_monthly(1), active=True, today=date(2027, 3, 10)
    )
    assert plan.next_payment_date == date(2027, 4, 1)
    assert _payments(db_session, row) == []


def test_schedule_change_recomputes_next_date(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    plan = service.update_plan(
        db_session, session_id=row.id, terms=_weekly(FRIDAY), active=True, today=date(2027, 1, 6)
    )
    assert (plan.frequency, plan.weekday, plan.day_of_month) == (WEEKLY, FRIDAY, None)
    assert plan.next_payment_date == date(2027, 1, 8)


def test_update_refused_for_stopped_portfolio(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1))
    row.status = SessionStatus.STOPPED.value
    db_session.commit()
    with pytest.raises(SavingsPlanNotAllowedError):
        service.update_plan(
            db_session, session_id=row.id, terms=_monthly(1, amount=99.0), active=True
        )


def test_removing_a_plan_keeps_past_contributions(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    for day in (date(2027, 2, 1), date(2027, 3, 1), date(2027, 4, 1)):
        _book(db_session, row, day)

    service.delete_plan(db_session, session_id=row.id)

    assert service.get_plan_or_none(db_session, row.id) is None
    db_session.refresh(row)
    assert row.allocated_capital == pytest.approx(10_150.0)
    assert len(_events(db_session, row)) == 3
    payments = _payments(db_session, row)
    assert len(payments) == 3
    assert all(p.plan_id is None for p in payments)


# --- booking ----------------------------------------------------------------------
def test_payment_booked_on_its_date(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))

    result = _book(db_session, row, date(2027, 2, 1))

    assert result == service.BookingResult(booked=1)
    [event] = _events(db_session, row)
    assert (event.amount, event.effective_date) == (50.0, date(2027, 2, 1))
    [payment] = _payments(db_session, row)
    assert payment.outcome == PaymentOutcome.BOOKED
    assert payment.capital_event_id == event.id
    assert payment.payment_date == date(2027, 2, 1)
    assert service.get_plan(db_session, row.id).next_payment_date == date(2027, 3, 1)
    db_session.refresh(row)
    assert row.allocated_capital == pytest.approx(10_050.0)


def test_repeated_run_books_nothing_more(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    _book(db_session, row, date(2027, 2, 1))

    assert _book(db_session, row, date(2027, 2, 1)) == service.BookingResult()
    assert len(_events(db_session, row)) == 1
    assert len(_payments(db_session, row)) == 1


def test_duplicate_payment_row_is_treated_as_done(db_session: Session) -> None:
    row = _session(db_session)
    plan = service.create_plan(
        db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6)
    )
    # A concurrent run already recorded this due date but its plan update is not visible.
    db_session.add(
        SavingsPlanPayment(
            plan_id=plan.id,
            session_id=row.id,
            payment_date=date(2027, 2, 1),
            amount=50.0,
            outcome=PaymentOutcome.BOOKED,
        )
    )
    db_session.commit()

    assert _book(db_session, row, date(2027, 2, 1)) == service.BookingResult()
    assert _events(db_session, row) == []
    assert service.get_plan(db_session, row.id).next_payment_date == date(2027, 2, 1)


def test_missed_runs_collapse_into_one_payment(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(
        db_session, session_id=row.id, terms=_weekly(MONDAY), today=date(2027, 1, 6)
    )

    assert _book(db_session, row, date(2027, 1, 20)) == service.BookingResult(booked=1)

    assert len(_events(db_session, row)) == 1
    assert service.get_plan(db_session, row.id).next_payment_date == date(2027, 1, 25)


def test_insufficient_free_capital_skips_the_period(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    notifier = _Notifier()

    result = _book(
        db_session, row, date(2027, 2, 1), broker=_AccountBroker(cash=10_030.0), notifier=notifier
    )

    assert result == service.BookingResult(skipped=1)
    assert _events(db_session, row) == []
    [payment] = _payments(db_session, row)
    assert payment.outcome == PaymentOutcome.SKIPPED_INSUFFICIENT_CAPITAL
    assert payment.capital_event_id is None
    assert service.get_plan(db_session, row.id).next_payment_date == date(2027, 3, 1)
    assert notifier.sent == [
        ("Cadence: Growth savings plan", skipped_message("Growth", 50.0, 30.0))
    ]


def test_broker_unavailable_defers_the_payment(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))

    result = _book(db_session, row, date(2027, 2, 1), broker=_AccountBroker(unavailable=True))

    assert result is None
    assert _events(db_session, row) == []
    assert _payments(db_session, row) == []
    assert service.get_plan(db_session, row.id).next_payment_date == date(2027, 2, 1)


@pytest.mark.parametrize("state", ["paused", "stopped", "archived"])
def test_paused_stopped_or_archived_plans_are_not_paid(db_session: Session, state: str) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    if state == "paused":
        service.update_plan(db_session, session_id=row.id, terms=_monthly(1), active=False)
    elif state == "stopped":
        row.status = SessionStatus.STOPPED.value
    else:
        row.archived_at = datetime.now(tz=UTC)
    db_session.commit()

    assert _book(db_session, row, date(2027, 2, 1)) == service.BookingResult()
    assert service.due_plan_owners(db_session, date(2027, 2, 1)) == []
    assert _payments(db_session, row) == []


def test_due_plan_owners_lists_owner_with_due_plan(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    assert service.due_plan_owners(db_session, date(2027, 1, 31)) == []
    assert service.due_plan_owners(db_session, date(2027, 2, 1)) == [_owner(db_session, row)]


# --- funding guard ----------------------------------------------------------------
def test_enough_free_capital_books(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    result = _book(db_session, row, date(2027, 2, 1), broker=_AccountBroker(cash=11_200.0))
    assert result == service.BookingResult(booked=1)


def test_earlier_payment_in_same_run_uses_up_capital(db_session: Session) -> None:
    first = _session(db_session, name="First", capital=10_000.0)
    second = _session(db_session, name="Second", capital=10_000.0)
    second.created_at = first.created_at + timedelta(seconds=1)
    for row in (first, second):
        service.create_plan(
            db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6)
        )

    result = _book(db_session, first, date(2027, 2, 1), broker=_AccountBroker(cash=20_080.0))

    assert result == service.BookingResult(booked=1, skipped=1)
    assert _payments(db_session, first)[0].outcome == PaymentOutcome.BOOKED
    assert _payments(db_session, second)[0].outcome == PaymentOutcome.SKIPPED_INSUFFICIENT_CAPITAL


def test_buying_power_caps_free_capital(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    broker = _AccountBroker(cash=15_000.0, cash_buying_power=20.0)
    assert _book(db_session, row, date(2027, 2, 1), broker=broker) == service.BookingResult(
        skipped=1
    )


# --- investing and analytics -----------------------------------------------------
def test_booking_submits_no_order_and_raises_value(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    broker = _AccountBroker()  # submit_order raises AssertionError

    assert _book(db_session, row, date(2027, 2, 1), broker=broker) == service.BookingResult(
        booked=1
    )

    # The next rebalance sizes against the session's live value, which includes the payment.
    value = paper_service.compute_session_value(db_session, session_id=row.id, broker=broker)
    assert value.total_value == pytest.approx(10_050.0)


def test_payment_is_not_counted_as_a_gain(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    today = datetime.now(tz=UTC).date()
    db_session.add(
        SessionValueSnapshot(
            session_id=row.id,
            snapshot_date=today - timedelta(days=1),
            total_value=10_000.0,
            cash_value=10_000.0,
            positions_value=0.0,
            daily_pnl=0.0,
            daily_pnl_pct=0.0,
            positions=[],
        )
    )
    service.create_plan(
        db_session, session_id=row.id, terms=_weekly(today.weekday()), today=today - timedelta(7)
    )
    broker = _AccountBroker()
    assert _book(db_session, row, today, broker=broker) == service.BookingResult(booked=1)
    paper_service.record_value_snapshot(db_session, session_id=row.id, as_of=today, broker=broker)

    kpis = paper_service.session_kpis(db_session, session_id=row.id, broker=broker)

    assert kpis.total_return_pct == pytest.approx(0.0, abs=1e-9)
    assert kpis.current_value == pytest.approx(10_050.0)


# --- notifications and history ----------------------------------------------------
def test_booked_payment_notification(db_session: Session) -> None:
    row = _session(db_session, name="Growth")
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    notifier = _Notifier()

    _book(db_session, row, date(2027, 2, 1), notifier=notifier)

    assert notifier.sent == [("Cadence: Growth savings plan", booked_message("Growth", 50.0))]
    assert booked_message("Growth", 50.0) == (
        "$50.00 added to Growth; it will be invested at the next scheduled rebalance."
    )


def test_skipped_message_text() -> None:
    assert skipped_message("Growth", 50.0, -12.0) == (
        "$50.00 savings-plan payment for Growth skipped — not enough free capital in the "
        "account (available $0.00)."
    )


def test_notifier_failure_does_not_undo_booking(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))

    result = _book(db_session, row, date(2027, 2, 1), notifier=_Notifier(raises=True))

    assert result == service.BookingResult(booked=1)
    assert len(_events(db_session, row)) == 1


def test_history_lists_newest_first(db_session: Session) -> None:
    row = _session(db_session, capital=10_000.0)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2026, 12, 6))
    _book(db_session, row, date(2027, 1, 1))
    _book(db_session, row, date(2027, 2, 1), broker=_AccountBroker(cash=10_060.0))
    _book(db_session, row, date(2027, 3, 1))

    history = [(p.payment_date, p.outcome) for p in _payments(db_session, row)]

    assert history == [
        (date(2027, 3, 1), PaymentOutcome.BOOKED),
        (date(2027, 2, 1), PaymentOutcome.SKIPPED_INSUFFICIENT_CAPITAL),
        (date(2027, 1, 1), PaymentOutcome.BOOKED),
    ]
    assert len(service.list_payments(db_session, session_id=row.id, limit=2)) == 2


def test_deleting_the_session_deletes_plan_and_payments(db_session: Session) -> None:
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1), today=date(2027, 1, 6))
    _book(db_session, row, date(2027, 2, 1))
    session_id = row.id

    db_session.delete(row)
    db_session.commit()

    count = db_session.execute(
        select(func.count()).select_from(SavingsPlanPayment).where(
            SavingsPlanPayment.session_id == session_id
        )
    ).scalar_one()
    assert count == 0
    assert service.get_plan_or_none(db_session, session_id) is None
