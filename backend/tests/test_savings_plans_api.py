"""API tests for savings plans: plan management routes and the cron booking trigger."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.fakes import FakeClients
from tests.test_auth import auth_on  # noqa: F401  (fixture)
from tests.test_savings_plans import _monthly, _session
from tests.test_user_ownership import (  # noqa: F401  (fixtures)
    ALICE,
    _alice,
    _bob,
    _headers,
    alice_data,
    asset,
    users,
)

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.config import settings
from cadence.credentials.service import KeySet
from cadence.paper_trading.models import PaperTradingSession
from cadence.savings_plans import service
from cadence.savings_plans.models import SavingsPlanPayment
from cadence.savings_plans.schedule import today_et

_MONTHLY_15 = {"amount": 50, "frequency": "monthly", "day_of_month": 15}


def _plan_url(session_id: uuid.UUID) -> str:
    return f"/api/v1/paper-trading/sessions/{session_id}/savings-plan"


def _payment_count(db: Session) -> int:
    return db.execute(select(func.count()).select_from(SavingsPlanPayment)).scalar_one()


# Session read ----------------------------------------------------------------------
def _read_session(client: TestClient, session_id: uuid.UUID) -> dict[str, Any]:
    items = client.get("/api/v1/paper-trading/sessions").json()["items"]
    return next(item for item in items if item["id"] == str(session_id))


def test_session_without_a_plan_reads_null(client: TestClient, db_session: Session) -> None:
    row = _session(db_session)
    assert _read_session(client, row.id)["savings_plan"] is None


def test_session_read_includes_its_plan(client: TestClient, db_session: Session) -> None:
    row = _session(db_session)
    assert client.post(_plan_url(row.id), json=_MONTHLY_15).status_code == 201
    body = _read_session(client, row.id)
    assert body["savings_plan"]["amount"] == 50
    assert body["savings_plan"]["frequency"] == "monthly"
    assert body["savings_plan"]["day_of_month"] == 15


# Plan management -------------------------------------------------------------------
def test_plan_lifecycle(client: TestClient, db_session: Session) -> None:
    row = _session(db_session)
    url = _plan_url(row.id)
    assert client.get(url).status_code == 404

    created = client.post(url, json=_MONTHLY_15)
    assert created.status_code == 201, created.text
    assert created.json()["active"] is True
    first_date = created.json()["next_payment_date"]
    assert client.get(url).json()["id"] == created.json()["id"]

    amount_only = client.put(url, json={**_MONTHLY_15, "amount": 75})
    assert amount_only.status_code == 200
    assert amount_only.json()["amount"] == 75
    assert amount_only.json()["next_payment_date"] == first_date

    paused = client.put(url, json={**_MONTHLY_15, "amount": 75, "active": False})
    assert paused.json()["active"] is False

    resumed = client.put(url, json={**_MONTHLY_15, "amount": 75, "active": True})
    assert resumed.json()["active"] is True
    assert resumed.json()["next_payment_date"] > today_et().isoformat()

    weekly = client.put(url, json={"amount": 75, "frequency": "weekly", "weekday": 4})
    assert weekly.json()["weekday"] == 4
    assert weekly.json()["day_of_month"] is None

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"amount": 50, "frequency": "monthly", "day_of_month": 30},
        {"amount": 0.5, "frequency": "monthly", "day_of_month": 1},
        {"amount": 50.001, "frequency": "monthly", "day_of_month": 1},
        {"amount": 50, "frequency": "weekly"},
        {"amount": 50, "frequency": "weekly", "weekday": 1, "day_of_month": 1},
        {"amount": 50, "frequency": "daily", "day_of_month": 1},
    ],
)
def test_invalid_plan_is_rejected(
    client: TestClient, db_session: Session, payload: dict[str, object]
) -> None:
    row = _session(db_session)
    assert client.post(_plan_url(row.id), json=payload).status_code == 422
    assert service.get_plan_or_none(db_session, row.id) is None


def test_second_plan_conflicts(client: TestClient, db_session: Session) -> None:
    row = _session(db_session)
    assert client.post(_plan_url(row.id), json=_MONTHLY_15).status_code == 201
    assert client.post(_plan_url(row.id), json=_MONTHLY_15).status_code == 409


def test_non_ai_session_cannot_have_a_plan(client: TestClient, db_session: Session) -> None:
    row = _session(db_session, strategy_key="equal_weight")
    assert client.post(_plan_url(row.id), json=_MONTHLY_15).status_code == 409


def test_unknown_session_is_404(client: TestClient) -> None:
    url = _plan_url(uuid.uuid4())
    assert client.get(url).status_code == 404
    assert client.post(url, json=_MONTHLY_15).status_code == 404
    assert client.put(url, json=_MONTHLY_15).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get(f"{url}/payments").status_code == 404


def test_viewer_may_read_but_not_change_a_plan(
    client: TestClient, alice_data: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    url = _plan_url(alice_data["session_id"])
    viewer = _headers(ALICE, "viewer")
    assert client.get(url, headers=viewer).status_code == 200
    assert client.put(url, json=_MONTHLY_15, headers=viewer).status_code == 403
    assert client.delete(url, headers=viewer).status_code == 403
    assert client.get(url, headers=_alice()).status_code == 200


def test_other_users_plan_is_invisible(
    client: TestClient, alice_data: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    url = _plan_url(alice_data["session_id"])
    assert client.get(url, headers=_bob()).status_code == 404
    assert client.put(url, json=_MONTHLY_15, headers=_bob()).status_code == 404
    assert client.delete(url, headers=_bob()).status_code == 404


def test_payments_listed_newest_first(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    row = _session(db_session)
    service.create_plan(db_session, session_id=row.id, terms=_monthly(1))
    for due in (date(2026, 10, 1), date(2026, 11, 1)):
        service.get_plan(db_session, row.id).next_payment_date = due
        db_session.flush()
        booked = client.post(
            "/api/v1/savings-plans/book-due", headers={"X-Cron-Token": "secret"}
        )
        assert booked.json()["payments_booked"] == 1

    body = client.get(f"{_plan_url(row.id)}/payments").json()
    assert [(p["payment_date"], p["outcome"]) for p in body] == [
        ("2026-11-01", "booked"),
        ("2026-10-01", "booked"),
    ]
    assert len(client.get(f"{_plan_url(row.id)}/payments?limit=1").json()) == 1
    assert client.get(f"{_plan_url(row.id)}/payments?limit=0").status_code == 422
    assert client.get(f"{_plan_url(row.id)}/payments?limit=101").status_code == 422


# Cron booking -----------------------------------------------------------------------
def _due_session(db: Session) -> PaperTradingSession:
    row = _session(db)
    service.create_plan(db, session_id=row.id, terms=_monthly(1, amount=50.0))
    plan = service.get_plan(db, row.id)
    plan.next_payment_date = today_et()
    db.flush()
    return row


def test_book_due_rejects_a_missing_token(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    row = _due_session(db_session)

    assert client.post("/api/v1/savings-plans/book-due").status_code == 403
    assert (
        client.post(
            "/api/v1/savings-plans/book-due", headers={"X-Cron-Token": "wrong"}
        ).status_code
        == 403
    )
    assert _payment_count(db_session) == 0
    db_session.refresh(row)
    assert row.allocated_capital == 10_000.0


def test_book_due_books_the_payment(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    row = _due_session(db_session)

    resp = client.post("/api/v1/savings-plans/book-due", headers={"X-Cron-Token": "secret"})

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"payments_booked": 1, "payments_skipped": 0, "skipped_owners": []}
    db_session.refresh(row)
    assert row.allocated_capital == pytest.approx(10_050.0)
    plan = service.get_plan(db_session, row.id)
    assert plan.next_payment_date > today_et()

    again = client.post("/api/v1/savings-plans/book-due", headers={"X-Cron-Token": "secret"})
    assert again.json()["payments_booked"] == 0
    assert _payment_count(db_session) == 1


def test_book_due_skips_an_owner_without_keys(
    client: TestClient,
    db_session: Session,
    fake_clients: FakeClients,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "REBALANCE_CRON_TOKEN", "secret")
    fake_clients.keys[LEGACY_OWNER_ID] = KeySet(owner=LEGACY_OWNER_ID)
    row = _due_session(db_session)

    resp = client.post("/api/v1/savings-plans/book-due", headers={"X-Cron-Token": "secret"})

    assert resp.status_code == 200
    body = resp.json()
    assert (body["payments_booked"], body["payments_skipped"]) == (0, 0)
    assert [entry["owner_id"] for entry in body["skipped_owners"]] == [str(LEGACY_OWNER_ID)]
    assert _payment_count(db_session) == 0
    plan = service.get_plan(db_session, row.id)
    assert plan.next_payment_date == today_et()
