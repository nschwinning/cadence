## 1. Backend: pure overlap computation

- [x] 1.1 Add frozen dataclasses `PortfolioHoldings`, `OverlapPair`, `CommonHolding`, `HoldingsOverlap` and the pure `compute_holdings_overlap(holdings, *, top_n=10)` to `backend/src/cadence/dashboard/service.py` (weights over invested value, Σ min-weight overlap, shared tickers sorted, pairs only among portfolios with positions incl. 0-overlap pairs, deterministic pair/common ordering per spec, tickers normalised via `assets.service.normalize_ticker`, duplicate tickers summed, non-positive values dropped); verify with new `backend/tests/test_dashboard_holdings_overlap.py` unit tests: identical → 1.0, disjoint → 0 with pair present, partial (60/40 vs 30/70 → 0.3), cash-does-not-dilute, empty portfolio excluded but counted, fewer-than-two invested → empty lists, common-names ranking (holder count, then combined value, then ticker), top-10 cap, case/normalisation merge.

## 2. Backend: service, schema, endpoint

- [x] 2.1 Add `get_holdings_overlap(session, *, broker, owner_ids)` in `dashboard/service.py`: one `_probe_broker` call, `_UnreachableBroker` when unreachable, active sessions via `paper_trading_service.list_sessions(status=ACTIVE, limit=_OVERVIEW_SESSION_LIMIT, owner_ids=...)`, labels `portfolio_name or strategy_key`, positions from `compute_session_value(...).positions`; verify with DB-backed tests in the same test file: only the caller's active AI sessions (another user's session and the caller's bots/orchestrators excluded, archived/stopped sessions excluded), unreachable broker → avg-cost valuation still returns overlap.
- [x] 2.2 Add `DashboardHoldingsOverlapRead` (+ nested pair / common-holding schemas) to `api/schemas.py` and `GET /dashboard/holdings-overlap` to `api/routers/dashboard.py` using `BrokerDep` and `owner_ids={account.user_id}`; verify with an endpoint test (200, JSON shape/field round-trip, empty-system response with zero counts and empty lists).
- [x] 2.3 Run `cd backend && uv run ruff check . && uv run mypy src/cadence && TEST_DATABASE_URL=postgresql+psycopg://cadence:cadence@localhost:5436/cadence_test uv run pytest` and verify all green.

## 3. Frontend: data layer

- [x] 3.1 Add `DashboardHoldingsOverlap`, `DashboardOverlapPair`, `DashboardCommonHolding` types to `frontend/src/types/api.ts` mirroring the schema; verify with `npx tsc -p tsconfig.app.json --noEmit`.
- [x] 3.2 Add `dashboardKeys.holdingsOverlap`, `getDashboardHoldingsOverlap()` and `useDashboardHoldingsOverlap()` (5-minute `refetchInterval` and `staleTime`) to `frontend/src/api/dashboard.ts`; verify with a test in `api/dashboard.test.ts` that the client calls `/api/v1/dashboard/holdings-overlap`.

## 4. Frontend: Portfolio behaviour section

- [x] 4.1 Create `frontend/src/pages/dashboard/HoldingsOverlapSection.tsx`: two cards (pairs list: both portfolio names linking to `/paper-trading/:id`, overlap %, thin bar, shared count + tickers; common holdings: ticker, holder count, combined value in USD formatting), empty-state message when `invested_portfolio_count < 2`; verify with `HoldingsOverlapSection.test.tsx` (rows render in server order, % formatting, links point to `/paper-trading/<id>`, common names render, empty state).
- [x] 4.2 Wire a `ScopeBand title="Portfolio behaviour"` with `FreshnessBadge kind="live"` and a "Current holdings" caption into `DashboardPage.tsx` directly after the Performance band, rendering nothing while loading or on error; add a fixture in `pages/dashboard/fixtures.ts` and verify in `DashboardPage.test.tsx` that the band appears after Performance, does not refetch/change when the range changes, and that an overlap request failure leaves the rest of the dashboard rendered.
- [x] 4.3 Run `cd frontend && npx vitest run && npx tsc -p tsconfig.app.json --noEmit` (no prettier) and verify green (only the 3 known pre-existing axios-mock TS errors, if they still appear).
