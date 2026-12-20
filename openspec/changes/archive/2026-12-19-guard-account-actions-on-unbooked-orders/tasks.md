## 1. Backend

- [x] 1.1 `broker_account/service.py`: add `PositionRow.awaiting_booking`, `unbooked_symbols(db, owner)`, and a `compare_positions(..., awaiting_booking=frozenset())` parameter that excludes such rows from flattenable/restorable/write-off
- [x] 1.2 Pass the owner's set from `account_overview`, `_adjust`, `write_off_positions` and `assignments.current_row`; `_adjust` and `write_off_positions` skip with reason `awaiting_booking`
- [x] 1.3 `api/schemas.py` `AccountPositionRead.awaiting_booking`

## 2. Frontend

- [x] 2.1 `types/api.ts` `awaiting_booking` and the test fixtures
- [x] 2.2 `AccountPage.tsx`: "awaiting booking — run Reconcile now" reason; no fix actions; outcome reason label

## 3. Tests

- [x] 3.1 `compare_positions` with `awaiting_booking`: the shortfall is not restorable, the orphan is not flattenable, crypto residue is not write-off eligible; default unchanged
- [x] 3.2 Restore, flatten and write-off skip an unbooked symbol with `awaiting_booking`; the overview flags it; another user's unbooked order does not block
- [x] 3.3 AccountPage: an awaiting-booking row shows the note and no Restore; "Restore all" is hidden
- [x] 3.4 Gates: ruff, mypy, pytest, vitest, tsc
