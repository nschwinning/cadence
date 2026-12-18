## Context

See proposal.md for the motivation. Relevant current state:

- `get_dashboard_overview` (`backend/src/cadence/dashboard/service.py:1104`) is range-scoped and refetched every 30 s (`frontend/src/api/dashboard.ts`, `useDashboardOverview`). It values each active session through `_session_performance` → `paper_trading_service.session_kpis` → `compute_session_value`. `SessionKpis` exposes only totals, not the per-position breakdown.
- `compute_session_value` (`paper_trading/service.py:1423`) returns `SessionValuation.positions`: one dict per open ledger position with `ticker` and `market_value`, priced live / at last official close while the market is closed / at avg cost as fallback. It never raises on quote failures.
- The dashboard already has a separate, range-independent endpoint pattern: `GET /dashboard/ai-costs` (router `api/routers/dashboard.py`, own hook `useDashboardAiCosts`).
- Scoping: every dashboard endpoint passes `owner_ids={account.user_id}`; the dashboard has no "All users" switch. Active AI sessions come from `paper_trading_service.list_sessions(status=ACTIVE, limit=_OVERVIEW_SESSION_LIMIT, owner_ids=...)`. Labels are `portfolio_name or strategy_key`.
- Broker outage handling: `_probe_broker` + `_UnreachableBroker` in `dashboard/service.py`.
- Frontend: `DashboardPage.tsx` stacks `ScopeBand`s (Portfolio value → Account & health → Performance · range → AI cost → Universe → automation/activity). `FreshnessBadge` marks scope; portfolio links use `/paper-trading/:id`.

## Goals / Non-Goals

**Goals:**
- A pure, deterministic overlap computation that is unit-testable without a database or broker.
- No extra load on the 30 s overview path.

**Non-Goals:**
- Turnover and holding-period metrics (leaderboard columns or portfolio tiles) — explicitly declined by the user.
- Historical overlap over time (snapshot positions) or range scoping.
- Bots and orchestrators (their positions are deterministic strategy holdings; the concentration concern is about AI portfolios).
- Sector/asset-class concentration.

## Decisions

### 1. Separate endpoint, not a field on `DashboardOverview`

`GET /api/v1/dashboard/holdings-overlap`, its own hook with a 5-minute `refetchInterval` (and `staleTime` to match).

- *Why*: overlap only changes when a portfolio trades (mostly at the daily rebalance); recomputing it every 30 s is waste. It is range-independent, and the overview is range-keyed — embedding it would recompute on every range switch. The `ai-costs` endpoint already sets this precedent.
- *Alternative*: extend `DashboardOverview` and expose positions from `session_kpis` → zero extra broker calls, but couples a range-independent figure to the range-keyed, 30 s query and widens `SessionKpis`, a dataclass used across the app. Rejected.
- *Cost*: one `compute_session_value` (one quote batch) per active AI portfolio per fetch, every 5 minutes — far below the overview's per-30 s cost.

### 2. Weights over invested value, not total value

`weight = market_value / Σ market_value` within the portfolio.

- *Why*: the question is "do these portfolios hold the same names?". With total-value weights, a portfolio sitting at 50 % cash could never exceed 0.5 overlap with an identical-holdings peer, and cash levels (which vary with guardrails and timing) would masquerade as diversification.
- *Trade-off*: a nearly-all-cash portfolio holding one small position counts as 100 % in that name. Acceptable; the section is about composition, and the leaderboard already shows value.

### 3. Overlap metric = Σ min(w_a, w_b) over shared tickers

Standard portfolio overlap: 1.0 for identical weights, 0 for disjoint, symmetric, bounded. Shared-ticker count is returned alongside as the equal-weight intuition. Jaccard alone was rejected because it ignores weights (a 2 % sliver counts as much as a 40 % core holding).

### 4. Pure core + thin service wrapper

In `dashboard/service.py`:
- `compute_holdings_overlap(holdings: Sequence[PortfolioHoldings], *, top_n: int = 10) -> HoldingsOverlap` — pure. `PortfolioHoldings(id, label, positions: dict[normalized_ticker, market_value])`. Normalises with `assets.service.normalize_ticker`, sums duplicate tickers, drops non-positive values, sorts deterministically per the spec.
- `get_holdings_overlap(session, *, broker, owner_ids)` — probes the broker once (`_probe_broker`), swaps in `_UnreachableBroker` when unreachable (→ avg-cost valuation), lists the active sessions with the overview's limit and scoping, calls `compute_session_value` per session, builds `PortfolioHoldings`, delegates to the pure function.
- Frozen dataclasses `OverlapPair`, `CommonHolding`, `HoldingsOverlap(portfolio_count, invested_portfolio_count, pairs, common_holdings)`.

### 5. API shape

Pydantic `DashboardHoldingsOverlapRead` with `portfolio_count`, `invested_portfolio_count`, `pairs: list[{a_id, a_label, b_id, b_label, overlap, shared_count, shared_tickers}]`, `common_holdings: list[{ticker, holder_count, combined_market_value}]`; mirrored in `types/api.ts`. Overlap is a fraction (frontend formats as %), consistent with other `*_pct` fractions in the API.

### 6. Rendering: ranked pair list, not a matrix

With 3–8 portfolios a matrix is 3×3 to 8×8 with long portfolio names on both axes and a redundant mirrored half; a ranked list of up to 28 rows reads top-down ("most similar first") and has room for shared tickers. New `HoldingsOverlapSection.tsx` with two cards side by side on `lg` (pairs | common names), stacked on mobile; overlap shown as a percentage with a thin bar for scanning. The band (`ScopeBand title="Portfolio behaviour"`) gets its scope marker via the existing badge slot — `FreshnessBadge kind="live"` (as on the Portfolio value band) plus a "Current holdings" caption — placed right after the Performance band (and therefore before AI cost, which keeps its "above the Universe performers, not under Performance" placement rule). The band renders nothing while loading / on error, so the rest of the dashboard is unaffected; the empty state is shown when `invested_portfolio_count < 2`.

## Risks / Trade-offs

- [Up to `_OVERVIEW_SESSION_LIMIT` valuations per fetch] → 5-minute refetch, no refetch in background tabs (TanStack default); the overview already does the same work every 30 s.
- [Avg-cost fallback during an outage distorts weights slightly] → overlap is a structural metric; small weight errors don't change the picture. Spec states the fallback explicitly.
- [Ticker aliases (e.g. `BRK-B` vs `BRK.B`) could split one holding into two] → ledger tickers are canonical; we still apply `normalize_ticker` before comparing.

## Migration Plan

No schema change. Additive endpoint and UI section; rollback = revert the commit.
