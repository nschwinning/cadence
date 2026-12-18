## Why

The 2026-12-18 QA analysis found that the three best-performing AI portfolios hold almost the same 5–7 names, so their results are effectively one bet — but nothing in the app shows this. Each portfolio looks independent on the dashboard. Making holdings overlap visible lets the user judge how diversified their set of portfolios really is.

## What Changes

- New read-only endpoint `GET /api/v1/dashboard/holdings-overlap` returning, over the caller's active AI portfolios and their **current** holdings (not range-scoped):
  - **Pairwise overlap**: for every pair of portfolios that hold positions, the weight overlap (sum over shared tickers of the smaller of the two portfolios' weights, weights taken over each portfolio's invested value), the number of shared tickers, and the shared tickers themselves; ranked by overlap.
  - **Most commonly held names**: the tickers held by at least two portfolios, with the number of portfolios holding each and their combined market value; the top 10.
- New "Portfolio behaviour" section on the dashboard, directly after the Performance section, rendering both lists, marked as reflecting current holdings (independent of the range selector), with an empty state when fewer than two portfolios hold positions.
- Strategy bots and bot orchestrators are excluded; no migration.

Non-goals (explicitly out of scope, decided by the user): turnover and holding-period columns in the dashboard leaderboard, and turnover / holding-period KPI tiles on the portfolio page.

## Capabilities

### New Capabilities

_None._

### Modified Capabilities

- `dashboard`: adds a holdings-overlap endpoint over the caller's active AI portfolios (pairwise weight overlap + most commonly held names).
- `app-shell`: adds the dashboard "Portfolio behaviour" section that renders it.

## Impact

- Backend: `dashboard/service.py` (new pure overlap computation + a service entry point valuing the active sessions), `api/routers/dashboard.py` (new route), `api/schemas.py` (new response schemas). Reuses `paper_trading_service.compute_session_value` and the dashboard's existing broker probe; no model or migration change.
- Frontend: `api/dashboard.ts` (new hook + query key), `types/api.ts` (new types), new `pages/dashboard/HoldingsOverlapSection.tsx` (+ test), `DashboardPage.tsx` (new band).
- Broker load: one quote call per active AI portfolio per fetch, on a slower refetch interval than the 30-second overview.
