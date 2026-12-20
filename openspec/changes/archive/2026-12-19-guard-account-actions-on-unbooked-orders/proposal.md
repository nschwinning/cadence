## Why

The Account page compares the broker's holdings with Cadence's ledgers. The comparison's "pending order" guard only looks at the broker's *open* orders. A journaled order that has already filled at the broker but is not yet booked into its portfolio or bot (state `intent`/`submitted`) is invisible to that guard. The result: after a close sell fills but before it is booked, the symbol shows as a shortfall that is **restorable**. Pressing Restore would buy back the shares the user just sold. In the same way, an unbooked buy can show as a flattenable orphan, and an unbooked crypto order can show as a fee write-off. A user hit this right after closing a portfolio: the shortfalls matched the unresolved orders exactly.

## What Changes

- The positions comparison marks a row as **awaiting booking** when the account holder has an unresolved journaled order for that symbol, matched by ticker or broker symbol.
- A row awaiting booking is never flattenable, restorable or eligible for a write-off.
- Flatten, Restore and Write off, whether for one symbol or for all, recompute this at execution. They skip such symbols with the reason `awaiting_booking`.
- The API's account position row gains `awaiting_booking: bool`.
- The Account page shows "awaiting booking — run Reconcile now" on such rows. They get no fix action and are left out of the bulk "… all" actions.
- No migration and no new endpoint. Rows with no unresolved order behave exactly as before.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `broker-account-admin`: ADDED "Unbooked orders block account fix actions".
- `app-shell`: ADDED "Account rows awaiting booking".

## Impact

- Backend:
  - `broker_account/service.py`: `compare_positions`, `account_overview`, `_adjust`, `write_off_positions` and the new `unbooked_symbols`;
  - `broker_account/assignments.py`: `current_row`;
  - `api/schemas.py`: `AccountPositionRead`.
- Frontend:
  - `types/api.ts`;
  - `pages/account/AccountPage.tsx`;
  - tests and fixtures.
