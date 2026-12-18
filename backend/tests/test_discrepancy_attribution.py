"""Tests for discrepancy attribution, likely sources and manual assignments."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401  (fixture)
from tests.test_broker_account import _ai_session, _asset, _bot, _bot_position, _ledger, _use_broker
from tests.test_orders_tracking import _booked, _order
from tests.test_user_ownership import _alice, _bob, users  # noqa: F401  (fixtures)

from cadence.accounts.models import LEGACY_OWNER_ID, User
from cadence.broker.base import ConnectionError
from cadence.broker.models import AccountActivity, AssetClass, Order, Position
from cadence.broker.stub import StubBroker
from cadence.broker_account import assignments, attribution, service
from cadence.broker_account.models import (
    AssignmentCloseReason,
    AssignmentOwnerKind,
    DiscrepancyAssignment,
)
from cadence.orders.models import OrderOwnerKind
from cadence.paper_trading.models import SessionPosition

_NOW = datetime(2026, 12, 1, tzinfo=UTC)


class _Held(StubBroker):
    """Reports fixed holdings; orders placed on it are listed but do not change them."""

    def __init__(self, crypto: frozenset[str] = frozenset(), **holdings: float) -> None:
        super().__init__(initial_cash=1_000_000.0)
        self.holdings = dict(holdings)
        self._crypto = crypto

    def get_positions(self) -> list[Position]:
        return [
            Position(
                symbol=s,
                quantity=q,
                avg_cost=100.0,
                market_value=q * 100.0,
                asset_class=AssetClass.CRYPTO if s in self._crypto else AssetClass.EQUITY,
            )
            for s, q in self.holdings.items()
        ]


class _NoLookups(_Held):
    """Fails the test if the overview makes per-symbol broker lookups."""

    def list_orders(self, symbol: str, after: datetime, status: str = "all") -> list[Order]:
        raise AssertionError("the overview must not list broker orders")

    def list_account_activities(
        self, activity_types: list[str], after: datetime
    ) -> list[AccountActivity]:
        raise AssertionError("the overview must not list account activities")


class _LookupsDown(_Held):
    def list_orders(self, symbol: str, after: datetime, status: str = "all") -> list[Order]:
        raise ConnectionError("Alpaca connection error: timed out")


def _attribute(db: Session, broker: StubBroker, symbol: str) -> attribution.Attribution:
    row = assignments.current_row(db, broker, LEGACY_OWNER_ID, symbol)
    assert row is not None and row.status != "matched"
    return attribution.attribute(db, broker, row, account_user_id=LEGACY_OWNER_ID, now=_NOW)


def _effects(result: attribution.Attribution) -> list[tuple[str, float]]:
    return [(e.kind, e.effect) for e in result.evidence]


def _overview_row(db: Session, broker: StubBroker, symbol: str) -> service.PositionRow:
    rows = service.account_overview(db, broker, owner=LEGACY_OWNER_ID).positions
    return next(r for r in rows if r.symbol == symbol)


def _assign(db: Session, broker: StubBroker, symbol: str, **kwargs: Any) -> Any:
    return assignments.create_assignment(
        db,
        broker,
        account_user_id=LEGACY_OWNER_ID,
        created_by=LEGACY_OWNER_ID,
        symbol=symbol,
        owner_kind=kwargs.pop("owner_kind", AssignmentOwnerKind.EXTERNAL),
        owner_id=kwargs.pop("owner_id", None),
        note=kwargs.pop("note", None),
    )


# --- attribution ----------------------------------------------------------------
def test_over_booked_ai_buy_is_fill_drift_of_its_portfolio(db_session: Session) -> None:
    ai = _ai_session(db_session, name="Growth")
    _ledger(db_session, ai, "NVDA", 10, 100.0)
    _order(db_session, owner_id=ai.id, ticker="NVDA", **_booked(settled_at=_NOW, filled_quantity=6.0))

    result = _attribute(db_session, _Held(NVDA=6), "NVDA")

    assert _effects(result) == [("fill_drift", -4.0)]
    assert result.likely_source is not None
    assert (result.likely_source.kind, result.likely_source.owner_id) == ("owner", ai.id)
    assert result.likely_source.label == "Growth"
    assert result.broker_evidence_available is True


def test_split_explains_an_orphan(db_session: Session) -> None:
    _ledger(db_session, _ai_session(db_session), "AAPL", 10, 100.0)
    broker = _Held(AAPL=20)
    broker.activities.append(
        AccountActivity(
            activity_id="act-1",
            activity_type="SPLIT",
            day=_NOW.date(),
            symbol="AAPL",
            quantity=10.0,
            description="2-for-1 split",
        )
    )

    result = _attribute(db_session, broker, "AAPL")

    assert _effects(result) == [("corporate_action", 10.0)]
    assert result.likely_source is not None
    assert (result.likely_source.kind, result.likely_source.label) == ("corporate_action", "Split")


def test_order_placed_outside_cadence_is_untracked(db_session: Session) -> None:
    broker = _Held(XYZ=5)
    broker.buy("XYZ", 5)  # no Cadence journal record

    result = _attribute(db_session, broker, "XYZ")

    assert _effects(result) == [("untracked_order", 5.0)]
    assert result.likely_source is not None and result.likely_source.kind == "untracked"


def test_journaled_broker_orders_are_not_untracked(db_session: Session) -> None:
    ai = _ai_session(db_session)
    _ledger(db_session, ai, "NVDA", 10, 100.0)
    broker = _Held(NVDA=6)
    placed = broker.buy("NVDA", 6, client_order_id="cad-a-known")
    journaled = _order(
        db_session, owner_id=ai.id, ticker="NVDA", **_booked(settled_at=_NOW, filled_quantity=6.0)
    )
    journaled.client_order_id = placed.client_order_id or ""
    db_session.flush()

    assert _effects(_attribute(db_session, broker, "NVDA")) == [("fill_drift", -4.0)]


def test_nothing_explains_a_shortfall(db_session: Session) -> None:
    _ledger(db_session, _ai_session(db_session), "NVDA", 10, 100.0)

    result = _attribute(db_session, _Held(NVDA=7), "NVDA")

    assert _effects(result) == [("unexplained", -3.0)]
    assert result.likely_source is not None and result.likely_source.kind == "unexplained"


def test_small_crypto_shortfall_is_fee_residue(db_session: Session) -> None:
    _ledger(db_session, _ai_session(db_session), "BTC-USD", 1.0, 100.0)

    result = _attribute(db_session, _Held(frozenset({"BTCUSD"}), BTCUSD=0.9975), "BTC-USD")

    [(kind, effect)] = _effects(result)
    assert kind == "fee_residue" and effect == pytest.approx(-0.0025)
    assert result.likely_source is not None and result.likely_source.kind == "fee_residue"


def test_broker_lookup_failure_keeps_journal_evidence(db_session: Session) -> None:
    ai = _ai_session(db_session)
    _ledger(db_session, ai, "NVDA", 10, 100.0)
    _order(db_session, owner_id=ai.id, ticker="NVDA", **_booked(settled_at=_NOW, filled_quantity=6.0))

    result = _attribute(db_session, _LookupsDown(NVDA=6), "NVDA")

    assert result.broker_evidence_available is False
    assert _effects(result) == [("fill_drift", -4.0)]


def test_attribution_writes_nothing(db_session: Session) -> None:
    _ledger(db_session, _ai_session(db_session), "NVDA", 10, 100.0)
    db_session.commit()

    _attribute(db_session, _Held(NVDA=7), "NVDA")

    assert not db_session.dirty and not db_session.new


# --- overview -------------------------------------------------------------------
def test_overview_names_the_drifting_bot_without_broker_lookups(db_session: Session) -> None:
    nvda = _asset(db_session, "NVDA")
    bot = _bot(db_session, "NVDA")
    _bot_position(db_session, bot, nvda, 10)
    _order(
        db_session,
        owner_kind=OrderOwnerKind.BOT,
        owner_id=bot.id,
        ticker="NVDA",
        **_booked(settled_at=_NOW, filled_quantity=8.0),
    )

    row = _overview_row(db_session, _NoLookups(NVDA=8), "NVDA")

    assert row.status == "shortfall"
    assert row.likely_source is not None
    assert (row.likely_source.kind, row.likely_source.owner_id) == ("owner", bot.id)


def test_overview_unexplained_row_has_no_likely_source(db_session: Session) -> None:
    row = _overview_row(db_session, _NoLookups(XOM=3), "XOM")

    assert row.status == "orphan" and row.likely_source is None and row.assignment is None


def test_resolved_or_changed_kind_closes_the_assignment(db_session: Session) -> None:
    _ledger(db_session, _ai_session(db_session), "NVDA", 10, 100.0)
    broker = _Held(XOM=3, NVDA=12)
    xom = _assign(db_session, broker, "XOM")
    nvda = _assign(db_session, broker, "NVDA")  # orphan of 2

    broker.holdings = {"NVDA": 8}  # XOM gone (matched), NVDA now a shortfall
    service.account_overview(db_session, broker, owner=LEGACY_OWNER_ID)

    for view in (xom, nvda):
        row = db_session.get(DiscrepancyAssignment, view.id)
        assert row is not None and row.closed_reason == AssignmentCloseReason.RESOLVED


# --- assignments ----------------------------------------------------------------
def test_assign_a_shortfall_to_an_own_bot(db_session: Session) -> None:
    nvda = _asset(db_session, "NVDA")
    bot = _bot(db_session, "NVDA")
    _bot_position(db_session, bot, nvda, 10)
    broker = _Held(NVDA=8)

    view = _assign(
        db_session,
        broker,
        "NVDA",
        owner_kind=AssignmentOwnerKind.BOT,
        owner_id=bot.id,
        note="late fill before restart",
    )
    row = _overview_row(db_session, broker, "NVDA")

    assert (view.kind, view.quantity, view.owner_id) == ("shortfall", 2.0, bot.id)
    assert row.assignment is not None
    assert (row.assignment.id, row.assignment.note) == (view.id, "late fill before restart")
    assert row.assignment.changed is False
    assert broker.list_orders("NVDA", _NOW.replace(year=2000)) == []
    assert row.cadence_quantity == 10


def test_assigning_to_another_users_bot_is_refused(db_session: Session) -> None:
    nvda = _asset(db_session, "NVDA")
    bob = User(keycloak_sub=f"sub-bob-{uuid.uuid4()}", username="bob")
    db_session.add(bob)
    db_session.flush()
    foreign = _bot(db_session, "NVDA", owner_user_id=bob.id)
    _bot_position(db_session, _bot(db_session, "NVDA"), nvda, 10)

    with pytest.raises(assignments.UnknownOwnerError):
        _assign(
            db_session, _Held(NVDA=8), "NVDA", owner_kind=AssignmentOwnerKind.BOT, owner_id=foreign.id
        )

    assert db_session.execute(select(func.count(DiscrepancyAssignment.id))).scalar_one() == 0


def test_matched_symbol_cannot_be_assigned(db_session: Session) -> None:
    with pytest.raises(assignments.NotADiscrepancyError):
        _assign(db_session, _Held(), "XOM")


def test_new_assignment_supersedes_the_open_one(db_session: Session) -> None:
    broker = _Held(XOM=3)
    first = _assign(db_session, broker, "XOM")
    second = _assign(db_session, broker, "XOM", note="actually manual")

    history = assignments.history(db_session, LEGACY_OWNER_ID, "XOM")

    assert [h.id for h in history] == [second.id, first.id]
    assert history[1].closed_reason == AssignmentCloseReason.SUPERSEDED
    assert history[0].closed_at is None


def test_quantity_changed_since_assignment(db_session: Session) -> None:
    broker = _Held(XOM=5)
    _assign(db_session, broker, "XOM")
    broker.holdings = {"XOM": 8}

    row = _overview_row(db_session, broker, "XOM")

    assert row.assignment is not None
    assert (row.assignment.quantity, row.assignment.changed) == (5.0, True)


def test_restore_closes_the_assignment(db_session: Session) -> None:
    _ledger(db_session, _ai_session(db_session), "NVDA", 10, 100.0)
    broker = StubBroker(initial_cash=1_000_000.0)
    broker.buy("NVDA", 6)
    view = _assign(db_session, broker, "NVDA")

    outcomes = service.restore_positions(
        db_session, broker, symbol="NVDA", account_user_id=LEGACY_OWNER_ID
    )

    assert [o.result for o in outcomes] == ["bought"]
    [closed] = assignments.history(db_session, LEGACY_OWNER_ID, "NVDA")
    assert (closed.id, closed.closed_reason) == (view.id, AssignmentCloseReason.FIXED)


def test_note_is_limited(db_session: Session) -> None:
    with pytest.raises(ValueError):
        _assign(db_session, _Held(XOM=3), "XOM", note="x" * 501)


def test_assignment_changes_no_ledger(db_session: Session) -> None:
    ai = _ai_session(db_session)
    _ledger(db_session, ai, "NVDA", 10, 100.0)

    _assign(db_session, _Held(NVDA=7), "NVDA", owner_kind=AssignmentOwnerKind.AI_SESSION, owner_id=ai.id)

    assert db_session.execute(
        select(SessionPosition.quantity).where(SessionPosition.session_id == ai.id)
    ).scalar_one() == 10


# --- API ------------------------------------------------------------------------
def test_discrepancy_endpoint_assign_and_clear(client: TestClient, db_session: Session) -> None:
    broker = _Held(XOM=10)
    broker.buy("XOM", 10)
    _use_broker(broker)

    before = client.get("/api/v1/account/discrepancies/XOM").json()
    created = client.post(
        "/api/v1/account/discrepancies/XOM/assignments",
        json={"owner_kind": "external", "note": "manual trade"},
    )
    after = client.get("/api/v1/account/discrepancies/XOM").json()
    cleared = client.delete(f"/api/v1/account/discrepancies/assignments/{created.json()['id']}")
    final = client.get("/api/v1/account/discrepancies/XOM").json()

    assert before["attribution"]["evidence"][0]["kind"] == "untracked_order"
    assert before["attribution"]["likely_source"]["kind"] == "untracked"
    assert before["assignment"] is None
    assert created.status_code == 201
    assert (created.json()["owner_label"], created.json()["quantity"]) == ("Outside Cadence", 10)
    assert after["assignment"]["note"] == "manual trade"
    assert cleared.status_code == 204
    assert final["assignment"] is None
    assert [h["closed_reason"] for h in final["history"]] == ["cleared"]


def test_matched_symbol_assignment_is_a_conflict(client: TestClient) -> None:
    _use_broker(_Held())

    read = client.get("/api/v1/account/discrepancies/XOM")
    resp = client.post(
        "/api/v1/account/discrepancies/XOM/assignments", json={"owner_kind": "external"}
    )

    assert read.status_code == 200 and read.json()["attribution"] is None
    assert resp.status_code == 409


def test_overlong_note_is_rejected(client: TestClient) -> None:
    _use_broker(_Held(XOM=3))

    resp = client.post(
        "/api/v1/account/discrepancies/XOM/assignments",
        json={"owner_kind": "external", "note": "x" * 501},
    )

    assert resp.status_code == 422


def test_viewer_reads_but_cannot_assign(client: TestClient, auth_on: None) -> None:  # noqa: F811
    viewer = _bearer(_token("viewer"))

    read = client.get("/api/v1/account/discrepancies/XOM", headers=viewer)
    assign = client.post(
        "/api/v1/account/discrepancies/XOM/assignments",
        json={"owner_kind": "external"},
        headers=viewer,
    )

    assert read.status_code not in (401, 403)
    assert assign.status_code == 403


def test_another_users_assignment_cannot_be_cleared(
    client: TestClient, db_session: Session, users: dict[str, uuid.UUID]  # noqa: F811
) -> None:
    row = DiscrepancyAssignment(
        account_user_id=users["bob"],
        symbol_key="XOM",
        symbol="XOM",
        kind="orphan",
        quantity=3.0,
        owner_kind=AssignmentOwnerKind.EXTERNAL.value,
        created_by=users["bob"],
    )
    db_session.add(row)
    db_session.flush()

    as_alice = client.delete(f"/api/v1/account/discrepancies/assignments/{row.id}", headers=_alice())
    as_bob = client.delete(f"/api/v1/account/discrepancies/assignments/{row.id}", headers=_bob())

    assert as_alice.status_code == 404
    assert as_bob.status_code == 204
