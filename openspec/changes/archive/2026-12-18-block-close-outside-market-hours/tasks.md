## 1. Backend: market guard on close

- [x] 1.1 Add a pure helper `close_blocked_by_market(ledger, asset_classes, market_open) -> bool` in `ai_portfolio/flows/close.py`. It returns True only when `market_open` is False and some ledger entry has a non-zero quantity and an EQUITY ticker. Tickers missing from `asset_classes` default to EQUITY.
- [x] 1.2 In `close_session`, move `reconcile_orders(owner_kind=AI_SESSION, owner_id=…)` from inside the try block to after the eligibility checks and before `create_close_event`.
- [x] 1.3 Still before `create_close_event`, read the ledger and asset classes, then call `paper_service._market_is_open(broker)`. Raise `SessionNotEligibleError("The market is closed — close this portfolio during market hours")` when the helper says the close is blocked. Reuse the same ledger and asset-class map for the liquidation instead of reading them twice.
- [x] 1.4 Update docstrings:
  - Module and `close_session`: drop "regardless of market hours", document the guard, the reconcile-first ordering and the clock-failure default, and list the new `SessionNotEligibleError` cause under Raises.
  - `AIPortfolioExecutor.execute_close`: callers own the market-hours policy, and the AI close flow refuses equity closes while the market is closed.

## 2. Backend: close-readiness read

- [x] 2.1 Add `CloseReadinessRead { market_open: bool, holds_equities: bool, can_close_now: bool }` to `api/schemas.py`.
- [x] 2.2 Add a service function `close_readiness(db, session_id, broker)`. It reads the ledger and asset classes plus `_market_is_open`, calls the helper from 1.1, and has no side effects (no reconcile). Re-export it from `ai_portfolio.service` like `close_session`.
- [x] 2.3 Add `GET /api/v1/ai-portfolio/sessions/{session_id}/close-readiness` with the `ReadSession` guard and the session's broker. Map `SessionNotFoundError` to 404.

## 3. Backend tests

- [x] 3.1 Helper unit tests:
  - equity held + market closed → blocked;
  - crypto-only → allowed;
  - empty ledger → allowed;
  - zero-quantity equity entry → allowed;
  - market open → allowed;
  - unknown ticker → treated as equity.
- [x] 3.2 Flow test: equity held + market closed → raises `SessionNotEligibleError` with the message; no close event exists, no order is submitted, and the session is still ACTIVE.
- [x] 3.3 Flow tests: a crypto-only session and an empty session both close while the market is closed (the session is STOPPED); an equity session closes while the market is open.
- [x] 3.4 Flow test: the broker clock raises → the close proceeds (treated as open).
- [x] 3.5 Flow test: an unbooked filled equity buy in the journal plus a closed market → reconcile books it before the check and the close is refused.
- [x] 3.6 API tests:
  - POST close → 409 with the market-closed `detail`;
  - GET close-readiness returns the three fields for closed+equities (`can_close_now=false`) and for crypto-only (`can_close_now=true`);
  - unknown session → 404.

## 4. Frontend

- [x] 4.1 Add a `CloseReadiness` type to `types/api.ts`.
- [x] 4.2 In `api/aiPortfolio.ts`:
  - export `CLOSE_REQUEST_TIMEOUT_MS = 90_000`;
  - make `closeSession` pass `{ timeout: CLOSE_REQUEST_TIMEOUT_MS }`;
  - add `fetchCloseReadiness` and `useCloseReadiness(sessionId, enabled)` with `refetchInterval: 60_000`;
  - invalidate readiness on close success.
- [x] 4.3 In `SessionCloseCard.tsx`:
  - `useCloseAction` reads readiness while the session is active;
  - `CloseButton` is disabled when `can_close_now === false`, and stays enabled while readiness is loading or errored;
  - show the hint "Market closed — this portfolio holds stocks; close it during market hours";
  - `closeErrorMessage` shows the server's string `detail` on 409, falling back to the existing generic text;
  - an axios timeout (`ECONNABORTED`) shows "The close is taking longer than expected — it may still complete; refresh the page to check its status."

## 5. Frontend tests

- [x] 5.1 Readiness `can_close_now=false` → button disabled and hint shown.
- [x] 5.2 Readiness `can_close_now=true` (crypto-only) → button enabled and no hint.
- [x] 5.3 Readiness loading or errored → button enabled.
- [x] 5.4 409 with `detail` → the server message is displayed.
- [x] 5.5 Timeout error → the "taking longer than expected" message.
- [x] 5.6 `closeSession` posts with `timeout: CLOSE_REQUEST_TIMEOUT_MS`, and `CLOSE_REQUEST_TIMEOUT_MS` exceeds `REQUEST_TIMEOUT_MS`.

## 6. Gates

- [x] 6.1 `ruff check` and `mypy` (backend).
- [x] 6.2 Full `pytest` with `TEST_DATABASE_URL=postgresql+psycopg://cadence:cadence@localhost:5436/cadence_test`.
- [x] 6.3 `vitest run` and `npx tsc -p tsconfig.app.json --noEmit` (no prettier).
- [x] 6.4 Confirm no migration was needed (`alembic heads` unchanged) and tear down any Docker container started for testing.
