## Context

`journal.mark_booked` marks a record booked (booked_at, booked_quantity, state resolved) and sets `settled_at` when the passed broker status is final. It never wrote the broker's status or fill, so a run that books an order which filled during its wait (`_await_fills` / the bot engine's poll) settles the record with the submission answer (`pending`, filled 0). `order_drift_expr` / `has_drift` then report false drift, and `settle_booked` skips the row forever.

## Goals / Non-Goals

**Goals:** booking writes the real final fill; nothing is settled without one; existing stale rows are repaired.

**Non-Goals:** changing booked quantity semantics, the drift tolerance, the settle batch size, or any ledger; any UI change.

## Decisions

- **`mark_booked(..., broker_status, filled_quantity=None, filled_price=None)`.** When `filled_quantity` is given, the row gets `broker_status`, `filled_quantity`, `filled_price`, and `settled_at` iff the status is final. When it is not given, the row is booked but neither its fill fields nor `settled_at` are touched, so the settle pass fills it in. This keeps "settled" meaning "carries the broker's final fill".
- **Callers pass the broker's numbers, not the booked quantity.** AI paths pass `tr.filled_quantity or None` (a broker that reports `FILLED` without a quantity falls back to the settle pass instead of recording 0); `book_fill` gains `filled_quantity`; reconciliation passes `order.filled_quantity` / `order.filled_price`; the bot engine passes `order.filled_quantity or None`.
- **Data repair as an Alembic migration.** `UPDATE broker_orders SET settled_at = NULL WHERE owner_kind <> 'admin' AND booked_at IS NOT NULL AND settled_at IS NOT NULL AND broker_status IS NOT NULL AND broker_status NOT IN ('filled','cancelled','rejected','not_found')`. Rows with a NULL status are left alone (legacy rows with no broker answer; re-settling could turn them into `not_found` with an unknown fill). Downgrade is a no-op — the stale state is not worth restoring.
- **Settle batch stays 50.** Repaired rows are processed oldest first, 50 per reconciliation pass and account scope; reconciliation runs daily, before every AI run/close, and on "Reconcile now", so a backlog drains within a few passes. While waiting, an unsettled row is not drift, so the false warnings disappear immediately after the migration.

## Risks / Trade-offs

- [A repaired order Alpaca no longer finds] → settled as `not_found` with its last known fill, which may show drift; acceptable and accurate ("unknown fill").
- [Backlog larger than one batch] → drains over several passes; no correctness impact.

## Migration Plan

Deploy runs the migration; the next reconciliation pass settles the repaired rows. Rollback: downgrade is a no-op, code rollback is safe (old code ignores the extra fields).
