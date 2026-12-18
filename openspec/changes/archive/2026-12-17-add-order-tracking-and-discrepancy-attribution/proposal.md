## Why

Orphan positions and shortfalls keep appearing on the Alpaca account, and today Cadence can only say *that* a symbol is out of line, not *why* or *whose* it is. Every order Cadence sends is already journaled per owner, but nobody can see that journal per portfolio or bot. The journal also doesn't record what the ledger was actually credited. That gap matters because an AI portfolio books the requested quantity even when the order has not (fully) filled, so the books drift silently. We need a per-owner order trail, an automatic explanation of each mismatch, and a way to record the source by hand when the evidence is unclear.

Assumptions (given by the user):
1. The Alpaca account is used only by Cadence. Any broker order without a journal record, and any position change without an order, is an anomaly worth surfacing.
2. Reconciliation is per user. Each user sees and acts on their own Alpaca account only.

## What Changes

- **Order journal records what was booked.**
  - Each journaled order stores the quantity actually booked into its owner's ledger.
  - A **settle** pass re-checks booked orders whose broker status was not final when booked, and records the final status, filled quantity and price.
  - Any order whose booked quantity differs from its final broker fill is flagged as **fill drift**.
  - Existing booked rows are backfilled from the trade tables where possible.
- **Per-owner order views.**
  - An "Orders" panel on the portfolio detail page and on the bot detail page lists that owner's journaled orders. Each row shows time, symbol, side, requested, filled and booked quantity, fill price, broker status, purpose and a drift flag.
  - The panel is paginated and read-only.
- **Account all-orders log.** A paginated log of every journaled order on the user's account, filterable by owner, symbol, state and "drift only".
- **Automatic discrepancy attribution.** Each orphan, shortfall or short row in the positions comparison gets an itemised explanation, with quantities and the likely owner. Evidence sources:
  - fill drift on journaled orders;
  - unresolved (not yet booked) orders;
  - crypto fee residue;
  - broker orders for the symbol that Cadence never journaled;
  - corporate actions on the symbol (split, spin-off, merger, symbol change, reorganisation), read from the broker's account activities.
  - Whatever remains is shown as **unexplained**.
- **Manual assignment.**
  - The user can assign a discrepancy to one of their portfolios or bots, or to "outside Cadence", with a note.
  - The assignment is a record only. It never changes a ledger or sends an order; Flatten, Restore and Write off remain the fixes.
  - Assignments are kept as history, are closed when the user clears them or a fix acts on that symbol, and show when the quantity has changed since they were made.
- **BREAKING – reconciliation moves from Admin to a per-user Account page.**
  - The following move from `/admin/*` to a new `/account/*` API and a new "Account" page available to every signed-in user, on their own Alpaca account: account overview, cash check, open orders, positions comparison, unresolved orders, orders log, attribution, and the Flatten / Restore / Write off / Reconcile actions.
  - Viewers can read; actions need the trader role.
  - The Admin page keeps platform-only settings: recommender model and platform credentials.
  - The dashboard's Broker account tile and Health consistency line link to the Account page and read from the new endpoint, so non-admin users get them too.
- **Broker client additions.** List all orders (any status) for a symbol over a time window, and list account activities of corporate-action types.

## Capabilities

### New Capabilities
- `order-tracking`: per-owner order lists, the account all-orders log, discrepancy attribution (automatic evidence + manual assignment with history).

### Modified Capabilities
- `order-journal`: record the booked quantity on every booking, settle booked-but-not-final orders, and flag fill drift.
- `broker-account-admin`: the account overview and its actions become per-user (any signed-in user, own account; actions need the trader role) instead of admin-only. Positions rows carry their attribution, and fix actions close open assignments for the symbol.
- `app-shell`: new "Account" navigation entry and page (holding the reconciliation UI moved off the Admin page). Admin page reduced to platform settings. Orders panels on the portfolio and bot detail pages. Dashboard tile and Health links point to Account.

## Impact

- **Backend**
  - Code:
    - `orders/models.py` and `orders/journal.py`: `booked_quantity`, `settled_at`, fill-drift helpers.
    - `orders/reconcile.py`: settle pass.
    - New `orders/tracking.py` for lists, attribution and assignments.
    - `admin/service.py`: reconciliation code reused under an account scope.
    - `broker/base.py`, `broker/alpaca.py`, `broker/stub.py`: `list_orders`, `list_account_activities`.
    - `mark_booked` callers (AI `book_fill`, bot engine, reconcile) pass the booked quantity.
  - Routers: new `api/routers/account.py`; `api/routers/admin.py` loses its account endpoints.
  - `auth.py` needs no rule change: `/account` uses the default rule (GET = viewer, POST = trader).
  - Migration: add `broker_orders.booked_quantity` and `broker_orders.settled_at` with backfill, and a new `discrepancy_assignments` table.
- **API**
  - New:
    - `GET /account`
    - `GET /account/orders`
    - `GET /account/discrepancies/{symbol}`
    - `POST /account/discrepancies/{symbol}/assignments`
    - `DELETE /account/discrepancies/assignments/{id}`
    - `POST /account/{flatten-orphans, restore-positions, write-off-positions, reconcile-orders}`
    - `GET /paper-trading/sessions/{id}/orders`
    - `GET /bots/sessions/{id}/orders`
  - Removed: `/admin/account` and the four `/admin` action endpoints.
- **Frontend**
  - New `pages/account/AccountPage.tsx`, built from the cards moved out of `AdminPage.tsx`, plus attribution and assignment UI and an orders log.
  - New `OrdersPanel` component, used on `PaperTradingSessionPage` and `BotSessionPage`.
  - `api/account.ts` replaces the account hooks in `api/admin.ts`.
  - `HealthSection` and `AccountStateTile` links and data source change.
  - Nav entry and route.
- **Out of scope**
  - Changing how the AI executor books fills. Drift is detected and attributed here; making the AI book only the filled quantity is a follow-up change.
  - Any automatic ledger correction based on attribution.
  - Cross-user/admin views of other users' accounts.
