## Why

On 2026-12-18 the user closed an AI portfolio while the US equity market was closed. The backend did what it was built to do: it sold every position "regardless of market hours". The equity sells were queued at the broker for the next open and the session was stopped. But the UI reported a failure, for two reasons:

1. The client gives up after 20 s (`REQUEST_TIMEOUT_MS`), while the close waits up to 30 s (`REBALANCE_SELL_FILL_TIMEOUT_SECONDS`) for sell fills that can't arrive while the market is closed.
2. The portfolio was left stopped but still holding pending orders until the next open and the next reconcile.

Closing equities outside market hours is never useful: nothing can fill, and the result is confusing. The user wants it blocked.

## What Changes

- **Close rejected while the market is closed.** `POST /api/v1/ai-portfolio/sessions/{id}/close` rejects with **409** and the message "The market is closed — close this portfolio during market hours" when both of these are true:
  - the session's ledger holds at least one equity position;
  - the equity market is closed.

  The rejection happens before any close event is created and before any order is sent, so a rejected close leaves the session untouched.
- **What stays allowed.** A close of a crypto-only or empty portfolio is allowed at any time. If the market clock can't be read, the close is allowed, using the same default-open rule the valuation and the dashboard badge already use.
- **Reconcile moves earlier.** The order reconcile the close already runs moves ahead of the market check, so the check reads the session's true holdings.
- **New close-readiness read.** `GET /api/v1/ai-portfolio/sessions/{id}/close-readiness` returns `market_open`, `holds_equities` and `can_close_now`, so the portfolio page knows ahead of time whether Close would be refused.
- **Portfolio page.** The "Close portfolio" button is disabled with a hint ("Market closed — this portfolio holds stocks; close it during market hours") when the readiness read says a close would be refused. If a 409 comes back anyway, the server's message is shown.
- **Longer timeout for close only.** The close request gets its own client timeout of 90 s, comfortably above the server's worst case. The shared 20 s default is unchanged for every other request.

Non-goals:
- The scope-narrowing liquidation, which can also sell equities while the market is closed. It's a known similar case and is left as is.
- Any change to the rebalance or stop-loss market guards.
- Any change to how already-queued close orders are booked: the scheduled reconcile and "Reconcile now" stay as they are.

## Capabilities

### New Capabilities

_None._

### Modified Capabilities

- `ai-paper-trading`: adds a requirement covering the AI-portfolio close action and its market-hours guard, plus the close-readiness read.
- `app-shell`: adds a requirement for the portfolio page's Close control (disabled outside market hours when holding equities, readable 409, close-specific timeout).

## Impact

- **Backend.**
  - `ai_portfolio/flows/close.py`: market guard; reconcile moved before the check; docstring.
  - `ai_portfolio/executor.py`: `execute_close` docstring only.
  - A small pure helper that decides whether a close is allowed.
  - `api/routers/ai_portfolio.py`: new readiness route; the close route's 409 path is unchanged.
  - `api/schemas.py`: new `CloseReadinessRead`.
  - Reuses `paper_trading.service._market_is_open` and `_asset_class_map`.
  - No model change, no migration.
- **Frontend.**
  - `api/aiPortfolio.ts`: readiness hook; close-specific timeout.
  - `types/api.ts`.
  - `pages/paper-trading/SessionCloseCard.tsx`: disabled state, hint, server 409 message.
  - Tests.
- **Broker load.** One clock call per readiness fetch, on a slow refetch interval while the page is open.
