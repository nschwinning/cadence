## Context

- **Journal.** Every Cadence order already goes through `OrderGateway` and is written ahead to `broker_orders` (`orders/models.py`). Each row has `account_user_id`, `owner_kind` (bot / ai_session / admin) and `owner_id`.
- **Booking.** `journal.mark_booked` only stamps `booked_at` and `state=resolved`; it does not record *what* was booked. The two booking paths differ:
  - The bot engine books only FILLED orders, at `filled_quantity` (`strategy_bots/engine.py:267-336`).
  - The AI executor's `_submit_intent` (`ai_portfolio/executor.py:909-938`) returns `executed=True, shares=intent.quantity` for any non-rejected status. `paper_service.book_fill` (`paper_trading/service.py:1014-1047`) then books the requested quantity and marks the row booked, so reconciliation never looks at it again.
  - A partly filled, unfilled or cancelled AI order therefore becomes a silent orphan or shortfall. This is the main concrete source we can prove from data.
- **Reconciliation code.** All of it lives in `cadence/admin/service.py`: overview, `compare_positions`, flatten/restore/write-off, `reconcile_now`. It is served from `/admin/*`, which `auth.required_role` hard-wires to the admin role. The dashboard tile and Health line read `/admin/account` too, so non-admin users get a 403 there today.
- **Broker client.** `broker/alpaca.py` is raw REST. It can already fetch orders by client id and open orders. It cannot list orders of any status, or account activities.

## Goals / Non-Goals

**Goals:**
- Every journal row answers three questions: what was asked, what filled, and what was booked. Booked vs final fill is compared automatically.
- Attribution is honest: each evidence item carries a signed effect, and whatever the evidence cannot explain is shown as "unexplained", never hidden.
- Loading the Account page stays as cheap as today. The per-symbol broker lookups only happen when a row's details are opened.

**Non-Goals:**
- Fixing the AI executor's book-before-fill behaviour. That belongs in a separate change, `fix-ai-book-filled-quantity`. This change makes the drift visible and attributable, which also tells us how often it bites.
- Any automatic ledger correction from attribution or assignments.
- Showing other users' accounts to admins.

## Decisions

### 1. Move account reconciliation to an `/account` surface; keep `/admin` for platform settings

- `cadence/admin/service.py` contains only account reconciliation, so it moves to `cadence/broker_account/service.py` (named `broker_account` because `cadence/accounts` already holds user accounts). The new modules `broker_account/attribution.py` and `broker_account/assignments.py` sit next to it.
- A new `api/routers/account.py` serves:
  - `GET /account`
  - `POST /account/{flatten-orphans,restore-positions,write-off-positions,reconcile-orders}`
  - `GET /account/orders`
  - `GET /account/discrepancies/{symbol}`
  - `POST /account/discrepancies/{symbol}/assignments`
  - `DELETE /account/discrepancies/assignments/{assignment_id}`
- `api/routers/admin.py` keeps only `/admin/settings*`.
- Schemas lose their `Admin*` prefix (`AdminAccountRead` → `AccountRead`, etc.) with no aliases, and the frontend types follow.
- `auth.required_role` needs no change: anything outside `/admin` gets viewer for GET and trader for POST/DELETE, which matches the spec exactly.
- *Alternative considered:* keeping the endpoints under `/admin` and adding a per-route exception in `auth.py`. Rejected, because it splits the "everything under /admin is admin" invariant and keeps the misleading name.
- The **"Account" page** reuses the existing cards from `AdminPage.tsx`, which move to `pages/account/`. The trader-only controls are hidden with the existing `useHasRole('trader')`.

### 2. Journal additions: `booked_quantity`, `settled_at`

- **Columns.** `broker_orders.booked_quantity FLOAT NULL` and `broker_orders.settled_at TIMESTAMPTZ NULL`. Fill drift is *derived*, not stored: `settled_at IS NOT NULL AND booked_quantity IS NOT NULL AND abs(filled_quantity - booked_quantity) > tol`, where `tol = max(1e-6, 1e-4 * quantity)`.
  - The helper is a SQL expression, so the "drift only" filter and the per-owner lists use the same definition.
- **Signature.** `journal.mark_booked(db, client_order_id, *, booked_quantity: float, broker_status: str | None)` gets a required booked quantity, so a call site that forgets it fails type-checking. It also sets `settled_at = now` when `broker_status` is final.
  - Callers:
    - bot engine: `filled_quantity`, `FILLED`;
    - `paper_service.book_fill`: the `quantity` it books plus the order status from `TradeResult.order_status`, threaded through `_apply_rebalance_trades`, stop-loss, close and scope-liquidation;
    - reconcile: `filled_quantity`, or `0` for admin and close-out.
  - Final statuses are the normalised broker statuses filled, cancelled (which covers Alpaca canceled/expired/replaced) and rejected, plus `not_found`.
- **Settle pass.** `orders/reconcile.settle_booked(db, broker, *, scope…, limit=50)` selects `booked_at IS NOT NULL AND settled_at IS NULL` in the same scope as the reconcile call, oldest first. It looks each row up with `get_order_by_client_id`; once the status is final, it writes status, filled quantity, price and `settled_at`. Each row is committed separately, the same isolation as `reconcile_orders`.
  - It is called at the end of `reconcile_orders`. Every existing hook therefore settles too: tick, AI run, daily snapshot, and on demand.
  - Exceptions per row are logged and skipped.
  - Not-found at the broker → set `settled_at` with `broker_status='not_found'` and `filled_quantity` unchanged, so the row is not retried forever.
- **Backfill (migration).** For rows with `booked_at IS NOT NULL`:
  - `booked_quantity` comes from `paper_trades.quantity` joined on `paper_trades.order_id = broker_orders.broker_order_id`, else from `bot_trades.quantity` on `bot_trades.order_id`;
  - admin rows get `0`;
  - everything else stays NULL, meaning unknown and never drift.
  - `settled_at` stays NULL, so the settle pass picks the history up gradually, at 50 rows per pass per scope.
- *Alternative considered:* a `fill_drift` boolean column. Rejected, because it is derived data that can go stale when settle updates the fill.

### 3. Attribution as signed effects

All effects are measured in "broker minus Cadence" units, matching how `_classify` computes the discrepancy: positive pushes towards an orphan, negative towards a shortfall or short. The side sign `s` is +1 for buy and −1 for sell.

| Evidence | Source | Effect |
|---|---|---|
| Fill drift | journal: drift rows for the symbol, all time | `s * (filled - booked)` |
| Pending order | journal: unbooked rows with `filled_quantity > 0` | `s * filled` |
| Correction | journal: owner_kind=admin rows, filled | `s * filled` |
| Untracked broker order | broker `GET /v2/orders?status=all&symbols=X&after=W` minus journal client ids | `s * filled_qty` |
| Corporate action | broker `GET /v2/account/activities?activity_types=SPLIT,SPIN,MA,NC,REO,REORG&after=W`, filtered to the symbol | the activity's signed `qty` |
| Crypto fee residue | crypto shortfall within `CRYPTO_DUST_FRACTION` after the above | the remaining residual |
| Unexplained | `discrepancy − Σ effects` when `> tol` | residual |

- **Matching.** Symbols match via `symbol_key`, so journal tickers and broker symbols line up (BTC/USD vs BTCUSD, BRK.B vs BRK/B).
- **Window W.** The last 365 days. Untracked orders are only counted from `max(W, first journal row of the account)`. Without that floor, every pre-journal order, which *was* booked through the old path, would show up as "untracked" and skew the residual.
- **Likely source.** Group the effects by source (owner id, corporate action, untracked, unexplained). Pick the group with the largest effect in the discrepancy's direction. Ties go to the owner-bearing group.
- **Cheap path.** The overview's per-row `likely_source` uses only the journal evidence and the open assignment: one grouped SQL query over `broker_orders` for the mismatched symbols. Broker-based evidence comes only from `GET /account/discrepancies/{symbol}`, which returns `broker_evidence_available: false` when the broker calls fail.
- **Activity types.** The Alpaca codes were verified against the Alpaca docs: SPLIT, SPIN, MA, NC, REO, REORG. Their `qty` may be missing; such items carry no effect.
- *Alternative considered:* attributing by replaying every journaled fill against ledger history per owner. Rejected: ledger history isn't stored as a per-order delta, and the journal plus the trade tables already give the per-order view.

### 4. Assignments table

`discrepancy_assignments` columns:
- `id`, `account_user_id`
- `symbol_key`, the canonical form
- `kind` (orphan / shortfall / short)
- `quantity`, the absolute discrepancy at assignment
- `owner_kind` (ai_session / bot / external), `owner_id` (NULL for external)
- `note` (≤ 500)
- `created_by` (user sub), `created_at`, `closed_at`, `closed_reason` (cleared / superseded / fixed / resolved)

A partial unique index on `(account_user_id, symbol_key, kind) WHERE closed_at IS NULL` enforces one open assignment per kind.

- **Owner validation.** The owner is validated on creation against the caller's own portfolios and bots, through the same ownership query as `_owned_sessions` / `_owned_bots`. A foreign or unknown owner gets a 404.
- **Closing:**
  - Flatten, restore and write-off close open assignments for each symbol they *acted on*, with reason `fixed`, in their own transaction.
  - `GET /account` closes open assignments whose symbol is now matched or of a different kind, with reason `resolved`. This idempotent write on read is accepted so that a stale assignment never re-attaches to a later, unrelated discrepancy.
- An assignment never touches ledgers. It is purely an audit record that survives fixes.

### 5. Order lists

`orders/tracking.py` holds three query functions: `list_owner_orders(db, owner_kind, owner_id, limit, offset)`, `list_account_orders(db, account_user_id, filters, limit, offset)` and `order_drift_expr()`.

- **Endpoints:** `GET /paper-trading/sessions/{id}/orders` (under the existing `ReadSession` ownership dependency) and `GET /bots/sessions/{id}/orders` (under `ReadBot`).
- **Pagination** follows the bot trade ledger's `limit`/`offset` contract: default 20, max 100, with `total`.
- **Owner labels.** The account log resolves labels with one batched lookup of session and bot names. Admin rows get "Account correction".
- **Display state** maps to three values: unbooked unresolved → `pending`, booked → `booked`, refused / not_submitted → `closed_out`.

### 6. Frontend

- `pages/account/AccountPage.tsx` holds the moved cards plus:
  - an attribution drawer per row, built on the existing details-disclosure pattern and loaded on open;
  - an Assign dialog, using the existing `ConfirmAction` style with an owner `<select>` and a note `<textarea>`;
  - an `OrdersLogCard` with filters.
- `components/orders/OrdersPanel.tsx` is shared by `PaperTradingSessionPage` and `BotSessionPage`. Its pagination mirrors the bot trades ledger.
- `api/account.ts` gains `useAccount`, the mutation hooks, `useAccountOrders`, `useDiscrepancy` and `useAssignDiscrepancy` / `useClearAssignment`. `HealthSection` and `AccountStateTile` switch to `useAccount` and link to `/account`.
- The nav gets an "Account" entry for every user after System. The Admin entry moves after it and stays admin-only.

## Risks / Trade-offs

- **[Risk] Breaking endpoint move.** `/admin/account` and the actions disappear, and an older frontend talking to a newer backend would 404. → Frontend and backend ship together in one release, as with every Cadence release. No external API consumers exist.
- **[Risk] Traders can now flatten and restore,** which sends real (paper) orders. Before, only admins could. → These are the trader's own account and positions, so it is the same authority as running a bot. Every action still recomputes server-side, ignores caller quantities, and goes through the journal and the long-only guard.
- **[Risk] Settle backfill floods the broker.** All historic booked rows start unsettled. → 50 rows per pass, oldest first, with per-row isolation. Rows the broker no longer knows are settled as `not_found`.
- **[Risk] Activity type codes or quantity sign conventions differ from expectations.** → Verified against the Alpaca docs during apply. Unknown types are ignored, and any mismatch simply falls into "unexplained" instead of mis-attributing.
- **[Trade-off] Lossy residual.** Fee rounding, pre-journal history and write-offs are not journaled, so the sum of effects won't always equal the discrepancy. The residual is shown explicitly as unexplained or fee residue instead of being forced.
- **[Trade-off] Write on GET** (auto-closing resolved assignments). Accepted for correctness; the write is idempotent and cheap.

## Migration Plan

1. Alembic revision after head `a7c9e1b3d5f2`:
   - add `broker_orders.booked_quantity` and `settled_at`, with the backfill described above;
   - create `discrepancy_assignments` with its partial unique index.
   - Downgrade drops both.
2. Deploy backend and frontend together. Migrations run on backend start.
3. The first reconciliation passes after deploy settle historic rows gradually. AI drift from past runs becomes visible as they settle.
4. Rollback: redeploy the previous release and run the alembic downgrade. Assignments are lost, but ledgers are untouched.

## Open Questions

- The exact Alpaca activity type codes and quantity semantics for splits and spin-offs, to be confirmed from the Alpaca docs during apply. This does not change the spec or the tasks.
