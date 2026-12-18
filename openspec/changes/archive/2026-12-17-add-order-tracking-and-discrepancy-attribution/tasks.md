## 1. Data model and migration

- [x] 1.1 Add `booked_quantity` (Float, nullable) and `settled_at` (timestamptz, nullable) to `BrokerOrder` in `orders/models.py`, plus a `FINAL_BROKER_STATUSES` set (the normalised broker statuses filled, cancelled, rejected, plus `not_found`); verify `uv run mypy src/cadence` passes
- [x] 1.2 Add the `DiscrepancyAssignment` model (`broker_account/models.py`) with the columns from design §4 and a partial unique index on (account_user_id, symbol_key, kind) WHERE closed_at IS NULL; register it in the models import; verify mypy passes
- [x] 1.3 Write the Alembic revision after `a7c9e1b3d5f2`:
  - add both columns;
  - backfill `booked_quantity` from `paper_trades` / `bot_trades` joined on the broker order id, and 0 for admin rows;
  - create `discrepancy_assignments`;
  - provide a downgrade.
  - Verify upgrade → downgrade → upgrade on a scratch DB on localhost:5435, then drop `cadence_test` so tests rebuild it.

## 2. Order journal: booked quantity, settle and drift

- [x] 2.1 Change `journal.mark_booked` to require `booked_quantity` and accept `broker_status`, setting `settled_at` when the status is final; add `order_drift_expr()` (tolerance `max(1e-6, 1e-4*quantity)`); verify with unit tests in `tests/orders/` (booked qty stored, final status settles at booking, drift true/false/unknown)
- [x] 2.2 Update every `mark_booked` caller: bot engine (both sites), reconcile (book/close-out/admin), and `paper_service.book_fill`. Thread the order status from `TradeResult.order_status` through `_apply_rebalance_trades`, stop-loss, close and scope liquidation. Verify the existing engine/reconcile/AI flow tests pass, and add one asserting an AI buy booked while `accepted` records booked=requested and stays unsettled.
- [x] 2.3 Implement `settle_booked(db, broker, *, owner_kind, owner_id, account_user_id, limit=50)` in `orders/reconcile.py`:
  - oldest first, per-row commit;
  - not-found → `not_found` settled;
  - per-row errors are logged and skipped.
  - Call it at the end of `reconcile_orders`.
  - Verify the tests: an accepted order later cancelled after 6 filled is settled with drift; an open order stays unsettled; one lookup failure doesn't stop the others; no ledger changes.

## 3. Broker client additions

- [x] 3.1 Add `list_orders(symbol, after, status="all")` and `list_account_activities(activity_types, after)` to `broker/base.py`, implement them in `broker/alpaca.py` (paginating `/v2/orders` and `/v2/account/activities`, with symbols mapped via `to_canonical_symbol`) and in `broker/stub.py`. First confirm the corporate-action activity codes and quantity semantics in the Alpaca docs. Verify with unit tests that use a mocked session (pagination, symbol mapping, unknown activity types ignored).

## 4. Account package and per-user API

- [x] 4.1 Move `cadence/admin/service.py` to `cadence/broker_account/service.py` (delete the `admin` package) and update imports; verify `uv run ruff check . && uv run mypy src/cadence` pass
- [x] 4.2 Create `api/routers/account.py` with `GET /account` and `POST /account/{flatten-orphans,restore-positions,write-off-positions,reconcile-orders}`, moved from `api/routers/admin.py` with the same broker dependencies. Rename the `Admin*` account schemas to `Account*`, remove the moved endpoints from the admin router, and register the router in `api/app.py`. Move the admin-router account tests to `tests/test_broker_account.py`. Verify:
  - a viewer gets 200 on GET and 403 on POST;
  - a trader can flatten;
  - `/admin/account` is gone (404);
  - two users see only their own accounts.

## 5. Order tracking queries and endpoints

- [x] 5.1 Implement `orders/tracking.py`:
  - `list_owner_orders` and `list_account_orders`, with filters for owner, symbol (via `symbol_key`), state and drift only;
  - the display-state mapping pending / booked / closed_out;
  - owner-label resolution, with "Account correction" for admin rows.
  - Verify with unit tests: pagination totals, symbol spelling match, drift filter, other users' orders excluded.
- [x] 5.2 Add `GET /paper-trading/sessions/{id}/orders` (behind `ReadSession`), `GET /bots/sessions/{id}/orders` (behind `ReadBot`) and `GET /account/orders`, with limit/offset defaults of 20 and a max of 100. Verify API tests: an owned portfolio lists, a foreign portfolio returns 404, an empty bot returns total 0, and a partly filled order shows the drift flag.

## 6. Discrepancy attribution and assignments

- [x] 6.1 Implement `broker_account/attribution.py`:
  - journal evidence (fill drift, pending, correction), with signed effects as in design §3;
  - broker evidence (untracked orders since max(365 days, the account's first journal row), corporate actions);
  - crypto fee residue and unexplained residual;
  - likely-source grouping;
  - `broker_evidence_available=false` on broker failure.
  - Verify the spec scenarios as unit tests: AI over-booked buy (−4, portfolio), split (+10), untracked buy (+5), unexplained (−3), broker failure.
- [x] 6.2 Add per-row `likely_source` (journal-only, one grouped query) and `assignment` to `PositionRow`, filled in by `account_overview`. On read, close open assignments whose symbol is now matched or of a different kind (reason `resolved`). Verify with tests: a row is explained by bot drift without broker calls; a resolved symbol closes its assignment.
- [x] 6.3 Implement assignment create, clear and history in `broker_account/assignments.py`:
  - owner validated against the caller's own sessions and bots, with `external` allowed;
  - note at most 500 characters;
  - a new assignment supersedes the open one;
  - the quantity snapshot plus a `changed` flag.
  - Make flatten, restore and write-off close the open assignments for each symbol they acted on (`fixed`). Verify with tests, including "foreign bot refused" and "restore closes assignment".
- [x] 6.4 Add `GET /account/discrepancies/{symbol}` (attribution plus assignment history), `POST /account/discrepancies/{symbol}/assignments` and `DELETE /account/discrepancies/assignments/{id}`. Verify API tests: a viewer can read but gets 403 on assign; assigning a matched symbol returns 409/422; deleting another user's assignment returns 404.

## 7. Frontend: Account page and admin split

- [x] 7.1 Add the `api/account.ts` hooks (`useAccount`, flatten/restore/write-off/reconcile mutations, `useAccountOrders`, `useDiscrepancy`, `useAssignDiscrepancy`, `useClearAssignment`), remove the account hooks from `api/admin.ts`, and rename the TS types in `types/api.ts` to match the backend schemas; verify `npx tsc -p tsconfig.app.json --noEmit` reports only the 3 known axios-mock errors
- [x] 7.2 Create `pages/account/AccountPage.tsx` from the cards moved out of `AdminPage.tsx`, hiding the fix/reconcile/assign controls without the trader role. Reduce `AdminPage.tsx` to the recommender-model card and platform credentials. Add the `/account` route and the Sidebar "Account" entry after System (all users), with Admin after it. Move and adapt the tests (`AccountPage.test.tsx`, `AdminPage.test.tsx`, `Sidebar.test.tsx`), and verify that vitest passes, including "viewer sees no actions".
- [x] 7.3 Add the per-row likely source and assignment display, a "Details" disclosure that loads the attribution (evidence table with effects, likely source, history), and an Assign dialog (owner select of own portfolios/bots + "Outside Cadence", note, confirm) with Clear. Verify RTL tests: details load on open, assign posts the payload and shows the row assignment, and clear works.
- [x] 7.4 Add an `OrdersLogCard` on the Account page, with the owner/symbol/state/drift filters, Prev/Next and "Page X of N", and owner links; verify RTL tests for filtering and paging
- [x] 7.5 Switch `HealthSection` and `AccountStateTile` to `useAccount`, with links to `/account`; check `MissingKeysBanner`'s `/admin` link and keep it only if it targets platform settings. Update `HealthSection.test.tsx` and `AccountStateTile` tests (link href `/account`) and verify they pass.

## 8. Frontend: Orders panels on detail pages

- [x] 8.1 Build `components/orders/OrdersPanel.tsx`, with time in local time, symbol, side, purpose, requested/filled/booked, price, status, state, a text drift flag ("booked 10, filled 6 (−4)"), an empty state and pagination; verify RTL tests for list, drift text, paging and empty
- [x] 8.2 Mount the panel on `PaperTradingSessionPage` (`/paper-trading/sessions/{id}/orders`) and `BotSessionPage` (`/bots/sessions/{id}/orders`); verify the page tests render the panel

## 9. Verification

- [x] 9.1 Run the backend gates `cd backend && uv run ruff check . && uv run mypy src/cadence && uv run pytest` (test DB on localhost:5435; tear down any Docker started) and confirm they're green
- [x] 9.2 Run the frontend gates `cd frontend && npx tsc -p tsconfig.app.json --noEmit && npx vitest run` and confirm they're green (only the 3 known tsc errors)
- [x] 9.3 Run `openspec validate add-order-tracking-and-discrepancy-attribution --strict` and confirm it's valid
