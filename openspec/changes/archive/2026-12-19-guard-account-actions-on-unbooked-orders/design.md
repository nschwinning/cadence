## Context

`compare_positions` derives `pending_order` only from the broker's open orders. An order can be filled at the broker, and so no longer open, yet still be unbooked in Cadence's journal (state `intent`/`submitted`, `booked_at` null). During that window the broker's holding already reflects the fill but the owner's ledger does not. The comparison then reports a shortfall, orphan or fee residue that reconciliation will remove on its own, and it offers a fix that would undo the trade.

## Decisions

- **Signal source.** `unbooked_symbols(db, owner)` takes the `symbol_key` of both `ticker` and `broker_symbol` for every row in `journal.list_unresolved(db)`, filtered to `account_user_id == owner` (the same owner scoping as `unresolved_orders`). When the owner is `None`, all rows are used (the legacy single-account behaviour). An unresolved admin correction counts too: its effect on the account is just as uncertain.
- **Separate flag, not folded into `pending_order`.** A new `PositionRow.awaiting_booking` keeps the two remedies distinct. A broker open order resolves on its own; an unbooked journal order needs "Reconcile now". The attribution's `pending_order` evidence and assignments keep their current meaning.
- **Default-empty parameter.** `compare_positions(..., awaiting_booking: frozenset[str] = frozenset())` keeps pure callers and existing tests unchanged. The three DB-backed callers pass the owner's set: `account_overview`, `_adjust` and `write_off_positions`. `assignments.current_row` also passes it, for consistency.
- **Skip reason.** In `_adjust`, `awaiting_booking` is checked right after `pending_order`. `write_off_positions` already skips non-eligible rows as `not_eligible`, so it checks `awaiting_booking` first in order to report the specific reason.
- **Frontend.** The row's reason text takes precedence over "has an open order". The existing `restorable`/`flattenable`/`write_off_eligible` flags are already false for these rows, so the bulk filters exclude them without extra logic.

## Risks

- A row stuck in `submitted` (for example an unanswered submission) blocks fixes for that symbol until reconciliation resolves it. That is the safe direction: "Reconcile now" is right there.
