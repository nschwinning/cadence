## Context

`close_session` (`ai_portfolio/flows/close.py`) runs in these steps:

1. It validates eligibility: the session is AI-managed, active, and has no rebalance in flight.
2. It creates and commits a RUNNING `close` event.
3. It reconciles the session's journaled orders and reads the ledger.
4. `AIPortfolioExecutor.execute_close` sells everything without a market guard. `_await_fills` then polls up to `REBALANCE_SELL_FILL_TIMEOUT_SECONDS` (30 s).
5. It books the sells and stops the session.

The frontend posts through the shared axios client, whose timeout is `REQUEST_TIMEOUT_MS = 20_000`. When the market is closed, equity sells can't fill. The server therefore waits the full 30 s, but the client has already reported a failure at 20 s, even though the server goes on to stop the session with sells queued for the next open. That is the 2026-12-18 incident.

`paper_trading.service._market_is_open(broker)` is the existing fault-tolerant clock check. It returns `True` when the clock call fails, and the dashboard's `market_open` already reuses it.

## Goals / Non-Goals

**Goals**
- Refuse to close a session that holds equities while the market is closed, before anything is persisted or sent.
- Let the portfolio page know ahead of time, and disable the control with a reason.
- Stop the UI from reporting a close as failed while the server is still completing it.

**Non-Goals**
- The scope-narrowing liquidation, which can also sell equities after hours. It's a known similar case and out of scope.
- The rebalance and stop-loss market guards stay as they are.
- Booking of already-queued orders: the daily reconcile and "Reconcile now" already handle it.

## Decisions

### 1. Guard placement: after eligibility, before the close event

The check sits after the existing eligibility checks and before `create_close_event`. A rejected close therefore leaves no event, run or order behind, and the session stays active. It raises `SessionNotEligibleError`, so the router's existing `SessionNotEligibleError → 409` mapping applies unchanged and no new error type or route branch is needed. The message is "The market is closed — close this portfolio during market hours".

### 2. Reconcile moves before the check

**Decision:** move the `reconcile_orders(owner_kind=AI_SESSION, owner_id=…)` call from inside the try block (after the event is created) to just before the guard. The guard and the liquidation then read the same reconciled ledger.

**Why:** the guard has to see the session's true holdings. Suppose an earlier run's equity buy filled but was never booked:
- If the check came before the reconcile, it would see a crypto-only (or empty) ledger and allow the close.
- The reconcile inside the try would then book the equity.
- The close would sell it into a closed market, which is exactly the incident this change prevents.

The opposite error, an equity sell that filled but wasn't booked, only causes a false refusal. The user retries during market hours, so it is harmless, and reconciling first removes it too.

**Why it's safe:**
- `reconcile_orders` is idempotent and already part of every close.
- It is fault-tolerant per row: each journal row is committed or rolled back on its own, and failures are logged rather than raised.
- It books fills against their originating events, not the close event, so it doesn't need the close event to exist.

**Cost:** one broker round-trip per unbooked row on the refusal path. Sessions rarely have more than a handful of unbooked rows.

**Alternative rejected:** check unresolved equity orders in addition to the ledger. That needs a second, parallel definition of "holds equities". Reconciling first reuses the one the close already depends on.

### 3. Classifying holdings

"Holds equities" means: some ledger entry has a non-zero quantity and a ticker whose asset class is EQUITY. Asset classes come from `_asset_class_map(assets_service.list_assets(db))`. Tickers missing from the universe default to EQUITY, matching the executor's existing default. That's the conservative choice, since misclassifying an equity as crypto would allow an unfillable sell.

The decision is a small pure helper:

```
close_blocked_by_market(ledger, asset_classes, market_open) -> bool
```

The close flow and the readiness read both use it, so the two can't drift apart.

### 4. Clock failure means allowed

The guard reuses `_market_is_open`, which returns `True` when the clock can't be read. The consequence is that during a broker-clock outage outside market hours, a close is allowed and behaves as it did before this change: sells are queued for the next open, the UI may wait out the fill window, and the queued orders are booked by the scheduled reconcile or "Reconcile now".

This is accepted for three reasons:
- **Consistency.** The dashboard badge and the valuation use the same default, so the page never says "market open" while the server refuses, or the reverse.
- **No dead end.** A fail-closed guard would make Close unusable during any clock outage, even during market hours.
- **Mild worst case.** The worst outcome is the pre-change behavior, not data loss.

### 5. `execute_close` keeps no market guard

The guard belongs to the flow, not the executor. Reasons:
- `execute_close` is a mechanical liquidator. Its callers own the policy decision, which mirrors how the rebalance flow, not the executor, decides about market hours.
- Keeping it unguarded lets a future caller that explicitly wants next-open queuing still use it.
- A crypto-only close legitimately runs after hours, so the executor can't refuse based on the clock alone.

Its docstring is updated to state that callers are responsible for the market-hours policy, and that the AI close flow refuses equity closes while the market is closed. The flow's docstring drops "regardless of market hours".

### 6. Close-readiness read

The existing sources can't tell the page enough:
- The dashboard overview has `market_open`, but it is a heavy, range-scoped aggregate for another page.
- `/system/status` reports backend reachability, not the market clock.
- No existing read tells the page whether the ledger holds equities. The Holdings panel shows target allocations, not the ledger.

So add:

```
GET /api/v1/ai-portfolio/sessions/{id}/close-readiness
  (ReadSession guard)
  → { market_open: bool, holds_equities: bool, can_close_now: bool }
```

- `market_open` comes from `_market_is_open`.
- `holds_equities` comes from the current ledger and the asset-class map.
- `can_close_now` is `not close_blocked_by_market(...)`.

The read is deliberately side-effect free, so it does not reconcile. The server re-checks after reconciling on the actual close, so a stale readiness can't cause a wrong close, at worst a refusal that shows the server's message.

The frontend hook refetches every 60 s while the page is open, so the button re-enables shortly after the open. That costs one clock call per minute per open portfolio page, which is negligible.

### 7. Frontend control

The page has three states:
- `can_close_now === false`: the "Close portfolio" button is disabled and the hint "Market closed — this portfolio holds stocks; close it during market hours" is shown.
- Readiness loading or errored: the button stays enabled. The server is the authority, and a failing helper read must not lock the user out.
- A 409 response: the card shows `error.response.data.detail` when it is a string, and falls back to the existing generic 409 text otherwise.

### 8. Close-specific timeout: 90 s

`closeSession` passes `{ timeout: CLOSE_REQUEST_TIMEOUT_MS }` with `CLOSE_REQUEST_TIMEOUT_MS = 90_000`. The shared 20 s default is unchanged.

**Server's worst case:** a reconcile pass, a quote per held ticker, the sell submissions (each normally sub-second, each bounded by the brokerage `REQUEST_TIMEOUT` of 5 s connect / 30 s read), and then up to 30 s of fill polling.

**Why 90 s:** it covers the full 30 s fill wait three times over. That leaves about 60 s of headroom for a slow reconcile, quotes and submissions, and it stays short enough that a genuinely hung request still surfaces.

With the market guard in place, a close of equities only runs while the market is open, so fills normally arrive within seconds and the typical close finishes well under 10 s.

If the client times out anyway (pathological broker latency), the card shows "The close is taking longer than expected — it may still complete; refresh the page to check its status." instead of the generic failure, because the server may still finish.

## Risks / Trade-offs

- **Clock-outage window.** Closes outside market hours are allowed during a clock outage; see decision 4. This is accepted.
- **Pending unbooked buys.** An equity buy that is still open (not yet filled) at the broker after reconcile is in neither the ledger nor the guard, the same as before this change. Closing a crypto-only ledger then would stop the session with that buy still able to fill later. This is pre-existing, rare, and out of scope.
- **Stale readiness at the bell.** A page opened just before the close at 16:00 ET may show Close as enabled for up to 60 s after it. The server refuses with a readable 409, which is acceptable.
- **Scope narrowing.** Narrowing the scope can still sell equities after hours. This is a known similar case, deliberately left out of scope.

## Migration Plan

No schema change and no migration. Deploying is enough. Rollback means reverting the code; nothing is persisted by the guard.
